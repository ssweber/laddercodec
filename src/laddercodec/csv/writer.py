"""CSV writer — Rung objects to CSV v1 format.

Converts ``Rung`` objects (from ``decode()``) into canonical CSV files
that round-trip through ``read_csv()`` and back to ``encode()``.

Public API
----------

    write_csv(path, rungs)              — rungs and circuits → CSV file
    csv_rows(rungs)                     — rungs and circuits → the file's rows after the header
    decoded_rung_to_rows(rung)          — Rung → list of CSV row lists

Layout
------

When laddercodec can lay out a rung, the writer writes it as CLICK's syntax
check draws it (``docs/internals/layout.md``), and the file reads back to
exactly that drawing.  If CLICK would split the rung, the writer writes the
rungs that CLICK splits it into.  A rung that has no layout keeps its cells
where they are.  That happens when it holds only wires and unwired NOPs, when
the layout cannot draw it, or when ``laddercodec.check()`` reports a finding
other than an unwired box input or a contact that feeds only a NOP.

Pin row reconstruction
----------------------

In the binary format, flags in the blob say which pins are in use, such as
the flag for a retained timer.  The blob's part bytes hold the row of each
pin (``pin_rows``).  In the CSV format, each pin in use is a pin row, such
as ``.reset()``, on that row.  The OR-leg rows between pins stay in place.

Tall instruction padding
------------------------

A tall AF instruction spans several rows.  Rows below its token that hold
only blank cells and vertical wires (``|``) are padding.  The writer leaves
out the padding rows at the end of the instruction.  When ``read_csv()``
reads the file, it pads the instruction back to its height and puts the
vertical wires back.
"""

from __future__ import annotations

import csv as csv_mod
import warnings
from collections.abc import Iterable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import cast, get_args

from .._grid import _check_shape
from .._layout import LayoutError, circuit, drawn, rows_needed
from ..circuit import Circuit, lay_out
from ..decode import Rung
from ..encode import MAX_ROWS
from ..errors import CsvWriteError
from ..instructions import (
    CompareContact,
    Condition,
    Instruction,
    RawInstruction,
    Tee,
    UnknownCondition,
    UnknownInstruction,
)
from ..model import PinnedInstruction
from ..operands.unchecked import needs_stored_blob, refusals, stored_blob, unchecked
from ..undecoded import Undecoded, UndecodedRungWarning, UndecodedStop, marker_rung
from .ast import AfCall
from .contract import CONDITION_COLUMNS, CSV_HEADER
from .converter import (
    _is_blank_row,
    _lay_out_literal,
    _literal_of,
    af_node_to_token,
    condition_node_to_token,
    pinned_gap_height,
    reads_back,
)
from .parser import _parse_single_rung_rows
from .token_parser import parse_af_token, parse_condition_token

# ---------------------------------------------------------------------------
# Token serialization
# ---------------------------------------------------------------------------


def _token_to_csv(token: object) -> str:
    """Serialize a condition or AF token to its CSV string."""
    if isinstance(token, (Tee, Condition, Instruction)):
        return token.to_csv()
    if isinstance(token, UnknownCondition):
        raise CsvWriteError(
            f"Cannot serialize unknown condition to CSV (raw {len(token.raw)} bytes)"
        )
    if isinstance(token, UnknownInstruction):
        raise CsvWriteError(
            f"Cannot serialize unknown instruction to CSV (raw {len(token.raw)} bytes)"
        )
    # Wire tokens and plain strings ("", "-", "|", "T", "+", "+|", "-!", "-|", "NOP") are
    # already CSV text.
    return str(token)


# ---------------------------------------------------------------------------
# Rung → CSV rows
# ---------------------------------------------------------------------------


def _is_padding_row(conditions: Sequence[object]) -> bool:
    """Return True if every cell of the row is blank or a vertical wire (``|``).

    Such a row is padding below a tall instruction.  The read rebuilds each
    ``|`` from the wire in the row above, so the writer can leave the row out.
    """
    return all(c in ("", "|") for c in conditions)


def _append_data_row(
    rows: list[list[str]],
    data_row_count: int,
    conditions: Sequence[object],
    af: object,
) -> int:
    """Append one CSV data row to *rows* and return *data_row_count* plus one."""
    marker = "R" if data_row_count == 0 else ""
    rows.append([marker] + [_token_to_csv(c) for c in conditions] + [_token_to_csv(af)])
    return data_row_count + 1


