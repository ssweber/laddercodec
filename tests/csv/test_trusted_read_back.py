"""The writer reads a rung in CLICK's layout back only if a cell does not read back on its own.

``csv_rows`` skips the read-back of the rows when each cell of a rung in CLICK's layout is a
plain wire or blank, or a token that its class's checks built and whose CSV text reads back
to it (``_cells_read_back``).  These tests check what that skip relies on:

- each token in the fixtures, and each token that ``devtools/field_sweep.py`` builds with
  odd values, reads back on its own, or the writer refuses a rung that holds it;
- the rows of each fixture rung that the writer does not read back would read back to the
  rung;
- ``csv_rows`` returns, raises and warns the same with the skip and without it, for the
  fixture rungs, the field sweep and random circuits with pinned and tall boxes.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import random
import warnings
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from types import ModuleType

import pytest

from laddercodec import (
    Box,
    Branch,
    Circuit,
    Coil,
    CompareContact,
    Contact,
    Counter,
    CsvWriteError,
    LaddercodecError,
    Parallel,
    Rung,
    Search,
    Send,
    Series,
    Shift,
    Tee,
    Timer,
    csv_rows,
    decode,
    lay_out,
    read_csv,
)
from laddercodec.csv import writer as writer_module
from laddercodec.csv.writer import (
    _cells_read_back,
    _drawn,
    _passed_checks,
    _reads_back_alone,
    _rung_rows,
    _validate_roundtrip,
)
from laddercodec.instructions import Condition, Instruction

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN_CSVS = sorted(
    [
        *(FIXTURES / "ladder_captures" / "golden").glob("*.csv"),
        *(FIXTURES / "coverage" / "golden").glob("*.csv"),
    ]
)
#: Decoded rungs: the CLICK v4 captures and the tumbler programs' clipboard captures.
DECODED_BINS = sorted(
    [*(FIXTURES / "v4_captures").glob("*.bin"), *FIXTURES.glob("tumbler/**/*.bin")]
)


def _read_all(paths: list[Path], read: Callable[[Path], list[Rung]]) -> list[Rung]:
    """Return the rungs of each file in *paths* that *read* reads."""
    rungs: list[Rung] = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for path in paths:
            try:
                rungs += read(path)
            except Exception:  # noqa: BLE001 - a fixture that does not read is not a case here
                continue
    return rungs


@cache
def _fixture_rungs() -> list[Rung]:
    return [
        *_read_all(GOLDEN_CSVS, lambda p: read_csv(p, unchecked=True)),
        *_read_all(DECODED_BINS, lambda p: decode(p.read_bytes())),
    ]


def _cells(rung: Rung) -> Iterator[tuple[object, bool]]:
    """Yield each cell of *rung* that is not text, with whether it is in column AF."""
    for row in rung.conditions:
        for cell in row:
            if not isinstance(cell, str):
                yield cell, False
    for cell in rung.instructions:
        if not isinstance(cell, str):
            yield cell, True


def _sweep() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "field_sweep", ROOT / "devtools" / "field_sweep.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@cache
def _sweep_rungs() -> list[Rung]:
    """Return each golden rung with one token rebuilt with a field sweep's odd value.

    Each golden token is rebuilt once, in the first rung that holds it.  A rebuild that its
    class refuses is left out.
    """
    sweep = _sweep()
    seen: set[str] = set()
    out: list[Rung] = []

    def rebuilt(token: Condition | Instruction) -> Iterator[object]:
        key = sweep.key_of(token)
        if key in seen:
            return
        seen.add(key)
        for changes in sweep.rebuilds(token):
            try:
                yield dataclasses.replace(token, **changes)
            except Exception:  # noqa: BLE001 - the class refuses the value
                continue

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for path in GOLDEN_CSVS:
            for rung in read_csv(path):
                for r, row in enumerate(rung.conditions):
                    for c, cell in enumerate(row):
                        base = cell.contact if isinstance(cell, Tee) else cell
                        if not isinstance(base, Condition):
                            continue
                        for new in rebuilt(base):
                            conditions = [list(x) for x in rung.conditions]
                            conditions[r][c] = Tee(new) if isinstance(cell, Tee) else new
                            out.append(Rung(conditions, rung.instructions, rung.comment))
                for r, af in enumerate(rung.instructions):
                    if not isinstance(af, Instruction):
                        continue
                    for new in rebuilt(af):
                        instructions = list(rung.instructions)
                        instructions[r] = new
                        out.append(Rung(rung.conditions, instructions, rung.comment))
    return out


def _outcome(rung: Rung) -> tuple[object, list[tuple[str, str]]]:
    """Return the rows that ``csv_rows`` returns for *rung*, or the class, code and text of
    its error, with the warnings that it issues."""
    return _outcome_of([rung])


def _outcome_of(items: list[Rung] | list[Circuit]) -> tuple[object, list[tuple[str, str]]]:
    """Return the rows that ``csv_rows`` returns for *items*, or the class, code and text of
    its error, with the warnings that it issues."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            result: object = csv_rows(items)
        except Exception as exc:  # noqa: BLE001 - the error itself is the outcome
            result = (type(exc).__name__, getattr(exc, "code", None), str(exc))
    return result, [(w.category.__name__, str(w.message)) for w in caught]


