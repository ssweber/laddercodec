"""The text that ``write_bundle(strip=True)`` removes from a rung's cells.

Every instruction class is in :data:`RULES`, and ``tests/csv/test_bundle_strip.py`` fails when
a class is not.  A new class therefore has to be classified before ``strip=True`` writes it.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from dataclasses import fields
from typing import Any, Literal

from ..decode import Rung
from ..errors import CsvWriteError
from ..instructions import (
    BlockCopy,
    Break,
    Call,
    Coil,
    CompareContact,
    Contact,
    Continue,
    Copy,
    Counter,
    Drum,
    Email,
    End,
    Fill,
    ForLoop,
    Home,
    Math,
    ModbusRtuTarget,
    ModbusTcpTarget,
    Next,
    OutVariant,
    Pack,
    PositionMove,
    RawInstruction,
    Receive,
    Return,
    Search,
    Send,
    Shift,
    Tee,
    Timer,
    Undecoded,
    UnknownCondition,
    UnknownInstruction,
    Unpack,
    VelocityMove,
)
from ..model import FieldError
from ..operands.address import parse_address
from ..operands.unchecked import refusals, replace

Rule = Literal["keep", "call", "text", "send", "email", "undecoded", "marker", "refuse", "raw"]

#: What ``strip=True`` does with each class of cell.
#:
#: - ``keep``: every field is an address, a number or a choice, so no field holds text.
#: - ``call``: the subroutine name is renamed.
#: - ``text``: the fields in :data:`TEXT_FIELDS` may hold quoted text, which becomes ``x``.
#: - ``send``: the name of the target becomes ``x``, and its IP address ``0.0.0.0``.
#: - ``email``: the subject and body text of an Email become ``x`` (see :func:`_strip_email`).
#: - ``undecoded``: the reason is replaced.  The other fields are numbers and a choice.
#: - ``marker``: the writer puts a marker rung with a fixed reason in its place.
#: - ``refuse`` and ``raw``: the fields are opaque, so ``strip=True`` raises.
RULES: dict[type, Rule] = {
    Contact: "keep",
    Coil: "keep",
    Counter: "keep",
    Timer: "keep",
    Drum: "keep",
    Shift: "keep",
    OutVariant: "keep",
    Math: "keep",
    BlockCopy: "keep",
    Pack: "keep",
    Unpack: "keep",
    ForLoop: "keep",
    Next: "keep",
    Break: "keep",
    Continue: "keep",
    End: "keep",
    Return: "keep",
    Call: "call",
    Copy: "text",
    Fill: "text",
    Search: "text",
    CompareContact: "text",
    Send: "send",
    Receive: "send",
    Undecoded: "undecoded",
    UnknownCondition: "marker",
    UnknownInstruction: "marker",
    Email: "email",
    Home: "refuse",
    PositionMove: "refuse",
    VelocityMove: "refuse",
    RawInstruction: "raw",
}

#: The fields of each ``text`` class that may hold quoted text.
TEXT_FIELDS: dict[type, tuple[str, ...]] = {
    Copy: ("source",),
    Fill: ("value",),
    Search: ("value",),
    CompareContact: ("left", "right"),
}

#: The reason that replaces the reason of an ``Undecoded`` marker.
UNDECODED_REASON = "The rung could not be decoded."

#: The cells that are not objects: the wires of a condition cell, and the strings of an AF cell
#: with no instruction.
WIRES = frozenset({"", "-", "|", "T"})
NO_INSTRUCTION = frozenset({"", "NOP"})

NewName = Callable[[object], str]


def has_unknown_cell(rung: Rung) -> bool:
    """Return True if *rung* holds an unknown condition or instruction.

    The writer puts a marker rung in its place and writes none of its cells.  A compare that
    does not read back also becomes a marker, but its text is replaced first, and the result
    may read back.
    """
    cells = [cell for row in rung.conditions for cell in row] + list(rung.instructions)
    return any(
        isinstance(
            cell.contact if isinstance(cell, Tee) else cell, (UnknownCondition, UnknownInstruction)
        )
        for cell in cells
    )


def _masked(value: object) -> object:
    """Return quoted text with each character as ``x``, and any other value as it is.

    A text constant has the quotes of CLICK's dialog, such as ``"AB"``.  Nothing else in a
    field of a ``text`` class is text.  A value that holds a quote and is not quoted text is
    returned as it is, and the instruction's checks refuse it.
    """
    if isinstance(value, str):
        stripped = value.strip()
        if len(stripped) >= 2 and stripped[0] == stripped[-1] == '"':
            return '"' + "x" * (len(stripped) - 2) + '"'
    return value


def _held(token: object) -> str:
    """Return the names of the fields of *token* that hold a refusal, comma separated."""
    names: list[str] = []
    for error in refusals(token):
        for name in error.fields or ("an operand",):
            if name not in names:
                names.append(name)
    return ", ".join(names)


def marker_reason(token: Any) -> str:
    """Return the reason of the marker that replaces a rung whose cell *token* can't be stripped.

    It names the class of *token* only if :data:`RULES` lists the class, and it holds no value.
    """
    inner = token.contact if isinstance(token, Tee) else token
    name = f"The {type(inner).__name__}" if type(inner) in RULES else "A cell"
    return f"{name} may hold project text."


def strip_cell(token: Any, where: str, new_name: NewName, *, af: bool) -> Any:
    """Return *token* with the text that a caller typed removed.

    *where* names the rung in a message, such as ``Main program, rung 2``.  *new_name* returns
    the replacement name of a subroutine.  *af* is True for the AF column.  A string is
    allowed in a condition cell if it is blank or a wire token, and in the AF column if it is
    blank or ``NOP``.  Raise ``CsvWriteError`` when laddercodec can't tell that *token* holds
    no text.
    """
    if isinstance(token, str):
        if token in (NO_INSTRUCTION if af else WIRES):
            return token
        raise CsvWriteError(
            f"{where}: a cell holds text that is not a wire token or NOP, and it may be project "
            "text. Replace the text with a wire token or an instruction."
        )
    inner = token.contact if isinstance(token, Tee) else token
    rule = RULES.get(type(inner))
    name = type(inner).__name__
    if rule is None:
        raise CsvWriteError(
            f"{where}: a cell holds a {name}, which laddercodec can't strip, and it may hold "
            "project text. Replace the cell with a wire token or an instruction."
        )
    if rule == "marker":
        return token
    if rule == "raw":
        raise CsvWriteError(
            f"{where}: a raw(...) instruction holds bytes that laddercodec can't read, and "
            "they may hold project text. Replace it with an instruction that laddercodec reads, "
            "or remove it."
        )
    if rule == "refuse":
        raise CsvWriteError(
            f"{where}: laddercodec can't tell which values of a {name} are project text. "
            f"Remove the {name}."
        )
    held = _held(inner)
    if held:
        raise CsvWriteError(
            f"{where}: the {name} holds a value that laddercodec's checks refuse "
            f"(in {held}), and it may be project text. Correct the value."
        )
    if rule == "keep":
        return token
    try:
        new = _strip_instruction(inner, rule, new_name)
    except CsvWriteError as exc:
        raise CsvWriteError(f"{where}: {exc}") from None
    except FieldError as exc:
        raise CsvWriteError(
            f"{where}: with its text replaced by x, the {name} is refused: {exc.short()} "
            "Change the text so that x is accepted, or remove the instruction."
        ) from None
    return Tee(new) if isinstance(token, Tee) else new


def _strip_instruction(inner: Any, rule: Rule, new_name: NewName) -> Any:
    """Return *inner*, a ``call``, ``text``, ``send``, ``email`` or ``undecoded`` instruction,
    without its text.  Raise ``FieldError`` when the copy is refused, and ``CsvWriteError`` for
    an Email that can't be stripped."""
    if rule == "call":
        assert isinstance(inner, Call)
        return replace(inner, subroutine=new_name(inner.subroutine)) if inner.subroutine else inner
    if rule == "text":
        changes = {f: _masked(getattr(inner, f)) for f in TEXT_FIELDS[type(inner)]}
        return replace(inner, **changes)
    if rule == "send":
        assert isinstance(inner, (Send, Receive))
        target = inner.target
        if isinstance(target, ModbusTcpTarget):
            # Build the target again.  ``replace`` keeps a value that equals the new one, and an
            # object that equals "x" may print as another text.
            new = ModbusTcpTarget(
                "x", "0.0.0.0", target.port, target.device_id, com_port=target.com_port
            )
        elif isinstance(target, ModbusRtuTarget):
            new = ModbusRtuTarget("x", target.com_port, target.device_id)
        else:
            raise CsvWriteError(
                f"laddercodec can't tell whether the target of the {type(inner).__name__} holds "
                f"project text. Remove the {type(inner).__name__}."
            )
        return dataclasses.replace(inner, target=new)
    if rule == "email":
        assert isinstance(inner, Email)
        return _strip_email(inner)
    assert isinstance(inner, Undecoded)
    return replace(inner, error=UNDECODED_REASON)