def _followed_by_floating_row(af_tokens: Sequence[object], span_end: int) -> bool:
    """Return True if the row just below a tall instruction's rows has a blank AF cell, or
    holds a box with lead slots.

    If so, the writer must keep the instruction's padding rows.  Otherwise the
    read would take the blank-AF row as one of the instruction's rows, and that
    row and the rows below it would move up.  An AF instruction or the end of
    the rung after the span holds the rows in place, and the padding rows can
    be left out.  The exception is a box with lead slots, the slots above its
    main input.  Its lead rows are written as blank-AF rows above its token,
    so this returns True for it too.
    """
    if span_end >= len(af_tokens):
        return False
    following = af_tokens[span_end]
    return following == "" or (isinstance(following, PinnedInstruction) and following.lead_rows > 0)


def _emit_blank_continuation(
    rows: list[list[str]],
    data_row_count: int,
    conditions: Sequence[object],
    keep_positional: bool = False,
) -> int:
    """Append a continuation row of a tall instruction, with a blank AF cell.

    Leave out a padding row, one with only blank cells and ``|`` wires,
    because the read pads the instruction back to its height.  With
    *keep_positional*, write the padding row anyway, so that the rows after
    it keep their place on read.  Return the new data row count.
    """
    if not keep_positional and _is_padding_row(conditions):
        return data_row_count
    return _append_data_row(rows, data_row_count, conditions, "")


def _require_blank_af(af: object, *, message: str) -> None:
    """Raise ``CsvWriteError(message)`` if *af*, a continuation row's AF cell, is not blank."""
    if af != "":
        raise CsvWriteError(message)


def _emit_pin_gap(
    rows: list[list[str]],
    data_row_count: int,
    gap: Sequence[Sequence[object]],
    unused_pins: int,
) -> int:
    """Append the rows between two slots of a pinned block, before a used pin.

    Leave out as many padding rows at the end of *gap* as the converter adds
    back for the unused pins in between (``pinned_gap_height``).  The used pin
    then lands on its own row on read.  Return the new data row count.
    """
    keep = len(gap)
    for drop in range(min(unused_pins, len(gap)), 0, -1):
        if all(_is_padding_row(row) for row in gap[-drop:]) and (
            pinned_gap_height(gap[:-drop], unused_pins) == len(gap)
        ):
            keep = len(gap) - drop
            break
    for row in gap[:keep]:
        data_row_count = _append_data_row(rows, data_row_count, row, "")
    return data_row_count


def _emit_box_tail(
    rows: list[list[str]],
    data_row_count: int,
    tail: Sequence[Sequence[object]],
    keep_positional: bool,
) -> int:
    """Append the rows of a pinned block after its last used pin.

    Leave out the padding rows at the end, because the read pads the box back
    to its height.  With *keep_positional*, keep them, because a blank-AF row
    follows the box.
    Return the new data row count.
    """
    last = len(tail) - 1
    if not keep_positional:
        last = max((i for i, row in enumerate(tail) if not _is_padding_row(row)), default=-1)
    for row in tail[: last + 1]:
        data_row_count = _append_data_row(rows, data_row_count, row, "")
    return data_row_count


def _emit_pinned_block(
    rows: list[list[str]],
    data_row_count: int,
    condition_rows: Sequence[Sequence[object]],
    af_tokens: Sequence[object],
    start: int,
    af: PinnedInstruction,
) -> tuple[int, int]:
    """Append the rows of a box whose slots sit at ``af.pin_rows``.

    Return ``(new_count, consumed_rows)``.

    Write the lead slots, the slots above the main input, as blank-AF rows
    before the instruction token.  Write the token on the main input's row.
    In the decoded rung, that row has a NOP in its AF cell.  Leave out the
    blank lead rows at the top of the box.  Keep them if the row above the box
    has a blank AF cell, because the read would take that row as a lead row.
    """
    name = af.to_csv().split("(", 1)[0]
    height = af.pin_rows[-1] + 1
    lead = af.lead_rows
    needed = start + height
    if len(condition_rows) < needed or len(af_tokens) < needed:
        raise CsvWriteError(
            f"{name} on row {start + 1} is {height} rows tall, but the rung has only "
            f"{len(condition_rows)} rows"
        )
    for offset in range(1, height):
        if offset == lead:
            if af_tokens[start + offset] != "NOP":
                raise CsvWriteError(
                    f"{name}: row {start + offset + 1} is the box's main input. Its instruction "
                    f"must be 'NOP', not {af_tokens[start + offset]!r}"
                )
            continue
        _require_blank_af(af_tokens[start + offset], message=f"{name} pin rows must be blank AF")

    main = af.pin_rows[lead - 1] if lead else 0
    if main != lead:
        raise CsvWriteError(
            f"{name}: the main input must be on row {lead + 1} of the box, not row {main + 1}."
        )
    first_lead = next(
        (i for i in range(lead) if not _is_blank_row(condition_rows[start + i])), lead
    )
    if start > 0 and af_tokens[start - 1] == "":
        first_lead = 0
    for offset in range(first_lead, lead):
        data_row_count = _append_data_row(rows, data_row_count, condition_rows[start + offset], "")
    data_row_count = _append_data_row(rows, data_row_count, condition_rows[start + main], af)
    prev, unused = main, 0
    for pin_row, label in zip(af.pin_rows[lead:], af.pin_labels(), strict=True):
        if label is None:
            unused += 1
            continue
        gap = condition_rows[start + prev + 1 : start + pin_row]
        data_row_count = _emit_pin_gap(rows, data_row_count, gap, unused)
        data_row_count = _append_data_row(
            rows, data_row_count, condition_rows[start + pin_row], label
        )
        prev, unused = pin_row, 0
    tail = condition_rows[start + prev + 1 : needed]
    keep = _followed_by_floating_row(af_tokens, needed)
    data_row_count = _emit_box_tail(rows, data_row_count, tail, keep)
    return data_row_count, height


