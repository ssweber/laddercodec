"""Count the program steps of a project as CLICK's Program Size shows them.

CLICK holds at most 8,000 steps in a project.  Local Program Information and Syntax Check
show the box GUI-039 for a project with more.  This module counts the steps from the rungs as
CLICK's syntax check lays them out (``_layout.as_checked``).  A rung of one row lays out as
itself, so it is counted as it is written.

What each part of a program costs, by the rule:

- The main program costs 3 for the End that closes it.  A subroutine costs 4 for the Return
  that closes it.
- CLICK stops counting a program at its first End (in main) or Return (in a subroutine) that
  always runs.  An End or Return always runs when every condition cell of its row is a ``-`` or
  ``T`` wire.  The rungs after it cost nothing.  When that End or Return is alone on its rung,
  the rung costs nothing either.  A program with no such End or Return is counted as if one
  followed its last rung.  CLICK shows 0 steps for a project with such a program.
- A contact (NO, NC, edge, immediate) costs 1, whatever its bank and address, and a compare
  contact costs 3.  The contacts of a pin row, such as a ``.reset()`` row, cost the same.
- A rung with no contact on its first row costs 1 more, for the rail.  A comment costs
  nothing.  A rung with no contact and no output, or only a NOP, costs nothing.
- A rung with two or more outputs costs 1 more, and 1 more for each output with no contact on
  its own row.  The output on the first row counts as one without a contact.
- An OR block costs 1 more for each of its branches after the first that holds two or more
  elements in series.  A block that follows an element in series costs 1 more
  (:func:`_block_steps`).
- Each instruction costs what :data:`INSTRUCTION_COSTS` lists for it, whatever its operands
  and options.  An Out, a Set or a Reset of a range costs 2.  A text constant of L characters
  in a Copy, a Fill, a compare contact or a Search costs ``ceil((L - 1) / 2)`` more.  A Math
  costs what :func:`math_steps` returns, and a drum what :func:`_drum_steps` returns.

These rules give CLICK's Program Size for every case that CLICK measured, and ``steps()``
applies them to every form.  :attr:`StepCount.unmeasured` names two kinds of item.

An item that no rule covers costs a guess:

- Email, Home, Position and Velocity cost :data:`GUESSED_COST`, and 1 for every 2 characters
  of each of their fields.  CLICK measured none of them;
- a ``raw(...)`` instruction and an undecoded marker cost :data:`GUESSED_COST`.  An undecoded
  marker may stand for more steps than it costs here;
- a NOP on a rung with a contact or another output costs nothing, and is not an output.
  CLICK measured a NOP only alone on its rung;
- a condition that did not decode costs what a compare contact costs;
- the OR blocks of a laid-out rung that has no series-parallel tree cost 1 for each contact
  after the first (:func:`_shape_steps`).

An item that a rule covers, in a form past what CLICK measured, costs what the rule gives:

- a text constant of a length that :data:`MEASURED_TEXT_LENGTHS` does not list for its
  instruction, and a ``$hh`` code in a Copy or a Fill;
- a Math with a token whose key (:func:`_token_key`) is not in :data:`MEASURED_MATH_TOKENS`,
  a Math that keeps the text CLICK saved in another form, and a formula that does not parse;
- a drum of a kind and address length that CLICK did not measure (:func:`_drum_steps`);
- a Break or a Continue in a For/Next loop.  CLICK measured each only outside a loop;
- an OR block of a shape outside :data:`MEASURED_OR_SHAPES`, a rung whose outputs have a
  shape outside :data:`MEASURED_OUTPUT_SHAPES`, and a pin row with no contact.  A pin row
  with no contact costs 1, as the rail does.
"""

from __future__ import annotations

import dataclasses
import re
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from math import ceil
from typing import TYPE_CHECKING

from ._layout import as_checked, network_of_rung
from ._layout.tree import BoxItem, OutputBranch, ParallelNode, RungTree, SeriesNode, trees
from .errors import LaddercodecError
from .instructions import Tee, UnknownCondition
from .instructions.call import Call
from .instructions.coil import Coil
from .instructions.comparison import CompareContact
from .instructions.copy import BlockCopy, Copy, Fill, Pack, Unpack
from .instructions.counter import Counter
from .instructions.drum import Drum
from .instructions.email import Email
from .instructions.end import End
from .instructions.forloop import Break, Continue, ForLoop, Next
from .instructions.home import Home
from .instructions.math import Math, _reconstruct_expression
from .instructions.math_formula import Formula, Token, address_parts, parse
from .instructions.out_variant import OutVariant
from .instructions.position import PositionMove
from .instructions.raw import _decompose_blob, _fields_to_tag_dicts
from .instructions.return_ import Return
from .instructions.search import Search
from .instructions.shift import Shift
from .instructions.timer import Timer
from .instructions.velocity import VelocityMove
from .model import Condition, PinnedInstruction, Program, Project
from .operands.unchecked import stored_blob