def test_each_fixture_token_reads_back_alone() -> None:
    """Each token in the fixtures that its class's checks built reads back on its own."""
    tokens = {
        id(cell): (cell, af)
        for rung in _fixture_rungs()
        for cell, af in _cells(rung)
        if _passed_checks(cell)
    }
    assert len(tokens) > 1000
    failed = [repr(cell) for cell, af in tokens.values() if not _reads_back_alone(cell, af=af)]
    assert failed == []


def test_a_field_sweep_token_reads_back_alone_or_is_refused() -> None:
    """A token built with an odd value either reads back on its own, or ``csv_rows``
    refuses a rung that holds it."""
    rungs = _sweep_rungs()
    assert len(rungs) > 200
    let_through = []
    for rung in rungs:
        if _cells_read_back(rung):
            continue
        if all(_passed_checks(cell) for cell, _ in _cells(rung)):
            result, _ = _outcome(rung)
            if not isinstance(result, tuple):
                let_through.append(repr(rung.instructions))
    assert let_through == []


def test_rows_that_are_not_read_back_would_read_back() -> None:
    """The rows of each fixture rung that the writer does not read back read back to it."""
    checked = 0
    for rung in [*_fixture_rungs(), *_sweep_rungs()]:
        try:
            parts = _drawn(rung, "The rung")
        except CsvWriteError:
            continue
        for part, exact, settled in parts:
            if exact and _cells_read_back(part):
                _validate_roundtrip(part, _rung_rows(part), exact=exact, settled=settled)
                checked += 1
    assert checked > 1000


