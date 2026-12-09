"""``csv_rows`` and ``write_csv`` accept a ``Circuit`` wherever they accept a ``Rung``.

``csv_rows([circuit])`` returns the rows of ``csv_rows(lay_out(circuit))``, and raises the
same errors and warnings, without a second layout of the circuit's rungs.
"""

from __future__ import annotations

import os
import warnings
from collections.abc import Callable
from contextlib import nullcontext
from functools import cache
from pathlib import Path

import pytest

from laddercodec import (
    Box,
    Branch,
    Circuit,
    Coil,
    CompareContact,
    Contact,
    CsvWriteError,
    Email,
    Home,
    LaddercodecError,
    LayoutError,
    Parallel,
    PositionMove,
    RawInstruction,
    Rung,
    Series,
    UndecodedRungWarning,
    VelocityMove,
    csv_rows,
    lay_out,
    write_csv,
)
from laddercodec.csv import converter as converter_module
from laddercodec.csv import writer as writer_module
from laddercodec.csv.converter import _literal_of
from laddercodec.csv.parser import _parse_single_rung_rows
from laddercodec.csv.writer import _holds_refusal, _same_grid, _token_to_csv
from laddercodec.model import PinnedInstruction
from laddercodec.operands.unchecked import unchecked
from tests.circuit_extract import fixture_circuits

#: Set this variable to run the fixture tests on the circuits of every fixture file.  Without
#: it, they read every ``EVERY``-th file, which takes a twentieth of the time.
ALL = bool(os.environ.get("LADDERCODEC_ALL_CIRCUITS"))
EVERY = 20

#: The number of circuits that ``fixture_circuits()`` reads from every fixture file.  A new
#: fixture raises it.
FIXTURE_CIRCUITS = 3872


@cache
def _circuits() -> list[tuple[str, Circuit]]:
    return fixture_circuits(1 if ALL else EVERY)


def _with_and_without_comment(circuit: Circuit) -> list[Circuit]:
    if circuit.comment is None:
        return [circuit, Circuit(circuit.branch, comment="Run the pump")]
    return [circuit, Circuit(circuit.branch)]


def _outcome(call: Callable[[], object]) -> tuple[object, list[tuple[type, str]]]:
    """Return what *call* returns, or the class, code, click id and text of its error, with
    the warnings that it issues."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            result: object = ("rows", call())
        except LaddercodecError as exc:
            result = ("error", type(exc), exc.code, getattr(exc, "click_id", None), str(exc))
    return result, [(w.category, str(w.message)) for w in caught]


def _mismatch(circuit: Circuit) -> str | None:
    """Return how ``csv_rows([circuit])`` differs from ``csv_rows(lay_out(circuit))``, or
    None if it does not."""
    try:
        rungs = lay_out(circuit)
    except LayoutError as refusal:
        with pytest.raises(CsvWriteError) as caught:
            csv_rows([circuit])
        exc, cause = caught.value, caught.value.__cause__
        want = (refusal.code, refusal.click_id, f"Rung 1: {refusal}")
        if (exc.code, exc.click_id, str(exc)) != want:
            return f"refusal {exc!r} for {refusal!r}"
        if not isinstance(cause, LayoutError) or (str(cause), cause.code) != (
            str(refusal),
            refusal.code,
        ):
            return f"cause {cause!r} for {refusal!r}"
        return None
    # index= numbers the R rows, and stop= reaches only an undecoded marker's row.  The
    # hand-written tests below try the defaults.
    got = _outcome(lambda: csv_rows([circuit], index=True, stop="return"))
    want = _outcome(lambda: csv_rows(rungs, index=True, stop="return"))
    return None if got == want else f"{got} != {want}"


@pytest.mark.skipif(not ALL, reason="set LADDERCODEC_ALL_CIRCUITS to read every fixture")
def test_the_fixtures_hold_every_circuit() -> None:
    assert len(_circuits()) == FIXTURE_CIRCUITS


def test_a_circuit_writes_the_rows_of_its_rungs() -> None:
    """``csv_rows([c])`` returns, raises and warns as ``csv_rows(lay_out(c))`` does."""
    assert len(_circuits()) > 100
    mismatches = [
        f"{where} ({'comment' if c.comment else 'no comment'}): {problem}"
        for where, circuit in _circuits()
        for c in _with_and_without_comment(circuit)
        if (problem := _mismatch(c)) is not None
    ]
    assert mismatches == []


#: The decoded boxes whose ``raw(...)`` text reads back as a ``RawInstruction`` that builds the
#: same blob.  Each other token reads back as itself.
READ_BACK_AS_RAW = (Email, Home, PositionMove, VelocityMove)


def _instruction_texts(rung: Rung) -> list[str]:
    """Return the text of each instruction of *rung*, without the ``NOP`` on the main input
    row of a box with lead rows."""
    mains = {
        row + token.lead_rows
        for row, token in enumerate(rung.instructions)
        if isinstance(token, PinnedInstruction) and token.lead_rows
    }
    return [
        _token_to_csv(token)
        for row, token in enumerate(rung.instructions)
        if token != "" and row not in mains
    ]


def _cells_written(rung: Rung) -> str | None:
    """Return how the rows that ``csv_rows([rung])`` writes differ from the cells of *rung*,
    or None if each written cell is its token's text."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            rows = csv_rows([rung])
        except CsvWriteError as exc:
            return f"refused: {exc}"
    data = [row for row in rows if row[0] != "#"]
    grid = [[_token_to_csv(token) for token in row] for row in rung.conditions]
    at = 0
    for row in data:
        # The writer leaves out a padding row, one of blank cells and | wires.
        while at < len(grid) and grid[at] != row[1:32] and all(c in ("", "|") for c in grid[at]):
            at += 1
        if at == len(grid) or grid[at] != row[1:32]:
            return f"row {at + 1} is written with other conditions"
        at += 1
    # A pin row writes its label, such as .reset(), in the AF cell.
    written = [row[32] for row in data if row[32] != "" and not row[32].startswith(".")]
    if written != _instruction_texts(rung):
        return f"the instructions are written as {written}"
    # A rung that holds a refusal reads back as read_csv(..., unchecked=True) reads it.
    with unchecked() if _holds_refusal(rung) else nullcontext():
        literal, _ = _literal_of(_parse_single_rung_rows(rows))
    for token, read in zip(rung.instructions, literal.instructions, strict=False):
        if isinstance(token, READ_BACK_AS_RAW) and isinstance(read, RawInstruction):
            if read.build_blob() != token.build_blob():
                return f"{type(token).__name__} reads back with another blob"
    replaced = [
        read if isinstance(token, READ_BACK_AS_RAW) and isinstance(read, RawInstruction) else token
        for token, read in zip(rung.instructions, literal.instructions, strict=False)
    ]
    if not _same_grid(Rung(rung.conditions, replaced, rung.comment), literal):
        return "the rows read back without a layout to other cells"
    return None


