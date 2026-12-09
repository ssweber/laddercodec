"""For/Next loop instructions (type markers 0x2725 and 0x2726).

Binary class names:
    - ``"For"``
    - ``"Next"`` (also CLICK v4's Break and Continue, told apart by func code)

CSV forms:
    - ``for(3)``
    - ``for(DS1,oneshot=1)``
    - ``next()``
    - ``break()``
    - ``continue()``
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from ..binary_helpers import tag_flag, tag_value
from ..codes import Code
from ..errors import CsvReadError
from ..model import (
    AddressError,
    FieldError,
    Instruction,
    InstructionType,
    Reason,
    normalize_address,
)
from ..operands.address import require_text
from ..operands.checks import Constants, Refusals, check_csv_flag, check_operand
from ..operands.constants import INT32_MAX, Kind
from ..operands.message import Op, from_parts, make_refusal, parts_of, says
from ..operands.unchecked import AllowsRefusals
from .family import AfInstructionFamilySpec

if TYPE_CHECKING:
    from ..csv.ast import AfCall

FOR_TYPE_MARKER = 0x2700 | InstructionType.FOR_LOOP
NEXT_TYPE_MARKER = 0x2700 | InstructionType.NEXT

_FOR_FUNC_CODES: dict[bool, str] = {
    False: "9218",
    True: "9219",
}
_FOR_TAGS = (0x6065, 0x3218, 0x11F8, 0x0000)
#: A constant count is digits only, from 0 to 2147483647, with no sign. The one exception is
#: a minus sign before zero (``-0``), which is stored as ``0``. Any other constant is refused
#: with OBJ-005. A register count must be a DS, DD, TD, CTD or SD address. Any
#: other bank is refused with OBJ-004.
_FOR_SPACED_RE = re.compile(r"[0-9]+(\s+[0-9]+)+")
FOR_LIMIT_BANKS = frozenset({"DS", "DD", "TD", "CTD", "SD"})
_FOR_LIMIT_CONSTANTS = Constants(frozenset({Kind.INTEGER}), signs="", low=0, high=INT32_MAX)
#: The most characters that the For dialog's count takes.
_COUNT_MAX_TYPED = 16

# Func codes of binary class "Next", in tag 0x3218.  CLICK v3 writes a Next with no func
# code, and v4 writes 9220.
_NEXT_FUNC_CODE = "9220"
_CONTINUE_FUNC_CODE = "9232"
_BREAK_FUNC_CODE = "9233"
_LOOP_EXIT_TAGS = (0x3218, 0x0000)

_FOR_FORM = (
    "Could not read {token!r} as a For instruction. Write it as for(count), or "
    "for(count,oneshot=1)."
)


def _normalized_count(value: str) -> str:
    """Return *value* without the spaces at either end, in display form if it is an address,
    and as ``0`` if it is ``-0``. Raise :class:`FieldError` if it is blank or has a space
    inside it."""
    text = require_text(value, "ForLoop.count", what="the count").strip()
    if not text:
        raise make_refusal(
            FieldError,
            "ForLoop.count",
            says("The count is blank"),
            field="ForLoop.count",
            reason=Reason.MISSING,
            code=Code.BLANK_FIELD,
            then="Enter a number of loops, or an address that holds one.",
        )
    if _FOR_SPACED_RE.fullmatch(text):
        # CLICK's dialog accepts ``1 0``.  It is not a number, so laddercodec refuses it.
        raise make_refusal(
            FieldError,
            "ForLoop.count",
            says("{text} has a space in it", text=Op(text)),
            field="ForLoop.count",
            reason=Reason.FORM,
            code=Code.INVALID_CONSTANT,
            then="Write the count as digits only, such as 10.",
        )
    if len(text) > 1 and text[0] == "-" and not text[1:].strip("0"):
        return "0"
    return normalize_address(text, "ForLoop.count")


def _digits(text: str) -> bool:
    return text.isascii() and text.isdigit()


def _real_with_point(text: str) -> bool:
    """Return whether *text* is a real with a point that CLICK refuses as a count with
    OBJ-005.

    The text has at most 16 characters, the most that the For dialog's count takes. It is
    an optional ``+`` or ``-``, then ASCII digits with a point among them, such as ``1.5``,
    ``-1.5``, ``+1.5``, ``.5`` or ``1.``. Where the point has digits on both sides, an
    exponent may follow: ``E`` or ``e``, an optional ``+`` or ``-``, and ASCII digits, such
    as ``1.5E3`` or ``-1.5E-3``.
    """
    if len(text) > _COUNT_MAX_TYPED:
        return False
    body = text[1:] if text[:1] in ("+", "-") else text
    mantissa, letter, exponent = body.upper().partition("E")
    whole, point, fraction = mantissa.partition(".")
    if not point or not (whole or fraction):
        return False
    if not all(part == "" or _digits(part) for part in (whole, fraction)):
        return False
    if not letter:
        return True
    power = exponent[1:] if exponent[:1] in ("+", "-") else exponent
    return bool(whole) and bool(fraction) and _digits(power)


def _check_for_count(text: str) -> None:
    """Raise :class:`FieldError` if CLICK's For dialog refuses *text*, a count in display
    form.

    The refusal of a real that :func:`_real_with_point` accepts has CLICK's id, OBJ-005.
    The refusal of any other count that is not a whole number has no id here.
    """
    try:
        check_operand(
            text,
            "ForLoop.count",
            FOR_LIMIT_BANKS,
            _FOR_LIMIT_CONSTANTS,
            bank_id="OBJ-004",
            bank_code=Code.FOR_COUNT_BANK,
        )
    except AddressError as exc:
        parts = parts_of(exc)
        if exc.code is not Code.NOT_AN_ADDRESS or parts is None or not _real_with_point(text):
            raise
        raise from_parts(
            AddressError,
            replace(parts, click_id="OBJ-005"),
            field=exc.fields,
            reason=exc.reason,
            code=exc.code,
            click_id="OBJ-005",
        ) from None


@dataclass(frozen=True)
class ForLoop(Instruction, AllowsRefusals):
    """FOR loop instruction."""

    count: str
    oneshot: bool = False

    def __post_init__(self) -> None:  # ty: ignore[invalid-dataclass]
        with Refusals(self) as check:
            # Write the count in display form before the bank check, so that a count that
            # the check refuses, such as ``x1``, is held as ``X001``.
            count = check.run(_normalized_count, self.count)
            if count is not None:
                object.__setattr__(self, "count", count)
                check.run(_check_for_count, count)
            check.flag("oneshot")

    @classmethod
    def from_csv_token(cls, token: str) -> ForLoop:
        """Parse the CSV token of a For, such as ``for(3)`` or ``for(DS1,oneshot=1)``.

        The method reads the token as ``read_csv`` reads an AF cell. If ``read_csv`` refuses
        a call of an instruction, the method raises the same error. Any other token that is
        not this class's call raises ``CsvReadError`` with the form that this class reads.
        """
        return cast(ForLoop, _read_af_token(token, "for", lambda t: _FOR_FORM.format(token=t)))

    @classmethod
    def _read_token(cls, token: str) -> ForLoop:
        """Build the For that *token* names. :func:`parse_af_call` calls this."""
        token = token.strip()
        m = re.fullmatch(r"for\((.+)\)", token)
        if not m:
            raise CsvReadError(_FOR_FORM.format(token=token))

        args: list[str] = []
        kwargs: dict[str, str] = {}
        for seg in (a.strip() for a in m.group(1).split(",")):
            if "=" in seg:
                k, v = seg.split("=", 1)
                kwargs[k.strip()] = v.strip()
            else:
                args.append(seg)

        if len(args) != 1:
            raise CsvReadError(_FOR_FORM.format(token=token))
        unknown = set(kwargs) - {"oneshot"}
        if unknown:
            raise CsvReadError(f"for does not support keyword argument(s): {sorted(unknown)}")

        return cls(count=args[0], oneshot=check_csv_flag(kwargs, "oneshot", "ForLoop.oneshot"))

    @property
    def func_code(self) -> str:
        return _FOR_FUNC_CODES[self.oneshot]

    def to_csv(self) -> str:
        if self.oneshot:
            return f"for({self.count},oneshot=1)"
        return f"for({self.count})"

    def cell_params(self) -> dict:
        return {}

    def build_blob(self) -> bytes:
        from ..binary_helpers import _build_blob

        return _build_blob(
            "For",
            FOR_TYPE_MARKER,
            _FOR_TAGS,
            # The One Shot flag.  CLICK writes 1 when it is on.
            [self.count, self.func_code, "1" if self.oneshot else "0", ""],
        )


@dataclass(frozen=True)
class Next(Instruction, AllowsRefusals):
    """NEXT loop instruction."""

    @classmethod
    def from_csv_token(cls, token: str) -> Next:
        """Parse the CSV token ``next()``.

        The method reads the token as ``read_csv`` reads an AF cell. If ``read_csv`` refuses
        a call of an instruction, the method raises the same error. Any other token that is
        not this class's call raises ``CsvReadError`` with the form that this class reads.
        """
        return cast(Next, _read_af_token(token, "next", _empty_call_form("next", "Next")))

    @classmethod
    def _read_token(cls, token: str) -> Next:
        """Build the Next that *token* names. :func:`parse_af_call` calls this."""
        _check_empty_call(token, "next", "Next")
        return cls()

    def to_csv(self) -> str:
        return "next()"

    def cell_params(self) -> dict:
        return {}

    def build_blob(self) -> bytes:
        from ..binary_helpers import _build_blob

        return _build_blob("Next", NEXT_TYPE_MARKER, (0x0000,), [""])


@dataclass(frozen=True)
class Break(Instruction, AllowsRefusals):
    """The CLICK v4 BREAK instruction, which leaves the innermost loop.

    Its binary class is ``Next``, with func code 9233."""

    @classmethod
    def from_csv_token(cls, token: str) -> Break:
        """Parse the CSV token ``break()``.

        The method reads the token as ``read_csv`` reads an AF cell. If ``read_csv`` refuses
        a call of an instruction, the method raises the same error. Any other token that is
        not this class's call raises ``CsvReadError`` with the form that this class reads.
        """
        return cast(Break, _read_af_token(token, "break", _empty_call_form("break", "Break")))

    @classmethod
    def _read_token(cls, token: str) -> Break:
        """Build the Break that *token* names. :func:`parse_af_call` calls this."""
        _check_empty_call(token, "break", "Break")
        return cls()

    def to_csv(self) -> str:
        return "break()"

    def cell_params(self) -> dict:
        return {}

    def build_blob(self) -> bytes:
        from ..binary_helpers import _build_blob

        return _build_blob("Next", NEXT_TYPE_MARKER, _LOOP_EXIT_TAGS, [_BREAK_FUNC_CODE, ""])


@dataclass(frozen=True)
class Continue(Instruction, AllowsRefusals):
    """The CLICK v4 CONTINUE instruction, which skips to the next iteration of the loop.

    Its binary class is ``Next``, with func code 9232."""

    @classmethod
    def from_csv_token(cls, token: str) -> Continue:
        """Parse the CSV token ``continue()``.

        The method reads the token as ``read_csv`` reads an AF cell. If ``read_csv`` refuses
        a call of an instruction, the method raises the same error. Any other token that is
        not this class's call raises ``CsvReadError`` with the form that this class reads.
        """
        form = _empty_call_form("continue", "Continue")
        return cast(Continue, _read_af_token(token, "continue", form))

    @classmethod
    def _read_token(cls, token: str) -> Continue:
        """Build the Continue that *token* names. :func:`parse_af_call` calls this."""
        _check_empty_call(token, "continue", "Continue")
        return cls()

    def to_csv(self) -> str:
        return "continue()"

    def cell_params(self) -> dict:
        return {}

    def build_blob(self) -> bytes:
        from ..binary_helpers import _build_blob

        return _build_blob("Next", NEXT_TYPE_MARKER, _LOOP_EXIT_TAGS, [_CONTINUE_FUNC_CODE, ""])


def from_tags(
    class_name: str,
    type_code: int,
    tags: dict[int, str],
    variant_u16_tags: dict[int, dict[int, int]] | None = None,
    variant_string_tags: dict[int, dict[int, str]] | None = None,
) -> ForLoop | Next | Break | Continue | None:
    """Build a ForLoop, Next, Break or Continue from tag data, or return None.

    The clipboard decoder and the program file decoder both call this.
    """
    if class_name == "Next" and type_code == NEXT_TYPE_MARKER:
        func_code = tags.get(0x3218, _NEXT_FUNC_CODE)
        if func_code == _NEXT_FUNC_CODE:
            return Next()
        if func_code == _BREAK_FUNC_CODE:
            return Break()
        if func_code == _CONTINUE_FUNC_CODE:
            return Continue()
        return None

    if class_name == "For" and type_code == FOR_TYPE_MARKER:
        count = tag_value(tags, 0x6065)
        if not count:
            return None
        oneshot = tag_flag(tags, 0x11F8)
        return ForLoop(count=count, oneshot=oneshot)

    return None


_CSV_TYPES: dict[str, type[ForLoop | Next | Break | Continue]] = {
    "for": ForLoop,
    "next": Next,
    "break": Break,
    "continue": Continue,
}


def parse_af_call(call: AfCall) -> ForLoop | Next | Break | Continue:
    """Parse an AF AST call into a ForLoop, Next, Break or Continue."""
    return _CSV_TYPES[call.name]._read_token(call.to_token())


def _read_af_token(token: str, name: str, form: Callable[[str], str]) -> Instruction:
    """Read *token* as ``read_csv`` reads an AF cell, and return the instruction.

    Raise the error that ``read_csv`` raises for the token. Raise ``CsvReadError`` with
    ``form(token)`` when ``read_csv`` reads the token, but it is not a call named *name*."""
    from ..csv.converter import read_af_token  # the csv package imports this module

    return read_af_token(token, (name,), form)


def _empty_call_form(name: str, label: str) -> Callable[[str], str]:
    """Return the message function for a token that is not ``name()``. *label* names the
    instruction in the message."""
    return lambda token: f"Could not read {token!r} as a {label} instruction. Write it as {name}()."


def _check_empty_call(token: str, name: str, label: str) -> None:
    """Raise ``CsvReadError`` unless *token* is ``name()``, with no arguments."""
    text = token.strip()
    head = f"{name}("
    if not (text.startswith(head) and text.endswith(")") and not text[len(head) : -1].strip()):
        raise CsvReadError(_empty_call_form(name, label)(text))


SPEC = AfInstructionFamilySpec(
    family_name="loop",
    instruction_types=(ForLoop, Next, Break, Continue),
    binary_class_names=("For", "Next"),
    from_tags=from_tags,
    csv_names=tuple(_CSV_TYPES),
    parse_csv_call=parse_af_call,
)