def _emit_generic_tall_block(
    rows: list[list[str]],
    data_row_count: int,
    condition_rows: Sequence[Sequence[object]],
    af_tokens: Sequence[object],
    start: int,
    af: Instruction,
) -> tuple[int, int]:
    """Append the rows of a tall AF instruction that is not pinned.

    Return ``(new_count, consumed_rows)``.  Leave out only the padding rows at
    the end of its span.  Keep a padding row that has a non-padding row below
    it in the span, so that the lower row keeps its place on read.  A raw Drum
    has such a row when an unused pin row sits above a used one.
    """
    visual_rows = int(af.cell_params().get("visual_rows", 1))
    needed = start + visual_rows
    if len(condition_rows) < needed or len(af_tokens) < needed:
        raise CsvWriteError(
            f"{type(af).__name__} on row {start + 1} is {visual_rows} rows tall, but the rung has "
            f"only {len(condition_rows)} rows"
        )

    keep = _followed_by_floating_row(af_tokens, needed)
    last_content = max(
        (
            offset
            for offset in range(1, visual_rows)
            if not _is_padding_row(condition_rows[start + offset])
        ),
        default=0,
    )
    data_row_count = _append_data_row(rows, data_row_count, condition_rows[start], af)
    for offset in range(1, visual_rows):
        _require_blank_af(
            af_tokens[start + offset],
            message=f"{type(af).__name__} continuation row must be blank AF",
        )
        data_row_count = _emit_blank_continuation(
            rows, data_row_count, condition_rows[start + offset], keep or offset < last_content
        )
    return data_row_count, visual_rows


def _display_token(token: object) -> str:
    """Return a compact user-facing representation for mismatch errors."""
    try:
        return repr(_token_to_csv(token))
    except CsvWriteError:
        return repr(token)


def _af_tokens_match(expected: object, actual: object) -> bool:
    """Return True if two AF tokens are equal, or if either is a ``RawInstruction``
    and both build the same blob and cell parameters."""
    if expected == actual:
        return True

    if not isinstance(expected, Instruction) or not isinstance(actual, Instruction):
        return False

    if not isinstance(expected, RawInstruction) and not isinstance(actual, RawInstruction):
        return False

    return (
        expected.build_blob() == actual.build_blob()
        and expected.cell_params() == actual.cell_params()
    )


def _same_refusals(expected: object, actual: object) -> bool:
    """Return True if the token read back holds refusals of the same fields as the one written."""
    return [e.field for e in refusals(expected)] == [e.field for e in refusals(actual)]


def _same_token(expected: object, actual: object) -> bool:
    """Return True if *actual* is of the same type as *expected*, equals it and holds
    refusals of the same fields."""
    if expected is actual:
        return True
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, str):
        return expected == actual
    return expected == actual and _same_refusals(expected, actual)


def _same_grid(expected: Rung, actual: Rung) -> bool:
    """Return True if *actual* has the comment and rows of *expected*, and each of its cells
    holds the same token as the cell of *expected* (``_same_token``)."""
    return (
        expected.comment == actual.comment
        and len(expected.conditions) == len(actual.conditions)
        and len(expected.instructions) == len(actual.instructions)
        and all(
            _same_token(e, a)
            for expected_row, actual_row in zip(expected.conditions, actual.conditions, strict=True)
            for e, a in zip(expected_row, actual_row, strict=True)
        )
        and all(
            _same_token(e, a)
            for e, a in zip(expected.instructions, actual.instructions, strict=True)
        )
    )


def _rebuild_rung_from_rows(rows: Sequence[Sequence[str]], *, held: bool = False) -> Rung:
    """Read the CSV rows written for one rung back into a ``Rung``, as ``read_csv`` reads them.

    Pass *held* when the rung holds a refusal.  The rows are then read as
    ``read_csv(..., unchecked=True)`` reads them, so that an instruction that holds
    refusals reads back to one that holds the same refusals.
    """
    rebuilt, _ = _read_back(rows, held=held)
    return rebuilt


