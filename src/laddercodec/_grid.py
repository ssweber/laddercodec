"""Functions that check a rung and build its cell grid, for both encoders.

``encode.py`` encodes one rung and ``encode_multi.py`` encodes several.  Each one writes
its own headers, comments and page padding, and calls these functions for the grid.
"""

from __future__ import annotations

import copy
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import cast

from .cell import ClickCell, build_row
from .csv.contract import CONDITION_COLUMNS as _COLUMN_NAMES
from .encode import (
    _TOKEN_FLAGS,
    MAX_ROWS,
    MIN_ROWS,
    SUPPORTED_CONDITION_TOKENS,
    _af_segment,
    _compute_seg_boundaries,
    _normalize_af,
)
from .errors import EncodeError, LaddercodecError
from .instructions import (
    Condition,
    ConditionToken,
    Instruction,
    InstructionToken,
    Tee,
    Undecoded,
    UnknownCondition,
    UnknownInstruction,
)
from .operands.unchecked import allowed, refusals, stored_blob, stored_cell_rows
from .topology import COLS_PER_ROW, CONDITION_COLUMNS

# ---------------------------------------------------------------------------
# 5a: Shared validation
# ---------------------------------------------------------------------------


def _in_rung(error: LaddercodecError, rung: int) -> LaddercodecError:
    """Return a copy of *error* whose message ends with `` (rung N)``, for rung *rung*.

    *rung* counts from 1.  The copy keeps the class, ``code``, ``click_id`` and fields of
    *error*.  Each refusal in its ``errors`` is a copy with the same ending.  *error* itself
    is not changed, because it can be a refusal that an instruction holds.
    """
    suffix = f" (rung {rung})"
    family: tuple[LaddercodecError, ...] = (error, *getattr(error, "errors", ()))
    twins = {id(each): copy.copy(each) for each in family}
    for each in family:
        twin = twins[id(each)]
        held = vars(each).get("errors")
        if held is not None:
            twin_errors = tuple(twins.get(id(other), other) for other in held)
            # Only some subclasses of LaddercodecError declare errors, so ty refuses
            # twin.errors here.
            setattr(twin, "errors", twin_errors)  # noqa: B010
        # Leave an error whose message is built from several arguments as it is.
        if len(each.args) == 1 and isinstance(each.args[0], str):
            twin.args = (each.args[0] + suffix,)
            # message() renders the text from its parts and then adds this ending.
            twin._suffix = each._suffix + suffix
    return twins[id(error)]


@contextmanager
def _naming_rung(rung: int | None) -> Generator[None]:
    """Raise each :class:`LaddercodecError` from the block as a copy that names rung *rung*.

    *rung* counts from 1.  With *rung* None, every error passes unchanged.  An exception
    that is not a ``LaddercodecError`` always passes unchanged.
    """
    if rung is None:
        yield
        return
    try:
        yield
    except LaddercodecError as error:
        raise _in_rung(error, rung).with_traceback(error.__traceback__) from error.__cause__


def _check_instruction(token: Condition | Instruction) -> None:
    """Refuse a value in *token* that CLICK's dialog refuses.

    A decoded instruction that holds the blob it was read from is not checked.
    ``encode()`` writes those bytes, as it does for a ``RawInstruction``.

    An instruction whose refusals ``read_csv(..., allow=...)`` allowed by their codes is
    not checked either.  ``encode()`` writes the blob of its fields.

    Any other instruction is checked.  An instruction built from stored data can hold the
    refusals that its construction would raise (see ``laddercodec.operands.unchecked``).
    The function raises the first of them.  This way ``encode()`` writes only values that
    construction accepts, or that the caller allowed.
    """
    if stored_blob(token) is not None:
        return
    found = refusals(token)
    if found and not allowed(token):
        raise found[0].with_traceback(None)


def _cell_contact(token: ConditionToken) -> str | Condition:
    """Return the contact inside a ``Tee``, or *token* itself if it is not a ``Tee``.

    ``_validate_rung`` refuses an ``UnknownCondition``, inside a ``Tee`` or not, before
    the grid is built.
    """
    if not isinstance(token, Tee):
        return cast("str | Condition", token)
    return cast("Condition", token.contact)