if TYPE_CHECKING:
    from ._layout.tree import Node
    from .decode import Rung

__all__ = ["STEP_LIMIT", "StepCount", "steps"]

#: The most program steps that CLICK holds in a project.
STEP_LIMIT = 8000

#: The steps of the End that closes the main program.
MAIN_BASE = 3
#: The steps of the Return that closes a subroutine.
SUBROUTINE_BASE = 4
RAIL = 1
CONTACT = 1
COMPARE_CONTACT = 3
#: The guessed steps of an instruction of a kind that CLICK never measured, before its
#: fields.  It is above the cost that CLICK measured for each instruction other than a Math
#: or a drum.
GUESSED_COST = 8

#: The steps of each instruction by the rule, by its CSV name, without its contacts.
INSTRUCTION_COSTS: dict[str, int] = {
    "out": 1,
    "latch": 1,
    "reset": 1,
    "toggle": 1,
    "flasher": 4,
    "on_delay": 2,
    "off_delay": 2,
    "count_up": 2,
    "count_down": 2,
    "copy": 4,
    "blockcopy": 5,
    "fill": 4,
    "pack_bits": 5,
    "unpack_to_bits": 4,
    "pack_words": 5,
    "unpack_to_words": 4,
    "search": 6,
    "shift": 2,
    "call": 1,
    "return": 1,
    "end": 1,
    "for": 2,
    "next": 1,
    "break": 1,
    "continue": 1,
    "send": 7,
    "receive": 7,
}
#: The steps of a drum, without its contacts, by its kind: a base, and the steps for each
#: step of its pattern.  A drum with a long address costs 1 more (:func:`_drum_steps`).
DRUM_COSTS: dict[str, tuple[int, int]] = {
    "event_drum": (11, 1),
    "time_drum": (11, 1),
    "time_event_drum": (11, 2),
}
#: The kind of each drum that CLICK measured, and whether its addresses were long.
MEASURED_DRUMS: frozenset[tuple[str, bool]] = frozenset(
    {("event_drum", False), ("time_drum", False), ("time_drum", True), ("time_event_drum", True)}
)

#: The lengths of the text constants that CLICK measured, by the CSV name of the instruction
#: or ``"compare"``.  CLICK measured no text constant in a Fill or a compare contact.
MEASURED_TEXT_LENGTHS: dict[str, frozenset[int]] = {
    "copy": frozenset({1, 3}),
    "search": frozenset({1}),
}

#: The banks of the Math addresses that CLICK measured.
_MEASURED_MATH_BANKS = ("CTD", "DD", "DF", "DS", "SD", "TD", "X", "Y", "DH", "XD", "YD")
#: The key (:func:`_token_key`) of each kind of Math token that CLICK measured.  An address
#: is measured in every number of digits, a constant in every length and an operator in
#: every word.
MEASURED_MATH_TOKENS: frozenset[tuple[object, ...]] = frozenset(
    {
        *(("addr", bank, False) for bank in _MEASURED_MATH_BANKS),
        ("const", "H", "int", False),
        ("const", "H", "int", True),
        ("const", "W", "int", False),
        ("const", "UH", "int", False),
        ("const", "F", "real", False),
        *(("op", "mid", after) for after in ("(", "addr", "const", "func", "pi")),
        ("op", "start", "addr"),
        *((kind,) for kind in ("func", "(", ")", ",", ":", "pi")),
    }
)

#: The shape (:func:`_signature`) of each series from the rail that holds an OR block, and
#: that CLICK measured in a rung of one output.  A run of contacts in series is one ``"c"``
#: whatever its length.  An OR block is ``"or"`` and its branches in order.  A branch of one
#: contact is ``"1"``.
MEASURED_OR_SHAPES: frozenset[tuple[object, ...]] = frozenset(
    {
        # X001 OR X002, and three such legs.
        (("or", "1", "1"),),
        (("or", "1", "1", "1"),),
        # Contacts in series OR contacts in series.
        (("or", ("c",), ("c",)),),
        # A contact, then X001 OR X002.
        ("c", ("or", "1", "1")),
    }
)

#: The shape of the outputs (:func:`_output_shape`) of each rung that CLICK measured, after
#: whether the rung has contacts before its outputs.
MEASURED_OUTPUT_SHAPES: frozenset[tuple[object, ...]] = frozenset(
    {
        (False, ("box",)),
        (True, ("box",)),
        (True, ("box", "box")),
        (True, ("box", "box", "box")),
        (True, ("box", "box", "box", "box")),
        (True, ("box", ("branch", ("c",), ("box",)))),
        (True, (("branch", ("c",), ("box",)),) * 2),
        (True, (("branch", ("c",), ("box",)),) * 3),
    }
)