def _read_back(
    rows: Sequence[Sequence[str]], *, held: bool, like: Rung | None = None
) -> tuple[Rung, bool]:
    """Return the rung that ``_rebuild_rung_from_rows`` reads from *rows*, and whether it
    has the same cells as *like* (``_same_grid``).

    When the rows as written have the same cells as *like*, return them without laying
    them out.  Otherwise lay them out as ``read_csv`` does.
    """
    try:
        with unchecked() if held else nullcontext():
            literal, rung_line = _literal_of(_parse_single_rung_rows(rows))
            if like is not None and _same_grid(like, literal):
                return literal, True
            rebuilt = _lay_out_literal(literal, rung_line)
    except (TypeError, ValueError) as exc:
        raise CsvWriteError(
            f"CSV round-trip validation failed: emitted rows do not reparse: {exc}"
        ) from exc
    if len(rebuilt) != 1:
        raise CsvWriteError(
            f"CSV round-trip validation failed: the rows read back as {len(rebuilt)} rungs"
        )
    return rebuilt[0], False


def _holds_refusal(rung: Rung) -> bool:
    """Return True if a token of *rung* holds a refusal."""
    tokens = [*(t for row in rung.conditions for t in row), *rung.instructions]
    return any(refusals(t) for t in tokens if not isinstance(t, str))


#: The text cells that ``read_csv`` reads back as the same text: wires and blanks in the
#: condition columns, and a blank or ``NOP`` in column AF.
_PLAIN_CONDITIONS = frozenset({"", "-", "|", "T"})
_PLAIN_AF = frozenset({"", "NOP"})


def _passed_checks(token: object) -> bool:
    """Return True if *token* is a laddercodec contact or instruction that its class's checks
    built, and that keeps no stored blob.

    Return False for each of these:

    - a ``RawInstruction`` or an undecoded marker.  No checks built their fields.
    - a token that holds a refusal.  ``unchecked=True``, ``allow=`` and the decoders build
      these.
    - a decoded token that keeps the blob it was read from, or that the decoder marked to
      keep it.  Its fields do not hold all of what CLICK saved.
    - an object of a class that laddercodec does not define, such as a caller's own
      subclass of ``Contact``.  Its ``to_csv()`` is not laddercodec's code.
    - any object that is not a contact or an instruction, such as an unknown condition.
    """
    if isinstance(token, Tee):
        token = token.contact
    if not isinstance(token, (Condition, Instruction)):
        return False
    if isinstance(token, (RawInstruction, Undecoded)):
        return False
    if not type(token).__module__.startswith("laddercodec."):
        return False
    return not needs_stored_blob(token) and stored_blob(token) is None


def _reads_back_alone(token: object, *, af: bool) -> bool:
    """Return True if ``read_csv`` reads the CSV text of *token* alone as a token that
    matches *token* and holds no refusal.

    Pass *af* for a token in column AF.  The text is read with every check, as the
    read-back reads the rows of a rung that holds no refusal.  The pins of a box are read
    from the text of its pin rows.  An AF token passes if it equals *token*, or if it builds
    the same blob as *token* and one of the two is a ``RawInstruction``
    (``_af_tokens_match``).  Return False if writing or reading the text fails.
    """
    try:
        if af:
            again = af_node_to_token(parse_af_token(_token_to_csv(token)))
            if isinstance(token, PinnedInstruction) and isinstance(again, PinnedInstruction):
                calls = [
                    cast(AfCall, parse_af_token(label))
                    for label in token.pin_labels()
                    if label is not None
                ]
                again = again.with_pins({call.name: call.args for call in calls}, token.pin_rows)
            same = _af_tokens_match(token, again)
        else:
            again = condition_node_to_token(parse_condition_token(_token_to_csv(token)))
            same = type(again) is type(token) and again == token
    except Exception:  # noqa: BLE001 - the full read-back of the rows reports the failure
        return False
    return same and not refusals(again)


def _cells_read_back(rung: Rung) -> bool:
    """Return True if each cell of *rung* reads back on its own as the same cell.

    A text cell passes if it is in ``_PLAIN_CONDITIONS`` or, in column AF, in
    ``_PLAIN_AF``.  Any other cell must hold a token that its class's checks built
    (``_passed_checks``) and whose CSV text reads back to it (``_reads_back_alone``).

    For a rung in CLICK's layout, the writer reads the rows back only if this returns
    False.  The layout drew the rows of such a rung, so whether they read back depends
    only on laddercodec's code.  ``tests/csv/test_trusted_read_back.py`` checks that on the
    fixtures and on random circuits.  Each token is still read back on its own, because some checked constructors
    accept a value that the CSV text can't hold.  ``Send(..., error=None)`` is an example.
    Its text reads back with ``error=""``, and the read-back of the rows raises
    ``CsvWriteError``.
    """
    for row in rung.conditions:
        for cell in row:
            if type(cell) is str:
                if cell not in _PLAIN_CONDITIONS:
                    return False
            elif not (_passed_checks(cell) and _reads_back_alone(cell, af=False)):
                return False
    for cell in rung.instructions:
        if type(cell) is str:
            if cell not in _PLAIN_AF:
                return False
        elif not (_passed_checks(cell) and _reads_back_alone(cell, af=True)):
            return False
    return True