#: The Email fields that hold the subject and body text.
_EMAIL_TEXT = ("tag_6235", "tag_6236", "tag_6217", "tag_622a")
#: The Email fields that are 0 for a fixed subject and body, and the three that may be a
#: list of numbers.
_EMAIL_STATIC = ("tag_2237", "tag_2238", "tag_2206")
_EMAIL_LISTS = ("tag_60a5", "tag_60a6", "tag_60a7")
_NUMBER = re.compile(r"-?[0-9]+")


def _email_unsafe(email: Email) -> str | None:
    """Return the name of the first field of *email* that may hold text that ``_strip_email``
    can't replace, or None."""
    for f in fields(email):
        if not isinstance(getattr(email, f.name), str):
            return f.name
    for name in _EMAIL_STATIC:
        if getattr(email, name) != "0":
            return name
    for f in fields(email):
        name, value = f.name, getattr(email, f.name)
        if name in _EMAIL_TEXT:
            if value and not (
                len(value) >= 2 and value[0] == value[-1] == '"' and '"' not in value[1:-1]
            ):
                return name
        elif value and not (
            _NUMBER.fullmatch(value)
            or parse_address(value) is not None
            or (name in _EMAIL_LISTS and all(_NUMBER.fullmatch(part) for part in value.split(",")))
        ):
            return name
    return None


def _strip_email(email: Email) -> Email:
    """Return *email* with each of its four text fields as ``x`` of the same length.

    A text field holds nothing, or text in outer double quotes with no other quote.  The
    subject and the body are fixed text only when the three fields in ``_EMAIL_STATIC`` are
    0.  Every other field is empty, a number or an address, and a list of numbers in three
    of them.  For any other value, raise ``CsvWriteError``, because it can be text.
    """
    name = _email_unsafe(email)
    if name is not None:
        raise CsvWriteError(
            f"the Email may hold project text that laddercodec can't replace (field {name}). "
            "Remove the Email."
        )
    return replace(
        email,
        **{
            f: '"' + "x" * (len(getattr(email, f)) - 2) + '"'
            for f in _EMAIL_TEXT
            if getattr(email, f)
        },
    )