def test_lay_out_rows_are_written_cell_for_cell() -> None:
    """For each fixture circuit, ``csv_rows`` writes each cell of ``lay_out(c)`` as its
    token's text.  The rows read back to the same cells without a layout, except that an
    ``Email``, ``Home``, ``PositionMove`` or ``VelocityMove`` reads back as a
    ``RawInstruction`` with the same blob."""
    changed = []
    for where, circuit in _circuits():
        try:
            rungs = lay_out(circuit)
        except LayoutError:
            continue
        for number, rung in enumerate(rungs, 1):
            if (problem := _cells_written(rung)) is not None:
                changed.append(f"{where} part {number}: {problem}")
    assert changed == []


# ---------------------------------------------------------------------------
# Circuits written by hand
# ---------------------------------------------------------------------------


def _one(contact: str, coil: str, comment: str | None = None) -> Circuit:
    return Circuit(Branch((Contact(contact),), (Box(Coil(coil)),)), comment)


def _split() -> Circuit:
    """Return a circuit whose outputs meet only at the rail, which ``lay_out`` splits in two."""
    return Circuit(
        Branch(
            (),
            (
                Branch((Contact("X001"),), (Box(Coil("Y001")),)),
                Branch((Contact("X002"),), (Box(Coil("Y002")),)),
            ),
        ),
        comment="Two pumps",
    )


def _too_wide() -> Circuit:
    contacts = tuple(Contact(f"C{n}") for n in range(1, 33))
    return Circuit(Branch(contacts, (Box(Coil("Y001")),)))


def _wire_leg() -> Circuit:
    """Return a circuit with a wire-only Or leg, which ``check()`` reports."""
    leg = Parallel((Contact("X001"), Series(())))
    return Circuit(Branch((leg,), (Box(Coil("Y001")),)))