def _validate_roundtrip(
    rung: Rung, rows: Sequence[Sequence[str]], *, exact: bool = False, settled: bool = False
) -> None:
    """Raise ``CsvWriteError`` if the CSV rows written for *rung* lose any of it on read.

    Pass ``exact`` for a rung in CLICK's layout.  Its rows must then read back to the rung
    itself.  Without ``exact``, if the read drops blank rows at the end of the rung, this
    only warns.

    Pass ``settled`` only when the layout returns *rung* unchanged.  If the rows read back
    to the same cells as *rung* (``_same_grid``), they pass, and the read does not lay them
    out again.  The layout and ``check()`` read the type and value of each token.  The only
    other value that they read is the row span stored with a decoded instruction, and only
    to test the 32-row limit.  The rows read back hold no stored row span, and they need no
    more rows than *rung*.  The layout copies a token only with ``with_pin_rows``, and the
    copy keeps the token's refusals.  So the layout would return the rows read back
    unchanged as well.
    """
    rebuilt, same = _read_back(rows, held=_holds_refusal(rung), like=rung if settled else None)
    if same:
        return

    if rebuilt.logical_rows != rung.logical_rows:
        # Blank rows at the end of the rung, with no conditions and no AF, can be
        # lost on read.  A tall instruction whose padding rows were left out takes
        # them as its own rows.  The loss is cosmetic, so warn instead of failing.
        extra = rung.logical_rows - rebuilt.logical_rows
        if (
            not exact
            and extra > 0
            and all(
                _is_padding_row(rung.conditions[r]) and rung.instructions[r] == ""
                for r in range(rebuilt.logical_rows, rung.logical_rows)
            )
        ):
            import warnings

            warnings.warn(
                f"CSV round-trip lost {extra} trailing blank row(s) "
                f"(logical_rows {rung.logical_rows} → {rebuilt.logical_rows})",
                stacklevel=2,
            )
        else:
            raise CsvWriteError(
                "CSV round-trip validation failed: "
                f"logical row count mismatch: expected {rung.logical_rows}, got {rebuilt.logical_rows}"
            )

    if rebuilt.comment != rung.comment:
        raise CsvWriteError(
            "CSV round-trip validation failed: "
            f"comment mismatch: expected {rung.comment!r}, got {rebuilt.comment!r}"
        )

    for row_idx, (expected_row, actual_row) in enumerate(
        zip(rung.conditions[: rebuilt.logical_rows], rebuilt.conditions, strict=True),
        start=1,
    ):
        for col_idx, (expected, actual) in enumerate(zip(expected_row, actual_row, strict=True)):
            if expected != actual or not _same_refusals(expected, actual):
                raise CsvWriteError(
                    "CSV round-trip validation failed: "
                    f"condition mismatch at row {row_idx} col {CONDITION_COLUMNS[col_idx]}: "
                    f"expected {_display_token(expected)}, got {_display_token(actual)}"
                )

    for row_idx, (expected, actual) in enumerate(
        zip(rung.instructions[: rebuilt.logical_rows], rebuilt.instructions, strict=True),
        start=1,
    ):
        if not _af_tokens_match(expected, actual) or not _same_refusals(expected, actual):
            if (
                isinstance(expected, PinnedInstruction)
                and isinstance(actual, PinnedInstruction)
                and expected.pin_rows != actual.pin_rows
            ):
                raise CsvWriteError(
                    "CSV round-trip validation failed: "
                    f"{_display_token(expected)} at row {row_idx} has its pins on rows "
                    f"{expected.pin_rows}, which read back as {actual.pin_rows}"
                )
            raise CsvWriteError(
                "CSV round-trip validation failed: "
                f"AF mismatch at row {row_idx}: "
                f"expected {_display_token(expected)}, got {_display_token(actual)}"
            )