def _check_tee(tee: Tee, row_idx: int, col_idx: int, logical_rows: int, prefix: str) -> None:
    """Raise :class:`EncodeError` if *tee* is in column A or on the rung's last row.

    A ``Tee`` has a wire down, so the same rules hold for it as for ``"T"`` and ``"|"``.
    """
    contact = tee.contact
    text = tee.to_csv() if isinstance(contact, Condition) else f"Tee({type(contact).__name__})"
    where = f"{prefix}Row {row_idx + 1}, column {_COLUMN_NAMES[col_idx]}: {text} has a wire down"
    if col_idx == 0:
        raise EncodeError(
            f"{where}, and column A can't hold one. Put the contact in column A without a Tee."
        )
    if row_idx == logical_rows - 1:
        raise EncodeError(
            f"{where} on the rung's last row, where the wire has no row to reach. Write the "
            "contact without a Tee, or add a row below it."
        )


def _row_count_message(rows: int) -> str:
    """Return the refusal of a rung with *rows* rows, which is outside 1 to 32."""
    fix = (
        "Split it into rungs of 32 rows or fewer."
        if rows > MAX_ROWS
        else "Pass conditions as one list of 31 tokens per row, such as [['-'] * 31]."
    )
    return f"A rung has {MIN_ROWS} to {MAX_ROWS} rows. This one has {rows}. {fix}"


def _check_shape(
    condition_rows: Sequence[Sequence[object]],
    af_tokens: Sequence[object],
    label: str = "",
    error: type[LaddercodecError] = EncodeError,
) -> None:
    """Raise *error* if *condition_rows* has no rows, if *af_tokens* does not have one token
    for each row, or if a row does not have 31 cells.

    A rung of more than 32 rows passes.  ``check()`` reports it as ``layout-too-tall``.

    ``encode()`` and ``check()`` raise ``EncodeError``, and the CSV writers raise
    ``CsvWriteError``.  If *label* is not empty, each message starts with it and ``": "``,
    such as ``"Rung 1: "``.
    """
    prefix = f"{label}: " if label else ""
    if not condition_rows:
        raise error(prefix + _row_count_message(0))
    if len(af_tokens) != len(condition_rows):
        rows = f"{len(condition_rows)} row{'' if len(condition_rows) == 1 else 's'}"
        tokens = f"{len(af_tokens)} token{'' if len(af_tokens) == 1 else 's'}"
        raise error(
            f"{prefix}The rung has {rows}, and instructions has {tokens}. Pass one AF "
            "token per row, with '' for a row that has no instruction."
        )
    for row_idx, row in enumerate(condition_rows):
        if len(row) != CONDITION_COLUMNS:
            raise error(
                f"{prefix}Row {row_idx + 1}: expected {CONDITION_COLUMNS} columns, got {len(row)}. "
                "Pass one token for each column from A to AE."
            )