#: The CSV name of each instruction class that has one name.
_NAMES: dict[type, str] = {
    Copy: "copy",
    BlockCopy: "blockcopy",
    Fill: "fill",
    Search: "search",
    Shift: "shift",
    Call: "call",
    Return: "return",
    End: "end",
    ForLoop: "for",
    Next: "next",
    Break: "break",
    Continue: "continue",
    Math: "math",
    # These four write a raw(...) token.
    Email: "email",
    Home: "home",
    PositionMove: "position",
    VelocityMove: "velocity",
}
#: The instruction classes whose ``kind`` is their CSV name.
_KINDS = (Coil, OutVariant, Timer, Counter, Pack, Unpack, Drum)
#: The instructions that CLICK never measured, whose fields count (:func:`_field_steps`).
_FIELD_COUNTED = (Email, Home, PositionMove, VelocityMove)
#: The instructions whose text constants cost steps (:func:`_text_steps`).
_WITH_TEXT = (Copy, Fill, CompareContact, Search)

#: The wire strings of a condition cell.
_WIRES = frozenset({"", "-", "|", "T"})
#: The wires that run right.  An End or a Return on a row of these always runs.
_RUNS_RIGHT = frozenset({"-", "T"})
#: The prefixes of a Math constant as the internal formula stores it.
_CONSTANT_PREFIXES = ("UH", "H", "W", "F")
#: The bit banks of a Math, whose addresses cost :data:`BIT_ADDRESS` quarter steps each.
_BIT_BANKS = frozenset({"X", "Y", "C", "T", "SC"})
#: The quarter steps of a bit address in a Math, whatever its digits.  For an X or a Y
#: address, a weight of 1 or 2 gives each measured Math, and the rule takes the larger.
#: CLICK measured no C, T or SC address in a Math.
BIT_ADDRESS = 2
#: The tags of a Math blob that hold its formula: the display template with ``@`` for each
#: address, the internal formula, and the display formula.
_TEMPLATE_TAG = 0x61FF
_INTERNAL_TAG = 0x61FD
_DISPLAY_TAG = 0x6228
#: The Math operators, for a formula that does not parse.
_WORD_OPERATORS = frozenset({"+", "-", "*", "/", "^", "MOD", "AND", "OR", "XOR"})
#: A text constant in the CSV text of an instruction.
_TEXT_RE = re.compile(r'"((?:[^"]|"")*)"')


@dataclass(frozen=True)
class StepCount:
    """The program steps of a project, or of one program, as CLICK's Program Size shows them.

    Attributes
    ----------
    total:
        The steps of every program together.  CLICK holds at most :data:`STEP_LIMIT`.
    programs:
        The steps of each program, by ``Program.name``: the main program first, then each
        subroutine in its order.
    unmeasured:
        What the count holds that CLICK did not measure, sorted.  That is an item of a kind
        that CLICK never measured, whose cost is a guess, and an item that a rule covers in
        a form past what CLICK measured.  An instruction is named by its CSV name, such as
        ``"copy"``.  Email, Home, Position and Velocity are ``"email"``, ``"home"``,
        ``"position"`` and ``"velocity"``.  A compare contact is ``"compare"``, a NOP is
        ``"NOP"``, and a condition that did not decode is ``"unknown condition"``.  A rung
        shape is ``"OR shapes"``, ``"output shapes"`` or ``"pin shapes"``.
    """

    total: int
    programs: dict[str, int] = field(default_factory=dict)
    unmeasured: tuple[str, ...] = ()


def steps(project: Project | Program) -> StepCount:
    """Return the program steps of *project*, as CLICK's Program Size shows them.

    *project* can be a :class:`~laddercodec.Project` or one
    :class:`~laddercodec.Program`.  A ``Program`` with ``prog_idx`` 1 is counted as the main
    program, and any other as a subroutine.  Each rung is counted as CLICK's syntax check
    lays it out.  The decoding guide lists what each part of a program costs.
    """
    return _count(project, laid_out=True)


def at_most(project: Project) -> int:
    """Return a count that is never below ``steps(project).total``, without laying a rung out.

    A rung of more than one row is counted as it is written.  Its OR blocks, pins and outputs
    count 2 for each contact, 1 for each output and 2 for each row, and it counts 3 more for
    each output.  CLICK's layout keeps each contact and each output of the rung.  It can split
    the rung into one rung for each output at most.  Each of those rungs costs at most 1 for
    the rail, and at most 1 more than its outputs for two or more outputs.  The OR blocks
    cost at most 1 less than the contacts, and a pin with no contact costs 1.
    """
    return _count(project, laid_out=False).total


class _Tally:
    """What a count has found so far: the names of unmeasured items, and the loop depth."""

    def __init__(self, *, laid_out: bool) -> None:
        self.unmeasured: set[str] = set()
        self.loops = 0
        self.laid_out = laid_out

    def flag(self, name: str) -> None:
        self.unmeasured.add(name)