def decoded_rung_to_rows(rung: Rung, subject: str = "The rung") -> list[list[str]]:
    """Convert a ``Rung`` to a list of CSV row lists.

    Each data row is a list of 33 strings: [marker, A..AE, AF].  The first
    data row of a rung has the marker ``"R"``, and the rest have ``""``.  A
    comment row is ``["#", text]``, with the text in column A.

    When laddercodec can lay out the rung, it is written as CLICK's syntax
    check draws it.  If CLICK would split the rung, the rows hold one rung per
    part, each starting with an ``R`` row, and the comment goes on the first.
    A rung that has no layout keeps its cells where they are.  That happens
    when it holds only wires and unwired NOPs, when the layout cannot draw it,
    or when ``laddercodec.check()`` reports a finding other than an unwired
    box input or a contact that feeds only a NOP.

    The writer writes a pin row for each pin of a box that is in use, such as
    a retained timer's ``.reset()``.  The pin row goes on the row that the box's
    ``pin_rows`` gives for that pin, counted from the box's top row.  With the
    default ``pin_rows=(1,)``, a retained timer's ``.reset()`` row is the row
    below the timer.  A rung can hold several tall or pinned instructions, and
    each one reads back with all of its rows.

    Raise ``CsvWriteError`` with the code ``layout-too-tall`` if a rung to write needs more
    than 32 rows.  Its message starts with *subject*, and its ``__cause__`` is a
    ``LayoutError`` with the same code.
    """
    rows: list[list[str]] = []
    for part, exact, settled in _drawn(rung, subject):
        part_rows = _rung_rows(part)
        # A rung that has no layout keeps the caller's cells, so its rows are always read back.
        if not exact or not _cells_read_back(part):
            _validate_roundtrip(part, part_rows, exact=exact, settled=settled)
        rows.extend(part_rows)
    return rows


def _laid_out_rows(rung: Rung, subject: str) -> list[list[str]]:
    """Return the rows that :func:`decoded_rung_to_rows` returns for *rung*, a rung that
    ``lay_out()`` returned, without laying *rung* out again.

    This function assumes that the layout returns each rung of ``lay_out()`` unchanged, or
    finds no layout for it.  ``tests/csv/test_csv_rows_circuit.py`` checks that assumption
    on the circuits of the fixtures, and ``tests/test_circuit.py`` checks it on random
    circuits.  In both cases ``decoded_rung_to_rows`` writes the
    rung's own cells, and passes them if they read back to the same cells.  This function
    writes those cells and reads them back in the same way.  If the rung needs more than 32
    rows, or if its rows read back to other cells, it calls ``decoded_rung_to_rows``.  That
    call returns the same rows, raises the same error or issues the same warning as it does
    for the rung.

    If each cell of the rung reads back on its own (``_cells_read_back``), the function
    does not read the rows back.  ``lay_out()`` drew them.
    ``tests/csv/test_csv_rows_circuit.py`` checks that they read back to the same cells, on
    the circuits of the fixtures.  ``tests/csv/test_trusted_read_back.py`` checks that the
    skip changes no outcome, on random circuits with pinned and tall boxes.
    """
    if rows_needed(rung) > MAX_ROWS:
        return decoded_rung_to_rows(rung, subject)
    rows = _rung_rows(rung)
    if _cells_read_back(rung):
        return rows
    _, same = _read_back(rows, held=_holds_refusal(rung), like=rung)
    return rows if same else decoded_rung_to_rows(rung, subject)


def _drawn(rung: Rung, subject: str) -> list[tuple[Rung, bool, bool]]:
    """Return the rungs to write for *rung*, each with whether it is in CLICK's layout and
    whether the layout returns it unchanged.

    A rung counts as unchanged when it has no layout, or when the layout returns one rung
    with the same cells (``_same_grid``).
    """
    try:
        parts, exact = drawn(rung, subject)
    except LayoutError as exc:
        raise CsvWriteError(str(exc), code=exc.code) from exc
    if not exact:
        return [(rung, False, True)]
    if len(parts) == 1 and _same_grid(rung, parts[0]):
        return [(parts[0], True, True)]
    if parts != [rung]:
        try:
            same = circuit(parts) == circuit([rung])
        except LayoutError as exc:
            raise CsvWriteError(f"CSV layout changed the rung's circuit: {exc}") from exc
        if not same:
            raise CsvWriteError("CSV layout changed the rung's circuit")
    return [(part, True, False) for part in parts]