def _validate_rung(
    logical_rows: int,
    condition_rows: Sequence[Sequence[ConditionToken]],
    af_tokens: Sequence[InstructionToken],
    rung: int | None = None,
) -> None:
    """Validate rung dimensions, tokens, and NOP count.

    Parameters
    ----------
    rung:
        The rung's number, counted from 1, or None to name no rung.  An ``EncodeError``
        that this function raises then starts with ``"Rung 1: "``.  A refusal that an
        instruction holds is raised as a copy whose message ends with ``" (rung 1)"``.
    """
    label = "" if rung is None else f"Rung {rung}"
    prefix = f"{label}: " if label else ""

    if not (MIN_ROWS <= logical_rows <= MAX_ROWS):
        raise EncodeError(prefix + _row_count_message(logical_rows))
    rows = f"{logical_rows} row{'' if logical_rows == 1 else 's'}"
    if len(condition_rows) != logical_rows:
        raise EncodeError(
            f"{prefix}The rung has {rows}, and conditions has {len(condition_rows)}. "
            "Pass one list of 31 tokens per row."
        )

    _check_shape(condition_rows, af_tokens, label)
    for row_idx, row in enumerate(condition_rows):
        for col_idx, token in enumerate(row):
            # Messages count rows from 1 and name the column by its letters.
            cell = f"row {row_idx + 1}, column {_COLUMN_NAMES[col_idx]}"
            if isinstance(token, Tee):
                _check_tee(token, row_idx, col_idx, logical_rows, prefix)
                token = token.contact
            if isinstance(token, UnknownCondition):
                raise EncodeError(
                    f"{prefix}Unknown condition at {cell}: "
                    "laddercodec can't write an instruction it couldn't read. Replace the "
                    "cell, or remove it."
                )
            if isinstance(token, Condition):
                with _naming_rung(rung):
                    _check_instruction(token)
                continue
            if token not in SUPPORTED_CONDITION_TOKENS:
                raise EncodeError(
                    f"{prefix}Unsupported token {token!r} at {cell}. "
                    "Use a contact, or one of '', '-', '|' or 'T'."
                )
            if col_idx == 0 and token in ("|", "T"):
                raise EncodeError(
                    f"{prefix}Vertical-down tokens are not allowed in column A "
                    f"(row {row_idx + 1}, token {token!r})"
                )
            if row_idx == logical_rows - 1 and token in ("|", "T"):
                raise EncodeError(
                    f"{prefix}Vertical-down tokens are not allowed on the last row "
                    f"({cell}, token {token!r})"
                )

    for row_idx, af in enumerate(af_tokens):
        if isinstance(af, UnknownInstruction):
            raise EncodeError(
                f"{prefix}Unknown instruction at row {row_idx + 1}, AF: "
                "laddercodec can't write an instruction it couldn't read. Replace the "
                "instruction, or remove it."
            )
        if isinstance(af, Undecoded):
            raise EncodeError(f"{prefix}Row {row_idx + 1}, AF: {af.refusal()}")
        if isinstance(af, Instruction):
            with _naming_rung(rung):
                _check_instruction(af)
        else:
            try:
                _normalize_af(af)
            except EncodeError as error:
                raise EncodeError(f"{prefix}{error}") from None

    nop_count = sum(1 for af in af_tokens if _normalize_af(af) == "NOP")
    if nop_count > 1:
        raise EncodeError(f"{prefix}Only one NOP per rung is allowed (got {nop_count})")


# ---------------------------------------------------------------------------
# 5b: Shared metadata computation
# ---------------------------------------------------------------------------


@dataclass
class RungMetadata:
    """Facts about one rung that are computed once, before its cell grid is built."""

    rung_has_instructions: bool
    total_instr_count: int
    cond_instr_indices: dict[tuple[int, int], int]
    af_instr_indices: dict[int, int]
    seg_boundaries: list[int] | None


def _compute_rung_metadata(
    logical_rows: int,
    condition_rows: Sequence[Sequence[ConditionToken]],
    af_tokens: Sequence[InstructionToken],
) -> RungMetadata:
    """Compute instruction indices and segment boundaries."""
    rung_has_instructions = any(
        isinstance(_cell_contact(t), Condition) for row in condition_rows for t in row
    ) or any(isinstance(af, Instruction) for af in af_tokens)

    total_instr_count = sum(
        1 for row in condition_rows for t in row if isinstance(_cell_contact(t), Condition)
    ) + sum(1 for af in af_tokens if isinstance(af, Instruction))

    # Number the condition instructions first, row by row, then the AF instructions.
    cond_instr_indices: dict[tuple[int, int], int] = {}
    af_instr_indices: dict[int, int] = {}
    idx = 0
    for row_idx in range(logical_rows):
        for col_idx, tok in enumerate(condition_rows[row_idx]):
            if isinstance(_cell_contact(tok), Condition):
                cond_instr_indices[(row_idx, col_idx)] = idx
                idx += 1
    for row_idx in range(logical_rows):
        af = af_tokens[row_idx]
        if isinstance(af, Instruction):
            af_instr_indices[row_idx] = idx
            idx += 1

    seg_boundaries = _compute_seg_boundaries(condition_rows) if rung_has_instructions else None

    return RungMetadata(
        rung_has_instructions=rung_has_instructions,
        total_instr_count=total_instr_count,
        cond_instr_indices=cond_instr_indices,
        af_instr_indices=af_instr_indices,
        seg_boundaries=seg_boundaries,
    )


# ---------------------------------------------------------------------------
# 5c: Shared grid-building loop
# ---------------------------------------------------------------------------