def _count(project: Project | Program, *, laid_out: bool) -> StepCount:
    if isinstance(project, Project):
        programs = [(project.main, True), *((sub, False) for sub in project.subroutines)]
    else:
        programs = [(project, project.prog_idx == 1)]
    tally = _Tally(laid_out=laid_out)
    counts: dict[str, int] = {}
    total = 0
    for program, is_main in programs:
        tally.loops = 0
        count = _program_steps(program.rungs, is_main, tally)
        counts[program.name] = count
        total += count
    return StepCount(total, counts, tuple(sorted(tally.unmeasured)))


def math_steps(
    formula: Formula, source: str | None = None, mode: str = "decimal"
) -> tuple[int, bool]:
    """Return the steps of a Math with *formula* in *mode*, and whether CLICK measured each
    of its kinds of token.

    The count is ``3 + ceil(Q / 4) + constants``.  Q adds up quarter steps:

    - each digit of a register address: 1.  ``DS1`` has 1, ``DS101`` 3 and ``DS1000`` 4.
      The bank letters cost nothing, and both ends of a range count;
    - a bit address (X, Y, C, T, SC): :data:`BIT_ADDRESS`, whatever its digits;
    - an operator (``+ - * / ^ MOD AND OR XOR``) before a constant or ``PI``: 2;
    - a sign at the start, before an address, such as the ``-`` of ``- DS101``: 0;
    - any other operator: 3;
    - an integer constant: D - 1.  D is the length of the constant as CLICK stores it,
      without its ``H``, ``W`` or ``UH`` prefix and its sign.  ``5`` and ``-2`` have 0,
      ``100`` has 2, ``10000`` has 4, and the hex ``FFFFh`` is stored as ``UH65535`` and
      has 4;
    - a real constant, one with ``.`` or ``E``: 2;
    - each parenthesis: 1;
    - a range colon: 4;
    - a function name or ``PI``: 2 for 2 or 3 letters, and 4 for 4 letters;
    - a comma: 0.

    constants adds ``ceil(D / 4) - 1`` for each real constant.  D is the length of the
    constant as CLICK stores it, without its ``F`` prefix.

    For a colon and an X or Y address, two weights fit every measured formula, and the
    rule takes the larger.

    The second value is whether the key of each token (:func:`_token_key`) is in
    :data:`MEASURED_MATH_TOKENS`.

    *source* is the text that *formula* was parsed from.  When it is given, the digits of
    each address are counted as *source* writes them, such as 3 for ``DS001``.
    """
    quarters = 0
    constants = 0
    measured = True
    tokens = formula.tokens
    for at, token in enumerate(tokens):
        kind = token.kind
        before = tokens[at - 1].kind if at else None
        after = tokens[at + 1].kind if at + 1 < len(tokens) else None
        if _token_key(tokens, at, source) not in MEASURED_MATH_TOKENS:
            measured = False
        if kind == "addr":
            parts = address_parts(token.text)
            if parts is not None and parts[0] in _BIT_BANKS:
                quarters += BIT_ADDRESS
                continue
            quarters += sum(1 for c in _written(token, source) if c.isdigit())
        elif kind == "const":
            stored = _stored_digits(token.internal or token.text)
            if token.real is None:
                # Each character after the first, without a sign.
                quarters += max(len(stored.lstrip("+-")) - 1, 0)
            else:
                quarters += 2
                constants += ceil(len(stored) / 4) - 1
        elif kind == "op":
            if before is None and after == "addr":
                # A sign at the start, before an address, costs nothing.
                continue
            quarters += 2 if after in ("const", "pi") else 3
        elif kind in ("(", ")"):
            quarters += 1
        elif kind == ":":
            quarters += 4
        elif kind == ",":
            continue
        elif kind in ("func", "pi"):
            quarters += 2 if len(token.text) <= 3 else 4
    return 3 + ceil(quarters / 4) + constants, measured


def _token_key(tokens: Sequence[Token], at: int, source: str | None = None) -> tuple[object, ...]:
    """Return the kind of the Math token at *at* in *tokens*, for :data:`MEASURED_MATH_TOKENS`.

    An address is its bank, and whether it ends in ``u`` as *source* writes it.  A constant
    is its prefix as CLICK stores it, whether it is real, and whether it has a sign.  An
    operator is where it stands (at the start, after ``(`` or ``,``, or elsewhere), and the
    kind of the token after it.  Any other token is its kind.
    """
    token = tokens[at]
    kind = token.kind
    if kind == "addr":
        written = _written(token, source)
        parts = address_parts(token.text)
        bank = parts[0] if parts is not None else ""
        return (kind, bank, written[-1:] in ("u", "U"))
    if kind == "const":
        internal = token.internal or token.text
        prefix = next((p for p in _CONSTANT_PREFIXES if internal.startswith(p)), "")
        stored = _stored_digits(internal)
        real = "real" if token.real is not None else "int"
        return (kind, prefix, real, stored[:1] in ("+", "-"))
    if kind == "op":
        before = tokens[at - 1].kind if at else None
        after = tokens[at + 1].kind if at + 1 < len(tokens) else None
        where = "start" if before is None else ("open" if before in ("(", ",") else "mid")
        return (kind, where, after)
    return (kind,)