def _rung_rows(rung: Rung) -> list[list[str]]:
    """Return the CSV rows for *rung*, its comment rows first."""
    rows: list[list[str]] = []

    # --- Comment rows ---
    if rung.comment is not None:
        for line in rung.comment.split("\n"):
            rows.append(["#", line])

    condition_rows = list(rung.conditions)
    af_tokens = list(rung.instructions)
    data_row_count = 0
    row_idx = 0

    while row_idx < len(condition_rows):
        af = af_tokens[row_idx]
        consumed = 1

        if isinstance(af, Instruction):
            if isinstance(af, PinnedInstruction):
                data_row_count, consumed = _emit_pinned_block(
                    rows, data_row_count, condition_rows, af_tokens, row_idx, af
                )
                row_idx += consumed
                continue

            visual_rows = int(af.cell_params().get("visual_rows", 1))
            if visual_rows > 1:
                data_row_count, consumed = _emit_generic_tall_block(
                    rows, data_row_count, condition_rows, af_tokens, row_idx, af
                )
                row_idx += consumed
                continue

        data_row_count = _append_data_row(rows, data_row_count, condition_rows[row_idx], af)
        row_idx += consumed

    return rows


# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------


def csv_rows(
    rungs: Iterable[Rung | Circuit],
    *,
    index: bool = False,
    stop: UndecodedStop = "end",
) -> list[list[str]]:
    """Return the CSV rows that ``write_csv`` writes for *rungs*, without the header.

    The file that ``write_csv(path, rungs)`` writes has the rows
    ``[list(CSV_HEADER), *csv_rows(rungs)]``.  A data row is a list of 33 strings: the
    marker, the cells of columns A to AE, and the AF cell.  A comment row is
    ``["#", text]``, with one line of the rung's comment in column A.

    When laddercodec can lay out a rung, its rows are the rung as CLICK's syntax
    check draws it.  If CLICK would split a rung, the rows hold each rung that it
    splits into, each with its own ``R`` row.  A rung that has no layout keeps its
    cells where they are (see :func:`decoded_rung_to_rows`).

    For a :class:`~laddercodec.Circuit`, ``csv_rows`` returns the rows that it returns
    for the rungs of ``lay_out(circuit)``, and it raises and warns as it does for them.
    It writes the cells of those rungs without laying them out again, so you need not
    call ``lay_out()`` first.

    No CSV token can hold the bytes of an unknown condition or instruction.  A
    rung that holds one becomes an undecoded marker rung, with an
    ``UndecodedRungWarning``.

    Parameters
    ----------
    rungs:
        Any iterable of rungs and circuits, such as the list ``decode()`` returns.
        The rung numbers in error messages and in ``index=True`` count each rung
        that ``lay_out()`` returns for a circuit.
    index:
        When ``True``, each rung's ``R`` marker gets the rung's number, counted
        from 1 across the whole call: ``R1``, ``R2``, ``R3`` and so on.  A rung
        that CLICK would split gets one number for each rung it splits into.  Each
        call starts again at ``R1``.  To number the rungs of each program from
        ``R1``, call ``csv_rows`` once for the main program and once for each
        subroutine.  With
        the default, ``False``, each marker is a plain ``R``.  ``read_csv()``
        ignores the digits, so an indexed file reads back the same.
    stop:
        Whether the marker that stands in for a rung with an unknown token acts as
        ``end()`` or as ``return()``.  Pass ``"end"`` in the main program and
        ``"return"`` in a subroutine.

    Raises
    ------
    CsvWriteError
        If *stop* is neither ``"end"`` nor ``"return"``, or if a rung can't be
        written, such as one whose shape the CSV can't hold.  It is also raised
        for a rung that needs more than the 32 rows of a CLICK rung.  The message
        then starts with the rung, counted from 1, such as ``Rung 4``.  The
        error's ``code`` is ``layout-too-tall``, and its ``__cause__`` is a
        ``LayoutError`` with the same code.

        It is also raised for a circuit that ``lay_out()`` refuses.  The message is
        that of the ``LayoutError`` after the number of the rung that the circuit
        would start, such as ``Rung 4: ``.  The error has the ``code`` and
        ``click_id`` of the ``LayoutError``, and its ``__cause__`` is the
        ``LayoutError``.
    """
    return _csv_rows(rungs, index=index, stop=stop, caller="csv_rows")