def _build_rung_grid(
    logical_rows: int,
    condition_rows: Sequence[Sequence[ConditionToken]],
    af_tokens: Sequence[InstructionToken],
    meta: RungMetadata,
    global_row_start: int,
    rung_idx: int,
    is_last_rung: bool,
    single_rung: bool,
    *,
    show_nicknames: bool = False,
) -> bytearray:
    """Build the cell grid bytes for one rung.

    Returns the concatenated grid rows as a bytearray.
    """
    grid = bytearray()

    for local_row in range(logical_rows):
        g = global_row_start + local_row
        cond_row = condition_rows[local_row]
        af = af_tokens[local_row]
        af_kind = _normalize_af(af)
        has_nop = af_kind == "NOP"
        cells: list[bytes] = []
        seg_bound = meta.seg_boundaries[local_row] if meta.seg_boundaries else 0

        for col_idx in range(COLS_PER_ROW):
            if col_idx < CONDITION_COLUMNS:
                token = cond_row[col_idx]
                # A Tee writes the cell of the contact inside it, with the down flag set.
                tee_down = isinstance(token, Tee)
                token = _cell_contact(token)
                # An instruction's segment flag is 1 on row 0.  On a later row it is 0 left
                # of the row's segment boundary, and 1 at or right of the boundary.
                seg = 1 if col_idx >= seg_bound else (0 if local_row > 0 and seg_bound > 0 else 1)
                if isinstance(token, Condition):
                    blob = token.build_blob()
                    params = token.cell_params()
                    cells.append(
                        ClickCell(
                            col=col_idx,
                            global_row=g,
                            rung_idx=rung_idx,
                            local_row=local_row,
                            logical_rows=logical_rows,
                            is_last_rung=is_last_rung,
                            single_rung=single_rung,
                            is_contact=params["is_contact"],
                            rung_has_instructions=meta.rung_has_instructions,
                            segment=seg,
                            wire_right=1,
                            wire_down=1 if tee_down else 0,
                            instr_index=meta.cond_instr_indices[(local_row, col_idx)],
                            blob=blob,
                        ).to_bytes()
                    )
                else:
                    seg, right, down = _TOKEN_FLAGS[token]
                    # On a later row, clear the segment flag left of the segment boundary.
                    if seg and local_row > 0 and seg_bound > 0 and col_idx < seg_bound:
                        seg = 0
                    cells.append(
                        ClickCell(
                            col=col_idx,
                            global_row=g,
                            rung_idx=rung_idx,
                            local_row=local_row,
                            logical_rows=logical_rows,
                            is_last_rung=is_last_rung,
                            single_rung=single_rung,
                            rung_has_instructions=meta.rung_has_instructions,
                            segment=seg,
                            wire_right=right,
                            wire_down=down,
                            row_start_flag=1
                            if (
                                has_nop
                                and local_row > 0
                                and col_idx == 0
                                and not meta.rung_has_instructions
                            )
                            else 0,
                        ).to_bytes()
                    )
            else:  # AF column (col 31)
                if isinstance(af, Instruction):
                    from .instructions.math import Math

                    blob = (
                        af.build_blob(show_nicknames=show_nicknames)
                        if isinstance(af, Math)
                        else af.build_blob()
                    )
                    # A decoded instruction that writes its stored blob also writes the cell
                    # row counts that were stored with it.
                    params = {**af.cell_params(), **stored_cell_rows(af)}
                    is_multi_row = params.get("visual_rows", 1) > 1
                    cells.append(
                        ClickCell(
                            col=col_idx,
                            global_row=g,
                            rung_idx=rung_idx,
                            local_row=local_row,
                            logical_rows=logical_rows,
                            is_last_rung=is_last_rung,
                            single_rung=single_rung,
                            is_contact=False,
                            rung_has_instructions=meta.rung_has_instructions,
                            segment=_af_segment(local_row, is_multi_row, single_rung),
                            wire_right=int(params.get("wire_right", 1)),
                            instr_index=meta.af_instr_indices[local_row],
                            blob=blob,
                            row_span=params.get("visual_rows", 1),
                            visual_rows=params.get("sub_rows", params.get("visual_rows", 1)),
                        ).to_bytes()
                    )
                else:
                    cells.append(
                        ClickCell(
                            col=col_idx,
                            global_row=g,
                            rung_idx=rung_idx,
                            local_row=local_row,
                            logical_rows=logical_rows,
                            is_last_rung=is_last_rung,
                            single_rung=single_rung,
                            rung_has_instructions=meta.rung_has_instructions,
                            segment=1 if has_nop else 0,
                            af_nop=1 if has_nop else 0,
                            instr_count=meta.total_instr_count,
                        ).to_bytes()
                    )

        grid += build_row(cells)

    return grid