def _written(token: Token, source: str | None) -> str:
    """Return *token* as *source* writes it, or its text when *source* is not given."""
    if source is not None and token.span is not None:
        return source[token.span[0] : token.span[1]]
    return token.text


def _stored_digits(text: str) -> str:
    """Return a constant as the internal formula stores it, without its prefix."""
    for prefix in _CONSTANT_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def _program_steps(rungs: Iterable[Rung], is_main: bool, tally: _Tally) -> int:
    """Return the steps of a program of *rungs*, with the End or Return that closes it.

    When ``tally.laid_out`` is false, a rung of more than one row is counted as it is
    written, and 3 more for each output (:func:`at_most`).
    """
    closing = End if is_main else Return
    count = MAIN_BASE if is_main else SUBROUTINE_BASE
    for rung in rungs:
        tall = len(rung.instructions) > 1
        for part in _parts(rung) if tally.laid_out else [rung]:
            rows = _rows(part)
            stop = any(
                isinstance(token, closing) and _always_runs(cells) for _, token, cells in rows
            )
            if stop and len(rows) == 1:
                # The base already counts a closing End or Return that is alone on its rung.
                return count
            count += _part_steps(part, rows, tally)
            if tall and not tally.laid_out:
                count += 3 * sum(1 for _, token, _ in rows if token not in ("", None))
            if stop:
                return count
    return count


def _parts(rung: Rung) -> list[Rung]:
    """Return the rungs that CLICK's syntax check reads in place of *rung*.

    A rung of one row lays out as itself, the same contacts in series before one output.
    """
    if len(rung.instructions) == 1:
        return [rung]
    return [part for part, _ in as_checked(rung)]


def _always_runs(cells: Sequence[object]) -> bool:
    return all(isinstance(c, str) and c in _RUNS_RIGHT for c in cells)


#: A row as the count reads it: its contacts, its AF token and its condition cells.
_Row = tuple[list[object], object, Sequence[object]]


def _rows(part: Rung) -> list[_Row]:
    """Return the rows of *part* as the CSV writes them.

    A box with slots above its main input, such as a count_down, sits on the first of its
    slots, and its main input's row holds a NOP.  The CSV writes the box on its main input's
    row, without the rows of the unused slots above it.  This function does the same.
    """
    conditions = list(part.conditions)
    tokens = list(part.instructions)
    dropped: set[int] = set()
    for at, token in enumerate(tokens):
        if isinstance(token, PinnedInstruction) and token.lead_rows:
            main = at + token.pin_rows[token.lead_rows - 1]
            if main < len(tokens) and tokens[main] == "NOP":
                tokens[main] = token
                tokens[at] = ""
                dropped.update(r for r in range(at, main) if not _contacts(conditions[r]))
    return [
        (_contacts(conditions[r]), tokens[r], conditions[r])
        for r in range(len(tokens))
        if r not in dropped
    ]


def _contacts(cells: Sequence[object]) -> list[object]:
    found: list[object] = []
    for cell in cells:
        if isinstance(cell, str) and cell in _WIRES:
            continue
        found.append(cell.contact if isinstance(cell, Tee) else cell)
    return found


def _part_steps(part: Rung, rows: list[_Row], tally: _Tally) -> int:
    """Return the steps of one rung as CLICK's syntax check lays it out."""
    if all(not contacts and token in ("", None, "NOP") for contacts, token, _ in rows):
        # A rung with no contact and no output but a NOP costs nothing.
        return 0
    count = 0 if rows and rows[0][0] else RAIL
    outputs = 0
    bare = 0
    for index, (contacts, token, _) in enumerate(rows):
        count += sum(_contact_steps(c, tally) for c in contacts)
        if token == "" or token is None:
            continue
        if token == "NOP":
            # CLICK measured a NOP only alone on its rung, where it costs nothing.
            tally.flag("NOP")
            continue
        count += _instruction_steps(token, tally)
        outputs += 1
        if index == 0 or not contacts:
            bare += 1
    if outputs >= 2:
        count += 1 + bare
    if len(part.instructions) > 1:
        count += _shape_steps(part, rows, outputs, tally)
    return count


