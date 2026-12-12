"""Tests for laddercodec.csv.converter.

Most tests read a rung as written, with ``convert_literal``. They cover pin rows, the blank
rows added below a box that spans several rows, and wire hydration. Hydration continues a
vertical wire by writing ``|`` into blank cells below a ``T`` or ``|``. ``TestLayout`` reads
through ``convert_rung``, which also lays the rung out again as CLICK's syntax check draws it.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from laddercodec import CsvLocation, FieldError, check
from laddercodec._layout import circuit
from laddercodec.csv.ast import (
    AfBlank,
    AfCall,
    BlankCondition,
    ComparisonCondition,
    ContactCondition,
    EdgeCondition,
    HorizontalWire,
    RungAst,
)
from laddercodec.csv.contract import CONDITION_COLUMNS, CSV_HEADER
from laddercodec.csv.converter import (
    CsvReadError,
    _hydrate_wire_continuations,
    af_node_to_token,
    condition_node_to_token,
    convert_literal,
    convert_rung,
)
from laddercodec.csv.parser import parse_csv_file
from laddercodec.decode import Rung
from laddercodec.instructions import (
    Coil,
    CompareContact,
    Contact,
    Counter,
    Drum,
    ForLoop,
    Next,
    RawInstruction,
    Return,
    Search,
    Shift,
    Tee,
    Timer,
)
from laddercodec.instructions.raw import _decompose_blob
from laddercodec.instructions.timer import from_tags as timer_from_tags
from laddercodec.model import Reason


def _write_csv(path: Path, rows: list[tuple[str, list[str], str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        for marker, conditions, af in rows:
            writer.writerow([marker, *conditions, af])


def _fields(rung: Rung) -> tuple[int, tuple, tuple, str | None]:
    return rung.logical_rows, rung.conditions, rung.instructions, rung.comment


def _literal(rung: RungAst, *, strict: bool = True) -> tuple[int, tuple, tuple, str | None]:
    """Return ``(rows, conditions, instructions, comment)`` of the rung as written."""
    return _fields(convert_literal(rung, strict=strict))


def _laid_out(rung: RungAst) -> tuple[int, tuple, tuple, str | None]:
    """Lay *rung* out, which must give one rung, and return the same fields of that rung."""
    (got,) = convert_rung(rung)
    return _fields(got)


def _blank() -> list[str]:
    return [""] * len(CONDITION_COLUMNS)


def _wire_row(contact: str = "X001", col: int = 0) -> list[str]:
    row = ["-"] * len(CONDITION_COLUMNS)
    row[col] = contact
    return row


class TestConvertSimpleRungs:
    def test_coil_rung(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "out(Y001)")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, comment = _literal(rung)
        assert lr == 1
        assert isinstance(conds[0][0], Contact)
        assert isinstance(afs[0], Coil)
        assert comment is None

    def test_nop_rung(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "NOP")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 1
        assert afs[0] == "NOP"

    def test_comment_extracted(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        cmt = ["comment text"] + [""] * (len(CONDITION_COLUMNS) - 1)
        _write_csv(
            csv_path,
            [
                ("#", cmt, ""),
                ("R", _wire_row(), "out(Y001)"),
            ],
        )
        rung = parse_csv_file(csv_path).rungs[0]
        _, _, _, comment = _literal(rung)
        assert comment == "comment text"


class TestTimerAutopad:
    def test_non_retentive_auto_adds_blank_row(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "on_delay(T1,TD1,preset=1000,unit=Tms)")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 2
        assert isinstance(afs[0], Timer)
        assert afs[0].retained is False
        assert afs[1] == ""
        assert all(c == "" for c in conds[1])  # blank padding row

    def test_off_delay_auto_adds_blank_row(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "off_delay(T2,TD2,preset=500,unit=Ts)")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 2
        assert isinstance(afs[0], Timer)
        assert afs[1] == ""

    def test_no_autopad_when_user_provides_two_rows(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        wires = ["-"] * len(CONDITION_COLUMNS)
        _write_csv(
            csv_path,
            [
                ("R", _wire_row(), "on_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", wires, ""),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 2
        assert all(c == "-" for c in conds[1])  # user wires preserved


class TestGenericTallRows:
    def test_search_inserts_blank_continuation_before_following_af(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C10"), "search(DS72..DS81 == DS71,result=DS82,found=C81)"),
                ("", _wire_row("C11"), "out(Y001)"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)

        assert lr == 3
        assert isinstance(afs[0], Search)
        assert afs[1] == ""
        assert isinstance(afs[2], Coil)
        assert all(c == "" for c in conds[1])
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C11"

    def test_search_later_in_rung_auto_adds_trailing_blank_row(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C12"), "out(Y002)"),
                ("", _wire_row("C13"), "search(DS90..DS99 == DS89,result=DS100,found=C14)"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)

        assert lr == 3
        assert isinstance(afs[0], Coil)
        assert isinstance(afs[1], Search)
        assert afs[2] == ""
        assert all(c == "" for c in conds[2])


def _cells(cells: dict[int, str], wire_from: int | None = None) -> list[str]:
    """Return a condition row with *cells* set and ``-`` in each blank cell from column
    *wire_from* to AE."""
    row = _blank()
    for col, token in cells.items():
        row[col] = token
    if wire_from is not None:
        row[wire_from:] = [token or "-" for token in row[wire_from:]]
    return row


_COPY1 = "copy(1,DS1)"
_COPY2 = "copy(2,DS2)"

#: Three OR legs, C1 to C3, that join on one vertical wire before two Copy boxes.
_OR_LEGS = [
    ("R", _cells({0: "X1", 1: "T:C1", 2: "T"}, 3), _COPY1),
    ("", _cells({1: "T:C2", 2: "T"}, 3), _COPY2),
    ("", _cells({1: "C3"}), ""),
]


def _convert(tmp_path: Path, rows: list[tuple[str, list[str], str]]):
    csv_path = tmp_path / "main.csv"
    _write_csv(csv_path, rows)
    rung = parse_csv_file(csv_path).rungs[0]
    return rung, _laid_out(rung)


class TestLayout:
    """OR legs beside a box that spans several rows are laid out as CLICK's syntax check
    draws them."""

    def test_legs_keep_their_rows(self, tmp_path: Path) -> None:
        rung, (lr, conds, afs, _) = _convert(tmp_path, _OR_LEGS)
        assert lr == 4
        assert [type(a).__name__ for a in afs] == ["Copy", "str", "Copy", "str"]
        legs = [conds[r][1] for r in range(4)]
        assert legs[:3] == [Tee(Contact("C1")), Tee(Contact("C2")), Contact("C3")]
        assert legs[3] == ""
        assert [conds[r][2] for r in range(4)] == ["T", "|", "-", ""]
        assert conds[1][3:] == ("",) * 28
        assert conds[2][3:] == ("-",) * 28
        assert all(c == "" for c in conds[3])

    def test_one_row_output_below_a_copy(self, tmp_path: Path) -> None:
        rows = [*_OR_LEGS]
        rows[1] = ("", rows[1][1], "out(Y001)")
        rung, (lr, conds, afs, _) = _convert(tmp_path, rows)
        assert lr == 3
        assert isinstance(afs[2], Coil)
        assert [conds[r][2] for r in range(3)] == ["T", "|", "-"]

    def test_written_compact_layout_reads_as_written(self, tmp_path: Path) -> None:
        rows = [
            _OR_LEGS[0],
            ("", _cells({1: "T:C2", 2: "|"}), ""),
            ("", _cells({1: "C3"}, 2), _COPY2),
        ]
        rung, (lr, conds, afs, _) = _convert(tmp_path, rows)
        assert _literal(rung)[:3] == (lr, conds, afs)
        _, (lr2, conds2, afs2, _) = _convert(tmp_path, _OR_LEGS)
        assert (lr, conds, afs) == (lr2, conds2, afs2)

    @pytest.mark.parametrize(
        "rows",
        [
            pytest.param(
                [
                    ("R", _cells({0: "X1", 1: "T:C1", 2: "C5", 3: "T"}, 4), _COPY1),
                    ("", _cells({1: "T:C2", 2: "-", 3: "T"}, 4), _COPY2),
                    ("", _cells({1: "C3", 2: "-"}), ""),
                ],
                id="two-column legs",
            ),
            pytest.param(
                [_OR_LEGS[0], ("", _cells({1: "T:C2", 2: "T", 3: "X5"}, 4), _COPY2), _OR_LEGS[2]],
                id="contact right of the vertical",
            ),
            pytest.param(
                [_OR_LEGS[0], ("", _cells({1: "T", 2: "T"}, 3), _COPY2), _OR_LEGS[2]],
                id="wire leg",
            ),
            pytest.param(
                [_OR_LEGS[0], ("", _cells({1: "T:C2", 2: "-"}, 3), _COPY2), _OR_LEGS[2]],
                id="right vertical stops above the last leg",
            ),
            pytest.param([*_OR_LEGS, ("", _blank(), "")], id="row below the legs"),
            pytest.param(
                [_OR_LEGS[0], ("", _OR_LEGS[1][1], "on_delay(T1,TD1,preset=1000,unit=Tms)")],
                id="timer output",
            ),
            pytest.param(
                [_OR_LEGS[0], ("", _OR_LEGS[1][1], "NOP"), _OR_LEGS[2]],
                id="NOP row",
            ),
            pytest.param(
                [
                    ("R", _cells({0: "X1"}, 1), _COPY1),
                    ("", _cells({0: "X2"}, 1), _COPY2),
                ],
                id="branches from the rail",
            ),
            pytest.param(
                [
                    ("R", _cells({0: "X1", 1: "T"}, 2), _COPY1),
                    ("", _cells({1: "C2"}, 2), _COPY2),
                ],
                id="contact on a branch, not an OR leg",
            ),
        ],
    )
    def test_other_shapes_keep_their_circuit(self, tmp_path: Path, rows) -> None:
        """Whatever cells the layout moves, the rung it returns has the circuit as written.

        If check() reports a problem in the rung as written, convert_rung returns that rung
        unchanged. One such case is C3 feeding no box when the right vertical stops above it.
        """
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, rows)
        drawn = convert_literal(parse_csv_file(csv_path).rungs[0])
        got = convert_rung(parse_csv_file(csv_path).rungs[0])
        if check(drawn):
            assert got == [drawn]
        else:
            assert circuit(got) == circuit([drawn])


class TestPinRows:
    def test_reset_makes_timer_retentive(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        wires = ["-"] * len(CONDITION_COLUMNS)
        _write_csv(
            csv_path,
            [
                ("R", _wire_row(), "on_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", wires, ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 2
        timer = afs[0]
        assert isinstance(timer, Timer)
        assert timer.retained is True
        assert afs[1] == ""  # .reset() makes the timer retentive and leaves no instruction

    def test_off_delay_rejects_reset(self, tmp_path: Path) -> None:
        """CLICK's Timer dialog offers Retentive only for an On Delay timer."""
        csv_path = tmp_path / "main.csv"
        wires = ["-"] * len(CONDITION_COLUMNS)
        _write_csv(
            csv_path,
            [
                ("R", _wire_row(), "off_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", wires, ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(ValueError, match="an off_delay timer can't be retentive"):
            _literal(rung)

    def test_retentive_off_delay_blob_decodes_as_raw(self) -> None:
        """A retentive Off Delay blob is not decoded as a Timer.

        CLICK's dialog never writes such a blob, and laddercodec cannot encode such a Timer.
        """
        on = Timer("on_delay", "T1", "TD1", "1000", "Tms", retained=True)
        tags = {tag: value for tag, _s, value in _decompose_blob(on.build_blob())[4]}
        tags[0x21FA] = "1"  # off_delay
        assert timer_from_tags("Tmr", 0x2718, tags) is None

    def test_reset_with_condition(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        reset_row = _wire_row("X002")
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("X001"), "on_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", reset_row, ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 2
        assert isinstance(afs[0], Timer) and afs[0].retained is True
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].operand == "X002"
        assert afs[1] == ""

    @pytest.mark.parametrize(
        ("afs", "message"),
        [
            pytest.param(
                ["out(Y001)", ".reset()"],
                r"out\(\) has no pins, so the \.reset\(\) row below it belongs to no box",
                id="under-a-coil",
            ),
            pytest.param([".reset()"], r"The \.reset\(\) row has no box above it", id="first-row"),
            pytest.param(
                ["copy(DS1,DS2)", "", ".reset()"],
                r"copy\(\) has no pins",
                id="under-a-copy",
            ),
            pytest.param(
                ["NOP", ".reset()"],
                r"NOP has no pins",
                id="under-a-nop",
            ),
            pytest.param(
                ["on_delay(T1,TD1,preset=1,unit=Tms)", "out(Y001)", ".reset()"],
                r"out\(\) has no pins",
                id="coil-between-timer-and-pin",
            ),
            pytest.param(
                ["on_delay(T1,TD1,preset=1,unit=Tms)", ".reset()", ".down()"],
                r"on_delay\(\) has no \.down\(\) pin\. Its only pin is \.reset\(\)\.",
                id="after-the-last-pin",
            ),
            pytest.param(
                ["on_delay(T1,TD1,preset=1,unit=Tms)", ".reset()", "", ".reset()"],
                r"The \.reset\(\) row is below the end of the on_delay\(\) box",
                id="second-reset-after-a-blank-row",
            ),
            pytest.param(
                ["count_up(CT1,CTD1,preset=100)", ".reset()", "", ".down()"],
                r"The \.down\(\) row is below the end of the count_up\(\) box.*"
                r"in the order \.down\(\), \.reset\(\)\.",
                id="down-after-reset",
            ),
        ],
    )
    def test_pin_row_that_no_box_takes_raises(
        self, tmp_path: Path, afs: list[str], message: str
    ) -> None:
        """A pin row that no box takes in raises at its AF cell.  It is never dropped."""
        csv_path = tmp_path / "main.csv"
        rows = [("R" if i == 0 else "", _wire_row(), af) for i, af in enumerate(afs)]
        _write_csv(csv_path, rows)

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match=message) as caught:
            _literal(rung)
        location = CsvLocation.of(caught.value)
        assert location is not None
        assert (location.row, location.column_name) == (len(afs) - 1, "AF")

    def test_unknown_pin_raises(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        wires = ["-"] * len(CONDITION_COLUMNS)
        _write_csv(
            csv_path,
            [
                ("R", _wire_row(), "on_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", wires, ".bogus()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match=r"bogus\(\) is not a pin token"):
            _literal(rung)


class TestConditionNodeToToken:
    def test_blank(self) -> None:
        assert condition_node_to_token(BlankCondition()) == ""

    def test_wire(self) -> None:
        assert condition_node_to_token(HorizontalWire()) == "-"

    def test_contact_no(self) -> None:
        node = ContactCondition(operand="X001", negated=False, immediate=False)
        result = condition_node_to_token(node)
        assert isinstance(result, Contact)
        assert result.kind == "no"
        assert result.operand == "X001"

    def test_contact_wire_down(self) -> None:
        node = ContactCondition(operand="X001", negated=False, immediate=False, wire_down=True)
        assert condition_node_to_token(node) == Tee(Contact("X001"))

    def test_edge_wire_down(self) -> None:
        node = EdgeCondition(kind="rise", operand="X002", wire_down=True)
        assert condition_node_to_token(node) == Tee(Contact("X002", kind="rise"))

    def test_compare_wire_down(self) -> None:
        node = ComparisonCondition(left="DS1", op="==", right="1", wire_down=True)
        assert condition_node_to_token(node) == Tee(CompareContact("==", "DS1", "1"))

    def test_immediate(self) -> None:
        node = ContactCondition(operand="X001", negated=False, immediate=True)
        result = condition_node_to_token(node)
        assert isinstance(result, Contact)
        assert result.immediate is True


class TestAfNodeToToken:
    def test_blank(self) -> None:
        assert af_node_to_token(AfBlank()) == ""

    def test_nop(self) -> None:
        assert af_node_to_token(AfCall(name="NOP", args=(), known=False)) == "NOP"

    def test_coil(self) -> None:
        node = AfCall(name="out", args=("Y001",), known=True)
        result = af_node_to_token(node)
        assert isinstance(result, Coil)
        assert result.kind == "out"
        assert result.operand == "Y001"

    def test_coil_immediate_range(self) -> None:
        node = AfCall(name="out", args=("immediate(Y1..Y2)",), known=True)
        result = af_node_to_token(node)
        assert isinstance(result, Coil)
        assert result.immediate is True
        assert result.operand == "Y001"
        assert result.range_end == "Y002"

    def test_timer(self) -> None:
        node = AfCall(
            name="on_delay",
            args=("T1", "TD1"),
            known=True,
            kwargs={"preset": "1000", "unit": "Tms"},
        )
        result = af_node_to_token(node)
        assert isinstance(result, Timer)
        assert result.kind == "on_delay"
        assert result.done == "T1"
        assert result.preset == "1000"

    def test_timer_rejects_unknown_unit(self) -> None:
        node = AfCall(
            name="on_delay",
            args=("T1", "TD1"),
            known=True,
            kwargs={"preset": "1000", "unit": "BadUnit"},
        )
        with pytest.raises(FieldError) as raised:
            af_node_to_token(node)
        assert raised.value.field == "Timer.unit"
        assert raised.value.reason is Reason.CHOICE

    @pytest.mark.parametrize("unit", ["Tms", "Ts", "Tm", "Th", "Td"])
    def test_time_drum_accepts_known_unit(self, unit: str) -> None:
        node = AfCall(
            name="time_drum",
            args=(),
            known=True,
            kwargs={
                "outputs": "[C211,C212]",
                "presets": "[100,200]",
                "unit": unit,
                "pattern": "[[1,0],[0,1]]",
                "current_step": "DS186",
                "accumulator": "TD5",
                "completion_flag": "C213",
            },
        )
        result = af_node_to_token(node)
        assert isinstance(result, Drum)
        assert result.unit == unit

    def test_time_drum_rejects_unsupported_unit(self) -> None:
        node = AfCall(
            name="time_drum",
            args=(),
            known=True,
            kwargs={
                "outputs": "[C211,C212]",
                "presets": "[100,200]",
                "unit": "BadUnit",
                "pattern": "[[1,0],[0,1]]",
                "current_step": "DS186",
                "accumulator": "TD5",
                "completion_flag": "C213",
            },
        )
        with pytest.raises(FieldError, match="Drum.unit: 'BadUnit' is not one of Tms, Ts"):
            af_node_to_token(node)

    def test_return(self) -> None:
        node = AfCall(name="return", args=(), known=True)
        result = af_node_to_token(node)
        assert isinstance(result, Return)

    def test_return_rejects_args(self) -> None:
        node = AfCall(name="return", args=("X1",), known=True)
        with pytest.raises(ValueError, match="return expects no arguments"):
            af_node_to_token(node)

    def test_raw(self) -> None:
        # Minimal valid blob: class name "X" + type marker + part count + field count(0)
        blob_hex = "580000002711000001000000000000"
        node = AfCall(name="raw", args=("X", blob_hex), known=False)
        result = af_node_to_token(node)
        assert isinstance(result, RawInstruction)
        assert result.class_name == "X"
        assert result.blob == bytes.fromhex(blob_hex)

    def test_raw_fields_token_keeps_multipart_extras(self) -> None:
        # Click numbers part extras from 1 (a timer's part count 2 is followed by 01).
        timer_blob = Timer.from_csv_token("on_delay(T1,TD1,preset=1000,unit=Tms)").build_blob()
        raw = RawInstruction(class_name="Tmr", blob=timer_blob, part_count=2)
        assert RawInstruction.from_csv_token(raw.to_csv()).blob == timer_blob

    def test_counter(self) -> None:
        node = AfCall(
            name="count_up",
            args=("CT1", "CTD1"),
            known=True,
            kwargs={"preset": "100"},
        )
        result = af_node_to_token(node)
        assert isinstance(result, Counter)
        assert result.kind == "count_up"
        assert result.done == "CT1"
        assert result.accumulator == "CTD1"
        assert result.preset == "100"
        assert result.down_enabled is False
        assert result.reset_enabled is True

    def test_shift(self) -> None:
        node = AfCall(name="shift", args=("C99..C106",), known=True)
        result = af_node_to_token(node)
        assert isinstance(result, Shift)
        assert result.start_bit == "C99"
        assert result.end_bit == "C106"

    def test_forloop(self) -> None:
        node = AfCall(name="for", args=("3",), known=True, kwargs={"oneshot": "0"})
        result = af_node_to_token(node)
        assert isinstance(result, ForLoop)
        assert result.count == "3"
        assert result.oneshot is False

    def test_next(self) -> None:
        node = AfCall(name="next", args=(), known=True)
        result = af_node_to_token(node)
        assert isinstance(result, Next)


class TestCounterRows:
    def test_count_up_reset_layout(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("rise(C73)"), "count_up(CT1,CTD1,preset=100)"),
                ("", _wire_row("C74"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Counter)
        assert afs[0].kind == "count_up"
        assert afs[0].down_enabled is False
        assert afs[0].reset_enabled is True
        assert afs[1] == ""
        assert afs[2] == ""
        assert isinstance(conds[0][0], Contact)
        assert conds[0][0].kind == "rise"
        assert conds[0][0].operand == "C73"
        assert all(c == "" for c in conds[1])
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C74"

    def test_count_up_down_reset_layout(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("rise(C75)"), "count_up(CT2,CTD2,preset=100)"),
                ("", _wire_row("C76"), ".down()"),
                ("", _wire_row("C77"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Counter)
        assert afs[0].kind == "count_up"
        assert afs[0].down_enabled is True
        assert afs[0].reset_enabled is True
        assert afs[1] == ""
        assert afs[2] == ""
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].operand == "C76"
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C77"

    def test_count_down_layout_with_middle_nop(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("rise(C78)"), "count_down(CT3,CTD3,preset=50)"),
                ("", _wire_row("C79"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Counter)
        assert afs[0].kind == "count_down"
        assert afs[0].down_enabled is False
        assert afs[0].reset_enabled is True
        assert afs[1] == "NOP"
        assert afs[2] == ""
        assert all(c == "" for c in conds[0])
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].kind == "rise"
        assert conds[1][0].operand == "C78"
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C79"

    def test_count_down_preserves_explicit_bridge_row(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C77"), "count_down(CT3,CTD3,preset=50)"),
                ("", _wire_row("rise(C78)"), "NOP"),
                ("", _wire_row("C79"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Counter)
        assert afs[0].kind == "count_down"
        assert afs[1] == "NOP"
        assert afs[2] == ""
        assert isinstance(conds[0][0], Contact)
        assert conds[0][0].operand == "C77"
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].kind == "rise"
        assert conds[1][0].operand == "C78"
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C79"

    def test_count_down_accepts_visual_row1_layout(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C77"), ""),
                ("", _wire_row("rise(C78)"), "count_down(CT3,CTD3,preset=50)"),
                ("", _wire_row("C79"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Counter)
        assert afs[0].kind == "count_down"
        assert afs[1] == "NOP"
        assert afs[2] == ""
        assert isinstance(conds[0][0], Contact)
        assert conds[0][0].operand == "C77"
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].kind == "rise"
        assert conds[1][0].operand == "C78"
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C79"

    def test_count_up_requires_reset_pin(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row("rise(C80)"), "count_up(CT4,CTD4,preset=10)")])

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match="requires a .reset\\(\\) pin row"):
            _literal(rung)


class TestShiftRows:
    def test_shift_clock_reset_layout(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C96"), "shift(C99..C106)"),
                ("", _wire_row("C97"), ".clock()"),
                ("", _wire_row("C98"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Shift)
        assert afs[0].start_bit == "C99"
        assert afs[0].end_bit == "C106"
        assert afs[1] == ""
        assert afs[2] == ""
        assert isinstance(conds[0][0], Contact)
        assert conds[0][0].operand == "C96"
        assert isinstance(conds[1][0], Contact)
        assert conds[1][0].operand == "C97"
        assert isinstance(conds[2][0], Contact)
        assert conds[2][0].operand == "C98"

    def test_shift_missing_pins_autofills_blank_rows(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row("C96"), "shift(C99..C106)")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        assert lr == 3
        assert isinstance(afs[0], Shift)
        assert afs[1] == ""
        assert afs[2] == ""
        assert all(c == "" for c in conds[1])
        assert all(c == "" for c in conds[2])

    def test_shift_rejects_non_shift_pin(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C96"), "shift(C99..C106)"),
                ("", _wire_row("C97"), ".down()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match=r"shift\(\) has no \.down\(\) pin"):
            _literal(rung)

    def test_shift_names_a_foreign_pin_as_written(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C96"), "shift(C99..C106)"),
                ("", _wire_row("C97"), ".jump(DS5)"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match=r"shift\(\) has no \.jump\(\) pin\. Its pins are"):
            _literal(rung)

    def test_shift_clock_or_leg_pushes_reset_down(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        leg = _blank()
        leg[0] = "C98"
        clock = _wire_row("C97")
        clock[1] = "T"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C96"), "shift(C99..C106)"),
                ("", clock, ".clock()"),
                ("", leg, ""),
                ("", _wire_row("C95"), ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, _, afs, _ = _literal(rung)
        assert lr == 4
        assert isinstance(afs[0], Shift)
        assert afs[0].pin_rows == (1, 3)

    def test_shift_rejects_pins_out_of_order(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C96"), "shift(C99..C106)"),
                ("", _wire_row("C97"), ".reset()"),
                ("", _wire_row("C98"), ".clock()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(CsvReadError, match="out of order"):
            _literal(rung)


def _or_row(contact: str) -> list[str]:
    """Return a pin row with a ``T`` in column B, where an OR leg in the row below joins it."""
    row = _wire_row(contact)
    row[1] = "T"
    return row


def _leg(contact: str, down: bool = False) -> list[str]:
    row = _blank()
    row[0] = contact
    if down:
        row[1] = "|"
    return row


_REDGE = ("", _or_row("C2"), ".reset()")
_RESET = ("", _wire_row("C2"), ".reset()")
_JUMP = ("", _wire_row("C5"), ".jump(DS2)")
_JOG = ("", _wire_row("C3"), ".jog()")
_BLANK = ("", _blank(), "")


class TestDrumPinLayout:
    """Each Drum pin has a row of its own. An unused pin's row goes below the OR legs above it.

    CLICK v4 lays out a Drum with Reset and Jog as Reset on row 1, a blank Jump on row 2 and
    Jog on row 3. If you add an OR leg to Reset with Insert Row, the rows are Reset 1, leg 2,
    Jump 3 and Jog 4.
    """

    @pytest.mark.parametrize(
        ("rows", "pin_rows"),
        [
            ([_RESET, _JOG], (1, 2, 3)),
            ([_RESET, _BLANK, _JOG], (1, 2, 3)),
            ([_REDGE, ("", _leg("C4"), ""), _JOG], (1, 3, 4)),
            ([_REDGE, ("", _leg("C4"), ""), _BLANK, _JOG], (1, 3, 4)),
            ([_REDGE, ("", _leg("C4", down=True), ""), ("", _leg("C6"), ""), _JOG], (1, 4, 5)),
            ([_RESET, _JUMP], (1, 2, 3)),
            ([_REDGE, ("", _leg("C4"), ""), _JUMP], (1, 3, 4)),
        ],
        ids=[
            "jog_only",
            "jog_only_explicit_blank",
            "reset_leg_jog",
            "reset_leg_blank_jog",
            "reset_two_legs_jog",
            "jump_only",
            "reset_leg_jump",
        ],
    )
    def test_unused_pin_row_follows_legs(
        self, tmp_path: Path, rows: list[tuple[str, list[str], str]], pin_rows: tuple[int, ...]
    ) -> None:
        csv_path = tmp_path / "main.csv"
        main = (
            "R",
            _wire_row("C1"),
            "event_drum(outputs=[C3],events=[C2],pattern=[[1]],current_step=DS1,completion_flag=C1)",
        )
        _write_csv(csv_path, [main, *rows])

        lr, _, afs, _ = _literal(parse_csv_file(csv_path).rungs[0])
        assert isinstance(afs[0], Drum)
        assert afs[0].pin_rows == pin_rows
        assert lr == pin_rows[-1] + 1


class TestForLoopRows:
    def test_multirung_for_and_next_stay_separate(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(
            csv_path,
            [
                ("R", _wire_row("C222"), "for(3)"),
                ("R", _wire_row(), "next()"),
            ],
        )

        program = parse_csv_file(csv_path)
        assert len(program.rungs) == 2

        lr0, _, afs0, _ = _literal(program.rungs[0])
        assert lr0 == 1
        assert isinstance(afs0[0], ForLoop)

        lr1, _, afs1, _ = _literal(program.rungs[1])
        assert lr1 == 1
        assert isinstance(afs1[0], Next)


class TestConvertRungStrict:
    def test_unsupported_af_raises_by_default(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "drum(DS1,DS2)")])

        rung = parse_csv_file(csv_path).rungs[0]
        with pytest.raises(ValueError, match=r"Could not read 'drum\(DS1,DS2\)' as an instruction"):
            _literal(rung)

    def test_unsupported_af_blanked_when_not_strict(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        _write_csv(csv_path, [("R", _wire_row(), "drum(DS1,DS2)")])

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung, strict=False)
        assert lr == 1
        assert afs[0] == ""
        assert isinstance(conds[0][0], Contact)
        assert conds[0][0].operand == "X001"

    def test_unsupported_af_with_pin_row_not_strict(self, tmp_path: Path) -> None:
        csv_path = tmp_path / "main.csv"
        wires = ["-"] * len(CONDITION_COLUMNS)
        _write_csv(
            csv_path,
            [
                ("R", _wire_row(), "drum(DS1,DS2)"),
                ("", wires, ".reset()"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung, strict=False)
        assert lr == 2
        assert afs[0] == ""
        assert afs[1] == ""


class TestHydrateWireContinuations:
    def test_pipe_added_under_T_non_A_column(self) -> None:
        """A T in column B puts a | in the blank cell below it."""
        rows = [
            ["", "T"] + [""] * 29,
            [""] * 31,
            [""] * 31,
        ]
        _hydrate_wire_continuations(rows)
        assert rows[1][1] == "|"
        assert rows[2][1] == ""  # last row never written to

    def test_pipe_propagates_multi_row(self) -> None:
        """A | that hydration adds also puts a | in the blank cell below it."""
        rows = [
            ["", "", "T"] + [""] * 28,
            [""] * 31,
            [""] * 31,
            [""] * 31,
        ]
        _hydrate_wire_continuations(rows)
        assert rows[1][2] == "|"
        assert rows[2][2] == "|"  # continued from the | that hydration added to row 1
        assert rows[3][2] == ""  # last row untouched

    def test_does_not_overwrite_existing_content(self) -> None:
        """Hydration writes a | only into a blank cell."""
        rows = [
            ["", "T"] + [""] * 29,
            ["", "-"] + [""] * 29,
            [""] * 31,
        ]
        _hydrate_wire_continuations(rows)
        assert rows[1][1] == "-"  # preserved, not overwritten

    def test_two_row_rung_is_noop(self) -> None:
        """Hydration changes nothing in a 2-row rung, because it never writes to the last row."""
        rows = [
            ["", "T"] + [""] * 29,
            [""] * 31,
        ]
        _hydrate_wire_continuations(rows)
        assert rows[1][1] == ""  # unchanged — last row, not eligible

    def test_existing_pipe_also_propagates(self) -> None:
        """A | puts a | in the blank cell below it, as a T does."""
        rows = [
            ["", "|"] + [""] * 29,
            [""] * 31,
            [""] * 31,
        ]
        _hydrate_wire_continuations(rows)
        assert rows[1][1] == "|"

    def test_timer_autopad_hydrates_T_wire(self, tmp_path: Path) -> None:
        """Through the whole converter, a T in column B of a timer's row gives a | in the
        padding row below."""
        csv_path = tmp_path / "main.csv"
        row0 = [""] * len(CONDITION_COLUMNS)
        row0[0] = "X001"
        row0[1] = "T"
        for i in range(2, len(CONDITION_COLUMNS)):
            row0[i] = "-"
        _write_csv(
            csv_path,
            [
                ("R", row0, "on_delay(T1,TD1,preset=1000,unit=Tms)"),
                ("", _wire_row("X002"), "out(Y001)"),
            ],
        )

        rung = parse_csv_file(csv_path).rungs[0]
        lr, conds, afs, _ = _literal(rung)
        # Timer auto-pads to 2 rows, plus the coil row = 3 total
        assert lr == 3
        # T in col B (index 1) on row 0 should hydrate | on row 1
        assert conds[0][1] == "T"
        assert conds[1][1] == "|"