def _csv_rows(
    rungs: Iterable[Rung | Circuit], *, index: bool, stop: UndecodedStop, caller: str
) -> list[list[str]]:
    """Return the rows of :func:`csv_rows`, with *caller* named in a bad-``stop`` error.

    Only ``csv_rows``, ``write_csv`` and ``write_bundle`` call this.  The
    ``UndecodedRungWarning`` points two frames up, at the line that called one of them.
    Each rung that ``lay_out()`` returns for a circuit counts as one rung of *rungs*.
    """
    if stop not in get_args(UndecodedStop):
        raise CsvWriteError(f"{caller}: stop={stop!r} must be 'end' or 'return'")
    out: list[list[str]] = []
    rung_number = 0  # Counts the rungs written. A rung CLICK would split counts as several.
    rung_index = 0  # Counts the rungs given, with each rung of a circuit's lay_out().
    for item in rungs:
        if isinstance(item, Circuit):
            try:
                parts = [(part, True) for part in lay_out(item)]
            except LayoutError as exc:
                raise CsvWriteError(
                    f"Rung {rung_index + 1}: {exc}", code=exc.code, click_id=exc.click_id
                ) from exc
        else:
            parts = [(item, False)]
        for rung, laid_out in parts:
            label = f"Rung {rung_index + 1}"
            _check_shape(rung.conditions, rung.instructions, label, CsvWriteError)
            unknown = _unknown_cell(rung)
            if unknown is None:
                rows = (
                    _laid_out_rows(rung, label) if laid_out else decoded_rung_to_rows(rung, label)
                )
            else:
                row, column, error = unknown
                marker = Undecoded(error, rung_index, row, column, stop)
                warnings.warn(UndecodedRungWarning(marker), stacklevel=3)
                rows = decoded_rung_to_rows(marker_rung(marker, rung.comment))
            for row in rows:
                if row and row[0] == "R":
                    rung_number += 1
                    if index:
                        row = [f"R{rung_number}", *row[1:]]
                out.append(row)
            rung_index += 1
    return out


def write_csv(
    path: Path | str,
    rungs: Iterable[Rung | Circuit],
    *,
    index: bool = False,
    stop: UndecodedStop = "end",
) -> None:
    """Write decoded rungs to a canonical CSV file.

    The file holds ``CSV_HEADER`` and then the rows that :func:`csv_rows` returns
    for the same arguments.  When laddercodec can lay out a rung, it is written as
    CLICK's syntax check draws it.  If CLICK would split a rung, the file holds the
    rungs it splits into, so the file can hold more rungs than *rungs*.  A rung
    that has no layout is written with its cells where they are (see
    :func:`decoded_rung_to_rows`).  A :class:`~laddercodec.Circuit` is written as
    the rungs of ``lay_out(circuit)``, as :func:`csv_rows` writes it.

    No CSV token can hold the bytes of an unknown condition or instruction.
    A rung that holds one is written as an undecoded marker rung, with an
    ``UndecodedRungWarning``.  So is a rung that holds a compare whose cell
    does not read back as that compare, such as ``"A"=="B"`` compared with
    ``"C"``.

    Parameters
    ----------
    path:
        Output file path.
    rungs:
        Any iterable of rungs and circuits, such as the list ``decode()`` returns.
    index:
        When ``True``, each rung's ``R`` marker gets the rung's number, counted
        from 1 across the whole file: ``R1``, ``R2``, ``R3`` and so on.  The
        default, ``False``, writes a plain ``R``.  ``read_csv()`` ignores the
        digits, so an indexed file reads back the same.
    stop:
        Whether the marker that stands in for a rung with an unknown token acts as
        ``end()`` or as ``return()``.  Pass ``"end"`` in the main program and
        ``"return"`` in a subroutine.

    Raises
    ------
    CsvWriteError
        If *stop* is neither ``"end"`` nor ``"return"``, or if a rung can't be
        written, such as one whose shape the CSV can't hold.  It is also raised
        for a rung that needs more than the 32 rows of a CLICK rung, and for a
        circuit that ``lay_out()`` refuses, as :func:`csv_rows` raises it.
        ``write_csv`` builds every row before it opens
        *path*.  If it raises ``CsvWriteError``, it has not created or changed the file.
    """
    write_rows(Path(path), _csv_rows(rungs, index=index, stop=stop, caller="write_csv"))


def write_rows(path: Path, rows: Iterable[Sequence[str]]) -> None:
    """Write ``CSV_HEADER`` and then *rows* to the file at *path*, replacing the file."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv_mod.writer(f)
        writer.writerow(CSV_HEADER)
        writer.writerows(rows)


def _unknown_cell(rung: Rung) -> tuple[int, int, str] | None:
    """Return ``(row, column, error)`` for the first cell of *rung* that no CSV token holds.

    That is an unknown condition or instruction, or a compare whose cell does not read back
    as it.  ``row`` and ``column`` count from 0.  Return None if *rung* holds no such cell.
    """
    for row, (conditions, af) in enumerate(zip(rung.conditions, rung.instructions, strict=False)):
        cells = [*enumerate(conditions), (len(CONDITION_COLUMNS), af)]
        for column, cell in cells:
            token = cell.contact if isinstance(cell, Tee) else cell
            if isinstance(token, (UnknownCondition, UnknownInstruction)):
                kind = "condition" if isinstance(token, UnknownCondition) else "instruction"
                return (
                    row,
                    column,
                    f"no CSV token holds this unknown {kind} ({len(token.raw)} bytes)",
                )
            # Only a compare of two texts can fail to read back, such as "A"=="B" with "C".
            if isinstance(token, CompareContact) and not reads_back(token):
                return row, column, "no CSV cell reads back as this compare"
    return None