def _shape_steps(part: Rung, rows: list[_Row], outputs: int, tally: _Tally) -> int:
    """Return the steps of the OR blocks, pins and output branches of *part*, a rung of two
    or more rows.

    When the rung is laid out, they are read from its series-parallel tree
    (:func:`_tree_steps`).  A laid-out rung with no such tree costs a guess: 1 for each
    contact after the first.  A rung that is not laid out counts 2 for each contact, 1 for
    each output and 2 for each row.  That is at or above the steps that :func:`_tree_steps`
    returns for any rung with as many contacts, outputs and rows.
    """
    contacts = sum(len(c) for c, _, _ in rows)
    if tally.laid_out:
        try:
            found = trees(network_of_rung(part))
        except LaddercodecError:
            found = []
        if len(found) == 1:
            return _tree_steps(found[0], tally)
        tally.flag("OR shapes")
        return max(contacts - 1, 0)
    return 2 * contacts + outputs + 2 * len(rows)


def _tree_steps(tree: RungTree, tally: _Tally) -> int:
    """Return the steps of the OR blocks, pins and output branches of one laid-out rung.

    The blocks cost what :func:`_block_steps` gives.  A pin with no contact costs
    :data:`RAIL`.  The tally names each shape that CLICK did not measure: an OR block
    outside :data:`MEASURED_OR_SHAPES`, a pin with no contact, a pin that tees off its box's
    input wire, and outputs outside :data:`MEASURED_OUTPUT_SHAPES`.
    """
    branch = tree.branch
    outputs = _output_shape(branch)
    count = _block_steps(branch.series, preceded=False)
    if _block_count(branch.series) and (
        outputs != ("box",) or _signature(branch.series) not in MEASURED_OR_SHAPES
    ):
        tally.flag("OR shapes")
    for sub in _branches(branch):
        count += _block_steps(sub.series, preceded=True)
        if _block_count(sub.series):
            tally.flag("OR shapes")
    for after_tee in _after_tees(branch):
        count += _block_steps(after_tee, preceded=True)
        if _block_count(after_tee):
            tally.flag("OR shapes")
    for pin in tree.pins.values():
        if not pin.series:
            tally.flag("pin shapes")
            count += RAIL
            continue
        if pin.teed:
            # CLICK did not measure a pin that tees off its box's input wire.
            tally.flag("pin shapes")
        count += _block_steps(pin.series, preceded=pin.teed)
        if _block_count(pin.series):
            tally.flag("OR shapes")
    if (bool(branch.series), outputs) not in MEASURED_OUTPUT_SHAPES:
        tally.flag("output shapes")
    return count


def _terms(node: Node) -> list[Node]:
    """Return the elements in series of *node*, a branch of an OR block."""
    return list(node.children) if isinstance(node, SeriesNode) else [node]


def _block_steps(terms: Sequence[Node], *, preceded: bool) -> int:
    """Return the steps of the OR blocks among *terms*, a series, besides their contacts.

    A branch of a block after its first costs 1 when it holds two or more elements in
    series.  A block costs 1 when an element comes before it in series.  Set *preceded*
    when contacts come before *terms*, as for the branch of an output.  The blocks inside a
    branch count the same way.
    """
    count = 0
    for at, term in enumerate(terms):
        if not isinstance(term, ParallelNode):
            continue
        if at or preceded:
            count += 1
        for index, child in enumerate(term.children):
            series = _terms(child)
            if index and len(series) >= 2:
                count += 1
            count += _block_steps(series, preceded=False)
    return count


def _block_count(terms: Sequence[Node]) -> int:
    """Return the number of OR blocks among *terms*, and inside their branches."""
    return sum(
        1 + sum(_block_count(_terms(child)) for child in term.children)
        for term in terms
        if isinstance(term, ParallelNode)
    )


def _signature(terms: Sequence[Node]) -> tuple[object, ...]:
    """Return the shape of *terms*, a series, for :data:`MEASURED_OR_SHAPES`."""
    shape: list[object] = []
    for term in terms:
        if isinstance(term, ParallelNode):
            branches = tuple(
                "1"
                if not isinstance(child, (SeriesNode, ParallelNode))
                else _signature(_terms(child))
                for child in term.children
            )
            shape.append(("or", *branches))
        elif not shape or shape[-1] != "c":
            shape.append("c")
    return tuple(shape)


def _output_shape(branch: OutputBranch) -> tuple[object, ...]:
    """Return the shape of the outputs of *branch*, for :data:`MEASURED_OUTPUT_SHAPES`.

    Each output is ``"box"``.  A branch of contacts before outputs is ``"branch"``, the shape
    of its contacts (:func:`_signature`) and the shape of its outputs.
    """
    return tuple(
        "box"
        if isinstance(item, BoxItem)
        else ("branch", _signature(item.series), _output_shape(item))
        for item in branch.items
    )