@pytest.mark.parametrize("source", ["fixtures", "field sweep"])
def test_the_skip_changes_no_rows_errors_or_warnings(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rungs = _fixture_rungs() if source == "fixtures" else _sweep_rungs()
    skipped = [_outcome(rung) for rung in rungs]
    monkeypatch.setattr(writer_module, "_cells_read_back", lambda rung: False)
    assert [_outcome(rung) for rung in rungs] == skipped


class _RandomCircuit:
    """Build a random circuit from a seed, with contacts, compares, coils, NOPs, retained
    timers, counters with their pins, shift registers and searches."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.n = 0

    def contact(self) -> object:
        self.n += 1
        k = self.rng.random()
        if k < 0.1:
            return CompareContact(op="==", left=f"DS{self.n}", right="5")
        if k < 0.2:
            return Contact(f"C{self.n}", kind=self.rng.choice(["nc", "rise", "fall"]))
        return Contact(f"C{self.n}")

    def term(self, depth: int) -> object:
        r = self.rng.random()
        if depth > 0 and r < 0.3:
            legs = [self.term(depth - 1) for _ in range(self.rng.randint(2, 3))]
            if self.rng.random() < 0.2:
                legs.insert(self.rng.randrange(len(legs) + 1), Series(()))
            return Parallel(legs)
        if depth > 0 and r < 0.45:
            return Series([self.term(depth - 1) for _ in range(self.rng.randint(2, 3))])
        return self.contact()

    def box(self, depth: int) -> Box:
        self.n += 1
        k = self.rng.random()
        if k < 0.1:
            timer = Timer("on_delay", f"T{self.n}", f"TD{self.n}", "100", "Tms", retained=True)
            return Box(timer, {".reset": self.term(depth)})
        if k < 0.3:
            kind = "count_up" if k < 0.2 else "count_down"
            down = kind == "count_up" and self.rng.random() < 0.5
            reset = self.rng.random() < 0.7
            counter = Counter(
                kind, f"CT{self.n}", f"CTD{self.n}", "10", down_enabled=down, reset_enabled=reset
            )
            pins = {}
            if down:
                pins[".down"] = self.term(depth)
            if reset:
                pins[".reset"] = self.term(depth)
            return Box(counter, pins)
        if k < 0.38:
            shift = Shift(f"C{self.n + 100}", f"C{self.n + 108}")
            return Box(shift, {".clock": self.term(depth), ".reset": self.term(depth)})
        if k < 0.46:
            return Box(Search("DS1", "DS5", "DS10", "DS11", f"C{self.n}", "=="))
        if k < 0.5:
            return Box("NOP")
        return Box(Coil(f"C{self.n}"))

    def branch(self, width: int, depth: int) -> Branch:
        terms = [self.term(depth) for _ in range(width)]
        outputs: list[object] = []
        for _ in range(self.rng.randint(1, 3)):
            if depth > 0 and self.rng.random() < 0.3:
                outputs.append(self.branch(self.rng.randint(0, 3), depth - 1))
            else:
                outputs.append(self.box(depth))
        return Branch(terms, outputs)  # type: ignore[arg-type]

    def circuit(self) -> Circuit:
        branch = self.branch(self.rng.randint(0, 6), self.rng.randint(0, 3))
        return Circuit(branch, self.rng.choice([None, "Pump", "a\nb", ""]))


def test_the_skip_changes_nothing_for_random_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """For random circuits, and for the rungs that ``lay_out()`` returns for them,
    ``csv_rows`` returns, raises and warns the same with the skip and without it."""
    cases: list[list[Rung] | list[Circuit]] = []
    for seed in range(800):
        try:
            circuit = _RandomCircuit(seed).circuit()
        except LaddercodecError:
            continue
        cases.append([circuit])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                cases.append(lay_out(circuit))
            except LaddercodecError:
                pass
    skipped_rungs = sum(
        _cells_read_back(rung) for case in cases for rung in case if isinstance(rung, Rung)
    )
    assert len(cases) > 800 and skipped_rungs > 300
    skipped = [_outcome_of(case) for case in cases]
    monkeypatch.setattr(writer_module, "_cells_read_back", lambda rung: False)
    assert [_outcome_of(case) for case in cases] == skipped


ROW = [Contact("X001"), *["-"] * 30]


@pytest.mark.parametrize(
    ("rung", "message"),
    [
        (Rung([[Contact("X001"), "zz", *["-"] * 29]], [Coil("Y001")], None), "'zz'"),
        (Rung([ROW], ["zz"], None), "'zz'"),
        (Rung([[Contact("X001"), " -", *["-"] * 29]], [Coil("Y001")], None), "col B"),
    ],
    ids=["text condition", "text AF", "wire with a space"],
)
def test_a_text_cell_that_reads_back_as_other_text_is_refused(rung: Rung, message: str) -> None:
    with pytest.raises(CsvWriteError, match=message):
        csv_rows([rung])


def test_a_value_that_the_csv_text_does_not_hold_is_refused() -> None:
    """The writer refuses a checked token whose CSV text drops a value.

    ``Send`` refuses ``error=None``, so the test sets the field after the checks.
    """
    send = Send.from_csv_token(
        'send(target=ModbusTcpTarget(name="tcp",ip="192.168.1.10",port=502,device_id=1),'
        'remote_start="C1",source=C11,success=C2,exception_response=DS100)'
    )
    with pytest.raises(LaddercodecError, match="not text"):
        dataclasses.replace(send, error=None)
    odd = dataclasses.replace(send)
    object.__setattr__(odd, "error", None)
    assert _passed_checks(odd)
    assert not _reads_back_alone(odd, af=True)
    with pytest.raises(CsvWriteError, match="AF mismatch at row 1"):
        csv_rows([Rung([ROW, [""] * 31], [odd, ""], None)])