def _count_layouts(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count the calls to ``drawn`` from the writer and from the read back, and to
    ``lay_out`` from the writer."""
    calls = {"writer": 0, "read back": 0, "lay_out": 0}
    targets = (
        ("writer", writer_module, "drawn"),
        ("read back", converter_module, "drawn"),
        ("lay_out", writer_module, "lay_out"),
    )
    for name, module, attr in targets:
        original = getattr(module, attr)

        def wrapper(*args: object, _name=name, _original=original, **kwargs: object) -> object:
            calls[_name] += 1
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, attr, wrapper)
    return calls


@pytest.mark.parametrize(
    "circuit",
    [_one("X001", "Y001", "Run the pump"), _split(), _wire_leg()],
    ids=["one rung", "split", "wire leg"],
)
def test_a_circuit_is_laid_out_once(monkeypatch: pytest.MonkeyPatch, circuit: Circuit) -> None:
    expected = csv_rows(lay_out(circuit))
    calls = _count_layouts(monkeypatch)
    assert csv_rows([circuit]) == expected
    assert calls == {"writer": 0, "read back": 0, "lay_out": 1}


def test_a_rung_is_still_laid_out_by_the_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    (rung,) = lay_out(_one("X001", "Y001"))
    calls = _count_layouts(monkeypatch)
    csv_rows([rung])
    assert calls == {"writer": 1, "read back": 0, "lay_out": 0}


def test_rungs_and_circuits_mix() -> None:
    rung = lay_out(_one("X003", "Y003"))[0]
    items: list[Rung | Circuit] = [_split(), rung, _one("X004", "Y004")]
    flat = [*lay_out(_split()), rung, *lay_out(_one("X004", "Y004"))]
    assert csv_rows(items, index=True) == csv_rows(flat, index=True)
    markers = [row[0] for row in csv_rows(items, index=True) if row[0].startswith("R")]
    assert markers == ["R1", "R2", "R3", "R4"]


def test_a_refused_circuit_raises_csv_write_error_with_its_cause() -> None:
    circuit = _too_wide()
    with pytest.raises(LayoutError) as refusal:
        lay_out(circuit)
    with pytest.raises(CsvWriteError) as caught:
        csv_rows([_split(), circuit])
    exc = caught.value
    # The split circuit writes rungs 1 and 2, so the refused circuit would start rung 3.
    assert str(exc) == f"Rung 3: {refusal.value}"
    assert exc.code == refusal.value.code == "layout-too-wide"
    assert exc.click_id is None
    assert isinstance(exc.__cause__, LayoutError)
    assert exc.__cause__.term == refusal.value.term == Contact("C32")


def test_a_circuit_too_tall_for_click_keeps_lay_out_code() -> None:
    outputs = tuple(Box(Coil(f"C{n}")) for n in range(1, 34))
    circuit = Circuit(Branch((Contact("X001"),), outputs))
    with pytest.raises(CsvWriteError) as caught:
        csv_rows([circuit])
    assert caught.value.code == "layout-too-tall"
    assert isinstance(caught.value.__cause__, LayoutError)
    assert caught.value.__cause__.rows == 33


def test_a_rung_after_a_split_circuit_is_counted_in_messages() -> None:
    bad = Rung([[Contact("X001")]], [Coil("Y001")], None)
    with pytest.raises(CsvWriteError, match=r"^Rung 3: "):
        csv_rows([_split(), bad])


@pytest.mark.parametrize("stop", ["end", "return"])
def test_a_compare_that_does_not_read_back_becomes_a_marker(stop: str) -> None:
    compare = CompareContact("==", '"A"=="B"', '"C"')
    circuit = Circuit(Branch((compare,), (Box(Coil("Y001")),)), comment="Check")
    items = [_split(), circuit]
    flat = [*lay_out(_split()), *lay_out(circuit)]
    got, got_warnings = _outcome(lambda: csv_rows(items, stop=stop))  # type: ignore[arg-type]
    want, want_warnings = _outcome(lambda: csv_rows(flat, stop=stop))  # type: ignore[arg-type]
    assert got == want
    assert got_warnings == want_warnings
    assert [category for category, _ in got_warnings] == [UndecodedRungWarning]


def test_write_csv_writes_a_circuit_as_its_rungs(tmp_path: Path) -> None:
    items = [_split(), _wire_leg()]
    write_csv(tmp_path / "circuits.csv", items, index=True)
    write_csv(tmp_path / "rungs.csv", [*lay_out(_split()), *lay_out(_wire_leg())], index=True)
    assert (tmp_path / "circuits.csv").read_bytes() == (tmp_path / "rungs.csv").read_bytes()


def test_write_csv_refuses_a_circuit_before_it_opens_the_file(tmp_path: Path) -> None:
    path = tmp_path / "out.csv"
    with pytest.raises(CsvWriteError):
        write_csv(path, [_one("X001", "Y001"), _too_wide()])
    assert not path.exists()