def _branches(branch: OutputBranch) -> list[OutputBranch]:
    """Return each branch of contacts inside *branch*, at any depth."""
    found: list[OutputBranch] = []
    for item in branch.items:
        if isinstance(item, OutputBranch):
            found += [item, *_branches(item)]
    return found


def _after_tees(branch: OutputBranch) -> list[list[Node]]:
    """Return the terms of each main input after a tee inside *branch*, at any depth."""
    found: list[list[Node]] = []
    for item in [branch, *_branches(branch)]:
        found += [box.after_tee for box in item.items if isinstance(box, BoxItem) and box.after_tee]
    return found


def _contact_steps(contact: object, tally: _Tally) -> int:
    if isinstance(contact, CompareContact):
        return COMPARE_CONTACT + _text_steps(contact, "compare", tally)
    if isinstance(contact, Condition):
        return CONTACT
    tally.flag("unknown condition" if isinstance(contact, UnknownCondition) else "condition")
    return COMPARE_CONTACT


def _instruction_steps(token: object, tally: _Tally) -> int:
    name = _name(token)
    if isinstance(token, Math):
        return _math_steps(token, tally)
    if isinstance(token, ForLoop):
        tally.loops += 1
    elif isinstance(token, Next):
        tally.loops = max(tally.loops - 1, 0)
    elif isinstance(token, (Break, Continue)) and tally.loops:
        tally.flag(name)
    if isinstance(token, Drum):
        return _drum_steps(token, name, tally)
    if name not in INSTRUCTION_COSTS:
        tally.flag(name)
        return GUESSED_COST + _field_steps(token)
    if isinstance(token, Coil) and token.range_end is not None:
        return 2
    return INSTRUCTION_COSTS[name] + _text_steps(token, name, tally)


def _text_steps(token: object, name: str, tally: _Tally) -> int:
    """Return the steps of the text constants of *token*, besides the instruction's own.

    A text of L characters in a Copy, a Fill, a compare contact or a Search costs
    ``ceil((L - 1) / 2)``.  A ``$hh`` code in a Copy or a Fill counts as a text of its
    characters, such as 3 for ``$0D``.  The tally names *name* for a length that
    :data:`MEASURED_TEXT_LENGTHS` does not list, and for a ``$hh`` code.
    """
    if not isinstance(token, _WITH_TEXT):
        return 0
    lengths = _text_lengths(token)
    code = _source(token).strip()
    if code.startswith("$"):
        lengths.append(len(code))
        tally.flag(name)
    measured = MEASURED_TEXT_LENGTHS.get(name, frozenset())
    if any(length not in measured for length in lengths):
        tally.flag(name)
    return sum(ceil((length - 1) / 2) for length in lengths if length)


def _text_lengths(token: object) -> list[int]:
    """Return the length of each text constant of *token*, as its CSV text quotes it."""
    try:
        text = token.to_csv()  # ty: ignore[missing-attribute]
    except (LaddercodecError, NotImplementedError):
        return []
    if not isinstance(text, str):
        return []
    return [len(t.replace('""', '"')) for t in _TEXT_RE.findall(text)]


def _source(token: object) -> str:
    """Return the source of *token*, a Copy or a Fill, or ``""`` for any other instruction.

    A source that is not text, such as one that a decoder kept with its refusal, is ``""``.
    """
    source = token.source if isinstance(token, Copy) else getattr(token, "value", "")
    if not isinstance(token, (Copy, Fill)) or not isinstance(source, str):
        return ""
    return source


def _field_steps(token: object) -> int:
    """Return 1 step for every 2 characters of each field of *token* that holds a value.

    Only Email, Home, Position and Velocity count their fields.  CLICK never measured them.
    """
    if not isinstance(token, _FIELD_COUNTED) or not dataclasses.is_dataclass(token):
        return 0
    values = (getattr(token, f.name) for f in dataclasses.fields(token))
    return sum(ceil(len(v) / 2) for v in values if isinstance(v, str))


def _drum_steps(drum: Drum, name: str, tally: _Tally) -> int:
    """Return the steps of *drum*, without its contacts.

    A drum costs what :data:`DRUM_COSTS` gives for its kind and the steps of its pattern.
    Its outputs and presets cost nothing.  It costs 1 more when its current step has 4
    digits, its accumulator 3 or more, or its completion flag 4 or more.

    In each drum that CLICK measured, these three addresses and the outputs and events were
    all long or all short.  Only a long drum held a register preset.  The tally names
    *name* for a drum past that: one whose addresses are long and short together, or that
    holds a register preset and is short.  It names
    *name* too for a kind that CLICK measured only long or only short
    (:data:`MEASURED_DRUMS`), in the other length.  An output or an event is long when it
    has 4 digits.
    """
    base, per_step = DRUM_COSTS.get(name, DRUM_COSTS["time_event_drum"])
    if name not in DRUM_COSTS or not drum.pattern:
        tally.flag(name)
    step, flag, acc = (
        _digits(a) for a in (drum.current_step, drum.completion_flag, drum.accumulator)
    )
    long_address = step >= 4 or acc >= 3 or flag >= 4
    lengths = [step >= 4, flag >= 4]
    if drum.accumulator:
        lengths.append(acc >= 3)
    lengths += [_digits(a) >= 4 for a in (*drum.outputs, *drum.events) if a]
    registers = any(isinstance(p, str) and p[:1].isalpha() for p in drum.presets)
    if (
        len(set(lengths)) > 1
        or (registers and not long_address)
        or (name, long_address) not in MEASURED_DRUMS
    ):
        tally.flag(name)
    return base + per_step * len(drum.pattern) + long_address


