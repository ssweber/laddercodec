"""Build a rung from its circuit, and lay it out as CLICK's syntax check draws it.

A :class:`Circuit` says which contacts are in series, which are in parallel and which boxes
they feed.  It has no rows or columns.  :func:`lay_out` returns the rungs that CLICK's syntax
check draws for it::

    from laddercodec import Box, Branch, Circuit, Coil, Contact, Parallel, lay_out

    circuit = Circuit(
        Branch(
            conditions=(Contact("X001"), Parallel((Contact("X002"), Contact("C1")))),
            outputs=(Box(Coil("Y001")),),
        ),
        comment="Start the pump",
    )
    rungs = lay_out(circuit)

Every class here is frozen and can be hashed.  Each one stores its parts as tuples.  A part
that the class does not take raises :class:`~laddercodec.FieldError` with the code
``invalid-circuit``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeAlias

from .codes import Code
from .instructions.comparison import CompareContact
from .instructions.contact import Contact
from .model import Instruction, PinnedInstruction, Reason
from .operands.checks import Refusals
from .operands.message import says

if TYPE_CHECKING:
    from .decode import Rung

__all__ = ["Box", "Branch", "Circuit", "Parallel", "Series", "Term", "circuits", "lay_out"]

_CONTACT = "Contact('X001')"
_COIL_BOX = "Box(Coil('Y001'))"

#: The field that turns on each pin that an instruction can turn off.
_PIN_FLAGS = {
    ("Timer", ".reset"): "retained=True",
    ("Counter", ".down"): "down_enabled=True",
    ("Drum", ".jump"): "jump_enabled=True and a jump_step",
    ("Drum", ".jog"): "jog_enabled=True",
}


@dataclass(frozen=True, init=False)
class Series:
    """Terms in series, from left to right.

    ``Series(())``, an empty Series, is a wire.  It is allowed only as a leg of a
    :class:`Parallel`, where it is a wire-only Or leg.  CLICK holds such a leg, and its
    syntax check refuses it.  ``laddercodec.check()`` reports it.  The finding is C0002 when
    the wire is beside one contact.  It is C0001 when the wire is beside contacts in series.
    """

    terms: tuple[Term, ...]

    def __init__(self, terms: Iterable[Term]) -> None:
        with Refusals(self) as check:
            items = _store(self, check, "terms", terms, f"Series(({_CONTACT}, Contact('X002')))")
            for index, term in enumerate(items or ()):
                _check_term(check, f"terms[{index}]", term)


@dataclass(frozen=True, init=False)
class Parallel:
    """Two or more legs in parallel, drawn from the top down in the order given.

    A leg is a term.  ``Series(())`` as a leg is a wire-only Or leg.  At least one leg is
    not a wire.
    """

    legs: tuple[Term, ...]

    def __init__(self, legs: Iterable[Term]) -> None:
        example = f"Parallel(({_CONTACT}, Contact('X002')))"
        with Refusals(self) as check:
            items = _store(self, check, "legs", legs, example)
            if items is not None and len(items) < 2:
                one = " For one term, write the term without a Parallel." if items else ""
                check.refuse(
                    "legs",
                    says("has {count} leg{plural}", count=len(items), plural=_s(len(items))),
                    Reason.FORM,
                    code=Code.INVALID_CIRCUIT,
                    then=f"A Parallel needs two or more legs, such as {example}.{one}",
                )
            elif items and all(isinstance(leg, Series) and not leg.terms for leg in items):
                check.refuse(
                    "legs",
                    says("holds only wires"),
                    Reason.FORM,
                    code=Code.INVALID_CIRCUIT,
                    then="A Parallel needs at least one leg that is not a wire, "
                    f"such as Parallel(({_CONTACT}, Series(()))).",
                )
            for index, leg in enumerate(items or ()):
                _check_term(check, f"legs[{index}]", leg, leg=True)


@dataclass(frozen=True, init=False)
class Box:
    """An output box: an ``Instruction``, or ``"NOP"``, with the circuit of each pin it uses.

    ``pins`` maps the name of a pin, such as ``".reset"``, to the term that feeds it.  The
    names are those of ``instruction.pin_names()`` whose entry in ``pin_labels()`` is not
    ``None``.  You may pass a dict.  The box stores the pins as ``(name, term)`` pairs, in
    the instruction's pin order.  A pin that the instruction uses and that ``pins`` leaves
    out is drawn with nothing wired to it.  ``laddercodec.check()`` reports such a pin.

    ``enable`` says where each pin's term starts.  When ``enable`` is ``None``, each pin's
    term starts at the rail, and the box's main input is the net that the box hangs off.
    When you pass a term, the pins tee off the box's main input wire at the end of the
    conditions of the :class:`Branch` that holds the box.  The ``enable`` term and each
    pin's term start at that point, so ``enable`` is only the part of the main input after
    the tee.  ``Series(())`` as ``enable`` is a wire, for a main input with no contact after
    the tee.  A box with ``enable`` needs at least one pin term.  When no contact comes
    before the tee, the tee is at the rail, and ``lay_out()`` draws the pins from the rail.
    """

    instruction: Instruction | Literal["NOP"]
    pins: tuple[tuple[str, Term], ...]
    enable: Term | None

    def __init__(
        self,
        instruction: Instruction | Literal["NOP"],
        pins: Mapping[str, Term] | Iterable[tuple[str, Term]] = (),
        *,
        enable: Term | None = None,
    ) -> None:
        object.__setattr__(self, "instruction", instruction)
        object.__setattr__(self, "enable", enable)
        with Refusals(self) as check:
            if enable is not None:
                _check_term(check, "enable", enable, leg=True)
            is_box = isinstance(instruction, Instruction) or (
                isinstance(instruction, str) and instruction == "NOP"
            )
            if not is_box:
                check.refuse(
                    "instruction",
                    says("{instruction!r} is not an output instruction", instruction=instruction),
                    Reason.FORM,
                    code=Code.INVALID_CIRCUIT,
                    then=f"Write an Instruction or 'NOP', such as {_COIL_BOX}.",
                )
            pairs = _pairs(self, check, pins)
            names = instruction.pin_names() if isinstance(instruction, PinnedInstruction) else ()
            for index, (name, term) in enumerate(pairs):
                if is_box:
                    _check_pin(check, f"pins[{index}]", instruction, name)
                _check_term(check, f"pins[{index}]", term)
            pairs.sort(key=lambda pair: names.index(pair[0]) if pair[0] in names else len(names))
            object.__setattr__(self, "pins", tuple(pairs))
            if enable is not None and not pairs:
                check.refuse(
                    "enable",
                    says("is given, and the box has no pin term to tee off its input wire"),
                    Reason.CONFLICT,
                    code=Code.INVALID_CIRCUIT,
                    then="Put the term among the Branch's conditions, or pass pins.",
                )


@dataclass(frozen=True, init=False)
class Branch:
    """Conditions in series from a net, then the outputs that hang off their end.

    ``conditions`` are terms in series.  With none, the outputs hang off the net that the
    branch starts from, which is the rail for a :class:`Circuit`'s branch.  ``outputs``
    are boxes and branches, drawn from the top down in the order given.  A branch needs at
    least one output.
    """

    conditions: tuple[Term, ...]
    outputs: tuple[Box | Branch, ...]

    def __init__(
        self, conditions: Iterable[Term] = (), outputs: Iterable[Box | Branch] = ()
    ) -> None:
        example = f"Branch(({_CONTACT},), ({_COIL_BOX},))"
        with Refusals(self) as check:
            terms = _store(self, check, "conditions", conditions, example)
            for index, term in enumerate(terms or ()):
                _check_term(check, f"conditions[{index}]", term)
            items = _store(self, check, "outputs", outputs, example)
            if items == ():
                check.refuse(
                    "outputs",
                    says("is empty"),
                    Reason.MISSING,
                    code=Code.INVALID_CIRCUIT,
                    then=f"A Branch needs at least one output, such as {example}.",
                )
            for index, item in enumerate(items or ()):
                if not isinstance(item, (Box, Branch)):
                    check.refuse(
                        f"outputs[{index}]",
                        says("{item!r} is not a Box or a Branch", item=item),
                        Reason.FORM,
                        code=Code.INVALID_CIRCUIT,
                        then=f"Put an instruction in a Box, such as {_COIL_BOX}.",
                    )


@dataclass(frozen=True, init=False)
class Circuit:
    """One rung's circuit: a :class:`Branch` from the rail, and the rung's comment.

    The comment is Markdown text, as in ``Rung.comment``, or ``None``.
    """

    branch: Branch
    comment: str | None

    def __init__(self, branch: Branch, comment: str | None = None) -> None:
        object.__setattr__(self, "branch", branch)
        object.__setattr__(self, "comment", comment)
        with Refusals(self) as check:
            if not isinstance(branch, Branch):
                check.refuse(
                    "branch",
                    says("{branch!r} is not a Branch", branch=branch),
                    Reason.FORM,
                    code=Code.INVALID_CIRCUIT,
                    then="Write a Branch from the rail, such as "
                    f"Circuit(Branch(({_CONTACT},), ({_COIL_BOX},))).",
                )
            if comment is not None and not isinstance(comment, str):
                check.refuse(
                    "comment",
                    says("{comment!r} is not text", comment=comment),
                    Reason.FORM,
                    code=Code.INVALID_CIRCUIT,
                    then="Write the comment as a str, or pass None.",
                )


Term: TypeAlias = Contact | CompareContact | Series | Parallel
"""A term of a circuit: a ``Contact``, a ``CompareContact``, a ``Series`` or a ``Parallel``."""


def lay_out(circuit: Circuit) -> list[Rung]:
    """Return *circuit* as CLICK's syntax check draws it, one ``Rung`` for each CLICK rung.

    The list has more than one rung when outputs meet only at the rail.  CLICK splits such a
    circuit into one rung for each output, in order.  The comment goes on the first rung.
    Or legs and outputs are drawn from the top down in the order that the circuit gives.
    If the circuit has another output, ``lay_out`` drops a ``NOP`` that the rail feeds with
    no contact, and lays out the rest.  CLICK's syntax check does the same.

    ``lay_out`` draws any circuit that CLICK can hold, including the shapes that only CLICK's
    syntax check refuses, such as a wire-only Or leg or a contact that feeds only a ``NOP``.
    To find those shapes, call ``laddercodec.check()`` on the rungs that it returns.

    Raises :class:`~laddercodec.LayoutError` for a circuit that CLICK can't hold.  The
    error's ``code`` says why:

    - ``layout-too-tall``: a rung needs more than 32 rows;
    - ``layout-too-wide``: a rung needs more than the 31 condition columns, A to AE;
    - ``layout-cannot-draw``: two cells or two wires would fall on one place in the drawing;
    - ``layout-nop-split``: outputs meet only at the rail, and one of them is a ``NOP``
      behind a contact, or all of them are ``NOP`` boxes;
    - ``output-above-box-inputs`` or ``shared-input-net``, with ``click_id`` ``C000A``: an
      output comes before or after a box whose pin is used, and it hangs off the net of that
      box's main input, or off a net that the main input's circuit runs through.  The code is
      ``output-above-box-inputs`` for an output before the box, and ``shared-input-net`` for
      one after it.

    For ``layout-too-tall``, the error's ``rows`` is the number of rows that the rung needs.
    For ``layout-too-wide``, its ``term`` is the contact of *circuit* that does not fit.  See
    :class:`~laddercodec.LayoutError` for which contact that is.
    """
    from ._layout.build import lay_out as _lay_out

    return _lay_out(circuit)


def circuits(rung: Rung) -> list[Circuit]:
    """Return the circuit of *rung*, one ``Circuit`` for each CLICK rung in it.

    This is the reverse of :func:`lay_out`.  The first circuit is the rung's own, with the
    rung's comment.  Each later one is a rung that CLICK's syntax check splits off, because
    its outputs meet the others only at the rail.  *rung* can be laid out or drawn any other
    way, such as a rung that ``read_csv(..., as_written=True)`` or ``decode()`` returns.
    The grid can't show every detail of a circuit, so ``circuits`` returns some circuits in
    a plainer form:

    - A ``Series`` inside a ``Series``, or a ``Parallel`` directly inside a ``Parallel``,
      comes back as one block.  A ``Series`` among a ``Branch``'s conditions comes back as
      its terms.  A ``Series`` of one term comes back as that term.
    - An inner ``Branch`` joins the ``Branch`` around it when it has no conditions or is the
      only output.
    - A pinned box's instruction comes back with the default ``pin_rows`` of its class.
      ``lay_out()`` sets the rows of the pins, so they are not part of the circuit.
    - A box with ``enable`` whose tee has no contact before it comes back with the
      ``enable`` term among the conditions and no ``enable``, because its pins start at the
      rail.
    - A ``NOP`` that the rail feeds with no contact is not read when the rung has another
      output.  ``lay_out()`` drops it too.

    For a circuit ``c`` that is already in that form and that ``lay_out(c)`` draws as one
    rung, ``circuits(lay_out(c)[0]) == [c]``.  A wire-only Or leg, ``Series(())``, does not
    read back.  ``circuits`` raises ``LayoutError`` for it, as the list below says.

    A rung with no contact and no box that a rail or a contact reaches has no circuit, and
    ``circuits`` returns ``[]``.  CLICK's splits are not known for a rung that holds a
    ``NOP`` behind a contact, or whose outputs are all ``NOP``\\ s.  ``circuits`` splits it
    as it splits any other rung, although ``lay_out()`` refuses the result
    (``layout-nop-split``).

    Each contact of the rung appears exactly once in the circuits.  Raises
    :class:`~laddercodec.LayoutError` for a rung whose circuit can't be read that way.  The
    error's ``code`` says why:

    - ``not-series-parallel`` (C0001): the circuit is not series-parallel, such as a bridge,
      or a wire-only Or leg that ``lay_out()`` drew beside contacts in series;
    - ``shorted-contact`` (C0002): a wire joins the two sides of a contact, such as a
      wire-only Or leg that ``lay_out()`` drew beside one contact;
    - ``no-rail``, ``feeds-no-box``, ``no-coil`` or ``unpowered-box``: a contact or a box
      that no rail reaches, or a contact that feeds no box;
    - ``input-shares-enable`` or ``inputs-share-contacts``: a contact on the circuits of two
      box inputs, where one of them is a pin.  A box whose pins tee off its main input wire
      is not one of these.  ``circuits`` returns it with ``enable``;
    - ``inputs-from-different-branches`` (C000A): the pins of a box start from different
      places, such as one at the rail and one teed off the box's main input;
    - ``input-without-contact``: a wire from the rail feeds a pin with no contact;
    - ``invalid-circuit``: a contact that ``decode()`` could not read
      (``UnknownCondition``), or an output that is not an ``Instruction`` or ``"NOP"``;
    - ``layout-cannot-draw``: the circuit would hold a contact twice or not at all.
    """
    from ._layout.read import circuits as _circuits

    return _circuits(rung)


def _store(
    obj: object, check: Refusals, attr: str, value: object, example: str
) -> tuple[object, ...] | None:
    """Store *value* on *obj* as a tuple, and return the tuple.

    Refuse a value that is not a sequence of parts, such as one bare contact, store it as
    it is, and return None.
    """
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Iterable):
        object.__setattr__(obj, attr, value)
        check.refuse(
            attr,
            says("{value!r} is not a tuple of parts", value=value),
            Reason.FORM,
            code=Code.INVALID_CIRCUIT,
            then=f"Write a tuple, such as {example}.",
        )
        return None
    items = tuple(value)
    object.__setattr__(obj, attr, items)
    return items


def _pairs(box: Box, check: Refusals, pins: object) -> list[tuple[object, object]]:
    """Return the (name, term) pairs of *pins*, a mapping or pairs.

    Refuse anything else, and a name given twice.
    """
    example = "{'.reset': Contact('X002')}"
    if isinstance(pins, Mapping):
        pairs = list(pins.items())
    elif isinstance(pins, Iterable) and not isinstance(pins, (str, bytes)):
        pairs = list(pins)
    else:
        pairs = None
    if pairs is None or not all(isinstance(p, tuple) and len(p) == 2 for p in pairs):
        object.__setattr__(box, "pins", pins)
        check.refuse(
            "pins",
            says("{pins!r} is not a mapping of pin names to terms", pins=pins),
            Reason.FORM,
            code=Code.INVALID_CIRCUIT,
            then=f"Write a dict, such as {example}.",
        )
        return []
    for index, (name, _term) in enumerate(pairs):
        if any(name == earlier for earlier, _ in pairs[:index]):
            check.refuse(
                f"pins[{index}]",
                says("names the pin {name!r} twice", name=name),
                Reason.CONFLICT,
                code=Code.INVALID_CIRCUIT,
                then="Give each pin one term.",
            )
    return pairs


def _check_pin(check: Refusals, attr: str, instruction: object, name: object) -> None:
    """Refuse *name* unless it is a pin that *instruction* uses."""
    cls = "NOP" if isinstance(instruction, str) else type(instruction).__name__
    if not isinstance(instruction, PinnedInstruction):
        check.refuse(
            attr,
            says("{name!r} is not a pin of {cls}", name=name, cls=cls),
            Reason.CHOICE,
            code=Code.INVALID_CIRCUIT,
            then=f"A {cls} has no pins, so pass no pins.",
        )
        return
    names = instruction.pin_names()
    used = [n for n, label in zip(names, instruction.pin_labels(), strict=True) if label]
    if name not in names:
        listed = ", ".join(repr(n) for n in names)
        check.refuse(
            attr,
            says("{name!r} is not a pin of {cls}", name=name, cls=cls),
            Reason.CHOICE,
            code=Code.INVALID_CIRCUIT,
            then=f"Write one of {listed}, such as {{{names[0]!r}: Contact('X002')}}.",
        )
    elif name not in used:
        flag = _PIN_FLAGS.get((cls, str(name)))
        turn_on = f"Turn it on with {flag}" if flag else f"Turn it on in the {cls}"
        check.refuse(
            attr,
            says("{name!r} is turned off in this {cls}", name=name, cls=cls),
            Reason.CONFLICT,
            code=Code.INVALID_CIRCUIT,
            then=f"{turn_on}, or leave {name!r} out of pins.",
        )


def _check_term(check: Refusals, attr: str, term: object, *, leg: bool = False) -> None:
    """Refuse *term* unless it is a contact, a Series or a Parallel.

    An empty Series is refused unless *leg* is set, for a leg of a Parallel.
    """
    if isinstance(term, Series) and not term.terms and not leg:
        check.refuse(
            attr,
            says("Series(()) is empty, and an empty Series is a wire"),
            Reason.FORM,
            code=Code.INVALID_CIRCUIT,
            then="Use one only as a leg of a "
            f"Parallel, such as Parallel(({_CONTACT}, Series(()))).",
        )
    elif not isinstance(term, (Contact, CompareContact, Series, Parallel)):
        check.refuse(
            attr,
            says("{term!r} is not a contact or a circuit", term=term),
            Reason.FORM,
            code=Code.INVALID_CIRCUIT,
            then=f"Write a Contact, a CompareContact, a Series or a Parallel, such as {_CONTACT}.",
        )


def _s(count: int) -> str:
    """Return the plural ending for *count* items."""
    return "" if count == 1 else "s"