def _digits(address: object) -> int:
    """Return the number of digits in *address*, or 0 for a value that is not text."""
    return sum(c.isdigit() for c in address) if isinstance(address, str) else 0


def _math_steps(token: Math, tally: _Tally) -> int:
    """Return the steps of *token*, and have the tally name ``"math"`` past what CLICK measured.

    A decoded Math that keeps the text CLICK saved, such as ``DS001`` for ``DS1``, counts the
    rule over that text.
    """
    mode = str(token.mode)
    stored = None
    if getattr(token, "_read_in_another_form", False):
        stored = _stored_expression(stored_blob(token))
        tally.flag("math")
    if stored is not None:
        count, measured = _formula_steps(stored, mode, source=True)
    else:
        count, measured = _formula_steps(str(token.expression), mode)
    if not measured:
        tally.flag("math")
    return count


def _stored_expression(blob: bytes | None) -> str | None:
    """Return the formula of a Math blob as CLICK saved it, with each address as typed."""
    if blob is None:
        return None
    try:
        _, _, _, _, fields = _decompose_blob(blob)
    except (ValueError, struct.error):
        return None
    tags = _fields_to_tag_dicts(fields)[0]
    return _reconstruct_expression(
        tags.get(_TEMPLATE_TAG, ""), tags.get(_INTERNAL_TAG, "")
    ) or tags.get(_DISPLAY_TAG)


@lru_cache(maxsize=1024)
def _formula_steps(expression: str, mode: str, *, source: bool = False) -> tuple[int, bool]:
    """Return the steps of a Math with *expression* in *mode*, and whether CLICK measured each
    of its kinds of token.

    Set *source* to count the digits of each address as *expression* writes them.  The parse
    takes most of the time of a count.  The results are cached, so a formula that a project
    repeats is parsed once.
    """
    try:
        formula = parse(expression, mode)
    except LaddercodecError:
        # A Math that keeps a refusal of its formula, such as one that a decoder built.
        return _word_steps(expression.split(), mode), False
    return math_steps(formula, expression if source else None, mode)


def _word_steps(words: list[str], mode: str) -> int:
    """Return the rule of :func:`math_steps` over the words of a formula that does not parse.

    Each word is read as the token that it looks like.  A word that looks like no token
    counts as an integer constant.
    """
    quarters = 0
    constants = 0
    for at, word in enumerate(words):
        upper = word.upper()
        after = words[at + 1].upper() if at + 1 < len(words) else ""
        parts = address_parts(upper)
        if parts is not None:
            if parts[0] in _BIT_BANKS:
                quarters += BIT_ADDRESS
            else:
                quarters += sum(1 for c in word if c.isdigit())
        elif upper in _WORD_OPERATORS:
            follows_constant = after == "PI" or (
                after[:1].isdigit() and address_parts(after) is None
            )
            quarters += 2 if follows_constant else 3
        elif word in ("(", ")"):
            quarters += 1
        elif word == ",":
            continue
        elif word == ":":
            quarters += 4
        elif word.isalpha():
            quarters += 2 if len(word) <= 3 else 4
        else:
            real = mode == "decimal" and ("." in word or "E" in upper)
            digits = (word[:-1] if upper.endswith("H") else word).lstrip("+-")
            if real:
                quarters += 2
                constants += max(ceil(len(digits) / 4) - 1, 0)
            else:
                quarters += max(len(digits) - 1, 0)
    return 3 + ceil(quarters / 4) + constants


def _name(token: object) -> str:
    """Return the CSV name of *token*, such as ``"out"`` or ``"copy"``."""
    if isinstance(token, str):
        return token
    if isinstance(token, _KINDS) and isinstance(token.kind, str):
        return token.kind
    for cls, name in _NAMES.items():
        if isinstance(token, cls):
            return name
    try:
        text = token.to_csv()  # ty: ignore[missing-attribute]
    except (LaddercodecError, NotImplementedError, AttributeError):
        return type(token).__name__
    return text.split("(", 1)[0] if isinstance(text, str) else type(token).__name__
