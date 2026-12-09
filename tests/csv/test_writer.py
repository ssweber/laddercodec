"""Tests for laddercodec.csv.writer — Rung → CSV round-trip."""

from __future__ import annotations

import csv
import warnings
from collections.abc import Callable
from pathlib import Path

import pytest

from laddercodec import (
    Box,
    Branch,
    Circuit,
    Coil,
    CompareContact,
    Contact,
    Counter,
    Drum,
    ForLoop,
    Next,
    Rung,
    Shift,
    Tee,
    Timer,
    csv_rows,
    decode,
    lay_out,
    read_csv,
    write_csv,
)
from laddercodec.csv import converter as converter_module
from laddercodec.csv import writer as writer_module
from laddercodec.csv.writer import (
    CsvWriteError,
    _validate_roundtrip,
    decoded_rung_to_rows,
)
from laddercodec.instructions import (
    Copy,
    ModbusRtuTarget,
    RawInstruction,
    Receive,
    Search,
    Send,
    UnknownInstruction,
)

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "ladder_captures" / "golden"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _golden_paths() -> list[Path]:
    """Return all golden .bin files that have a matching .csv."""
    bins = sorted(GOLDEN_DIR.glob("*.bin"))
    return [b for b in bins if b.with_suffix(".csv").exists()]


def _blank_conditions() -> list[object]:
    """Return one all-blank decoded condition row."""
    return [""] * 31


def _contact_row(operand: str) -> list[object]:
    """Return a simple NO-contact row with trailing wires."""
    return [Contact(operand)] + ["-"] * 30


def _edge_row(operand: str) -> list[object]:
    """Return a simple rising-edge contact row with trailing wires."""
    return [Contact(operand, kind="rise")] + ["-"] * 30


def _branch_row(operand: str) -> list[object]:
    """Return a row whose wire branches down at column B.

    Column A holds a NO contact on *operand*, or nothing when *operand* is empty.
    """
    first: object = Contact(operand) if operand else ""
    return [first, "T"] + ["-"] * 29


def _down_row() -> list[object]:
    """Return a row that holds only the vertical wire at column B, carrying it down."""
    return ["", "|"] + [""] * 29


def _wire_row() -> list[object]:
    """Return a row that the vertical at column B feeds, wired through to the output column."""
    return ["", "-"] + ["-"] * 29


def _generic_tall_af_cases() -> list[pytest.ParameterSet]:
    """Return test cases of tall AF instructions with no pins, each with its height in rows."""
    return [
        pytest.param(Copy("DS7", "DS8"), 2, id="copy"),
        pytest.param(Search("DS72", "DS81", "DS71", "DS82", "C81", "=="), 2, id="search"),
        pytest.param(
            Send(
                ModbusRtuTarget("rtu", "cpu2", 5),
                "DS1",
                "DS1",
                1,
                "C1",
                "C2",
                "C3",
                "DS100",
            ),
            3,
            id="send",
        ),
        pytest.param(
            Receive(
                ModbusRtuTarget("rtu", "cpu2", 5),
                "DS1",
                "DS1",
                1,
                "C1",
                "C2",
                "C3",
                "DS100",
            ),
            3,
            id="receive",
        ),
        pytest.param(
            RawInstruction.from_csv_token("raw(X,0x2711,3,0000=)"),
            3,
            id="raw",
        ),
    ]


def _search_continuation_row() -> list[object]:
    """Return a non-blank row to place under a tall instruction's first row.

    It holds a compare contact with a down wire in A, a T in B and a | in C.
    """
    return [Tee(CompareContact("==", "DS300", "1")), "T", "|"] + [""] * 28


def _event_drum() -> Drum:
    """Return a compact event drum that exercises reset/jump/jog pin rows."""
    return Drum(
        kind="event_drum",
        outputs=["Y10", "Y11"],
        events=["C10", "C11"],
        pattern=[[1, 0], [0, 1]],
        current_step="DS10",
        completion_flag="C12",
        jog_enabled=True,
        jump_enabled=True,
        jump_step="DS11",
    )


# ---------------------------------------------------------------------------
# Round-trip: golden.bin → decode → CSV → read_csv → compare
# ---------------------------------------------------------------------------


class TestGoldenRoundTrip:
    """Each decoded golden .bin reads back the same through write_csv and read_csv.

    The test compares each rung's row count, rows and comment.
    """

    @pytest.fixture(params=[p.stem for p in _golden_paths()], ids=lambda s: s)
    def golden_stem(self, request: pytest.FixtureRequest) -> str:
        return request.param

    def test_round_trip(self, golden_stem: str, tmp_path: Path) -> None:
        bin_path = GOLDEN_DIR / f"{golden_stem}.bin"
        data = bin_path.read_bytes()
        out_csv = tmp_path / f"{golden_stem}.csv"

        result = decode(data)
        write_csv(out_csv, result)
        round_tripped = read_csv(out_csv)
        # For a non-retained timer, the CSV holds fewer rows than the binary, because the
        # writer drops the padding row. read_csv adds it back.
        assert [_rows(rung) for rung in round_tripped] == [_rows(rung) for rung in result]


def _rows(rung: Rung) -> tuple[int, list[list[object]], list[object], str | None]:
    """Return the row count, condition rows, AF tokens and comment of *rung*."""
    return (
        rung.logical_rows,
        [list(row) for row in rung.conditions],
        list(rung.instructions),
        rung.comment,
    )


# ---------------------------------------------------------------------------
# Unit tests: decoded_rung_to_rows
# ---------------------------------------------------------------------------


class TestDecodedRungToRows:
    def test_simple_contact_coil(self) -> None:
        """A one-row rung of a contact, wires and a coil writes as one R row."""
        rung = Rung(
            conditions=[[Contact("X001")] + ["-"] * 30],
            instructions=[Coil("Y001")],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 1
        assert rows[0][0] == "R"
        assert rows[0][1] == "X001"
        assert rows[0][2] == "-"
        assert rows[0][32] == "out(Y001)"

    def test_with_comment(self) -> None:
        """Comment produces # rows before data."""
        rung = Rung(
            conditions=[[""] * 31],
            instructions=[""],
            comment_rtf=None,
            comment="Line 1\nLine 2",
        )
        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 3
        assert rows[0][0] == "#"
        assert rows[0][1] == "Line 1"
        assert rows[1][0] == "#"
        assert rows[1][1] == "Line 2"
        assert rows[2][0] == "R"

    def test_timer_non_retained_strips_padding(self) -> None:
        """The writer drops a non-retained timer's trailing blank row."""
        timer = Timer("on_delay", "T1", "TD1", "1000", "Tms", retained=False)
        rung = Rung(
            conditions=[
                [Contact("X001")] + ["-"] * 30,
                [""] * 31,
            ],
            instructions=[timer, ""],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 1
        assert rows[0][32] == "on_delay(T1,TD1,preset=1000,unit=Tms)"

    def test_timer_retained_emits_reset_pin(self) -> None:
        """A retained timer's second row has .reset() in the AF column."""
        timer = Timer("on_delay", "T3", "TD3", "10", "Tm", retained=True)
        rung = Rung(
            conditions=[
                [Contact("X001")] + ["-"] * 30,
                ["-"] * 31,
            ],
            instructions=[timer, ""],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert rows[0][32] == "on_delay(T3,TD3,preset=10,unit=Tm)"
        assert rows[1][0] == ""
        assert rows[1][32] == ".reset()"

    def test_nop(self) -> None:
        """A NOP writes as NOP in the AF column."""
        rung = Rung(
            conditions=[["-"] * 31],
            instructions=["NOP"],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert rows[0][32] == "NOP"

    def test_count_up_reset_collapses_middle_row(self) -> None:
        counter = Counter(
            kind="count_up",
            done="CT1",
            accumulator="CTD1",
            preset="100",
            down_enabled=False,
            reset_enabled=True,
        )
        rung = Rung(
            conditions=[
                [Contact("C73", kind="rise")] + ["-"] * 30,
                [""] * 31,
                [Contact("C74")] + ["-"] * 30,
            ],
            instructions=[counter, "", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert rows[0][32] == "count_up(CT1,CTD1,preset=100)"
        assert rows[1][32] == ".reset()"
        assert rows[1][1] == "C74"

    def test_count_up_down_emits_down_pin(self) -> None:
        counter = Counter(
            kind="count_up",
            done="CT2",
            accumulator="CTD2",
            preset="100",
            down_enabled=True,
            reset_enabled=True,
        )
        rung = Rung(
            conditions=[
                [Contact("C75", kind="rise")] + ["-"] * 30,
                [Contact("C76")] + ["-"] * 30,
                [Contact("C77")] + ["-"] * 30,
            ],
            instructions=[counter, "", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 3
        assert rows[0][32] == "count_up(CT2,CTD2,preset=100)"
        assert rows[1][32] == ".down()"
        assert rows[2][32] == ".reset()"

    def test_count_down_rehydrates_nop_shape(self) -> None:
        counter = Counter(
            kind="count_down",
            done="CT3",
            accumulator="CTD3",
            preset="50",
            down_enabled=False,
            reset_enabled=True,
        )
        rung = Rung(
            conditions=[
                [""] * 31,
                [Contact("C78", kind="rise")] + ["-"] * 30,
                [Contact("C79")] + ["-"] * 30,
            ],
            instructions=[counter, "NOP", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert rows[0][0] == "R"
        assert rows[0][32] == "count_down(CT3,CTD3,preset=50)"
        assert rows[0][1] == "rise(C78)"
        assert rows[1][32] == ".reset()"

    def test_count_down_preserves_populated_top_row(self) -> None:
        counter = Counter(
            kind="count_down",
            done="CT3",
            accumulator="CTD3",
            preset="50",
            down_enabled=False,
            reset_enabled=True,
        )
        rung = Rung(
            conditions=[
                [Contact("C77")] + ["-"] * 30,
                [Contact("C78", kind="rise")] + ["-"] * 30,
                [Contact("C79")] + ["-"] * 30,
            ],
            instructions=[counter, "NOP", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 3
        assert rows[0][32] == ""
        assert rows[0][1] == "C77"
        assert rows[1][32] == "count_down(CT3,CTD3,preset=50)"
        assert rows[1][1] == "rise(C78)"
        assert rows[2][32] == ".reset()"

    def test_count_down_drops_a_dead_wire_top_row(self) -> None:
        """A wire stub that joins nothing is not part of the circuit, so the layout drops it."""
        counter = Counter(
            kind="count_down",
            done="CT3",
            accumulator="CTD3",
            preset="50",
            down_enabled=False,
            reset_enabled=True,
        )
        rung = Rung(
            conditions=[
                [""] * 8 + ["|"] + [""] * 22,
                [Contact("C78", kind="rise")] + ["-"] * 30,
                [Contact("C79")] + ["-"] * 30,
            ],
            instructions=[counter, "NOP", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert rows[0][32] == "count_down(CT3,CTD3,preset=50)"
        assert rows[0][1] == "rise(C78)"
        assert rows[1][32] == ".reset()"
        assert rows[1][1] == "C79"

    def test_count_up_then_retained_timer_emits_both_blocks(self) -> None:
        counter = Counter(
            kind="count_up",
            done="CT5",
            accumulator="CTD5",
            preset="100",
            down_enabled=False,
            reset_enabled=True,
        )
        timer = Timer("on_delay", "T5", "TD5", "10", "Tm", retained=True)
        rung = Rung(
            conditions=[
                _edge_row("C81"),
                _blank_conditions(),
                _contact_row("C82"),
                _contact_row("C83"),
                _contact_row("C84"),
            ],
            instructions=[counter, "", "", timer, ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 4
        assert [row[32] for row in rows] == [
            "count_up(CT5,CTD5,preset=100)",
            ".reset()",
            "on_delay(T5,TD5,preset=10,unit=Tm)",
            ".reset()",
        ]
        assert rows[1][1] == "C82"
        assert rows[3][1] == "C84"

    def test_count_down_then_retained_timer_preserves_bridge_shape(self) -> None:
        counter = Counter(
            kind="count_down",
            done="CT6",
            accumulator="CTD6",
            preset="25",
            down_enabled=False,
            reset_enabled=True,
        )
        timer = Timer("on_delay", "T6", "TD6", "20", "Ts", retained=True)
        rung = Rung(
            conditions=[
                _contact_row("C85"),
                _edge_row("C86"),
                _contact_row("C87"),
                _contact_row("C88"),
                _contact_row("C89"),
            ],
            instructions=[counter, "NOP", "", timer, ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 5
        assert [row[32] for row in rows] == [
            "",
            "count_down(CT6,CTD6,preset=25)",
            ".reset()",
            "on_delay(T6,TD6,preset=20,unit=Ts)",
            ".reset()",
        ]
        assert rows[0][1] == "C85"
        assert rows[1][1] == "rise(C86)"
        assert rows[4][1] == "C89"

    def test_shift_emits_clock_and_reset_pins(self) -> None:
        shift = Shift("C99", "C106")
        rung = Rung(
            conditions=[
                [Contact("C96")] + ["-"] * 30,
                [Contact("C97")] + ["-"] * 30,
                [Contact("C98")] + ["-"] * 30,
            ],
            instructions=[shift, "", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 3
        assert rows[0][32] == "shift(C99..C106)"
        assert rows[1][32] == ".clock()"
        assert rows[2][32] == ".reset()"

    def test_shift_then_timer_preserves_nonblank_timer_continuation(self) -> None:
        shift = Shift("C99", "C106")
        timer = Timer("on_delay", "T7", "TD7", "30", "Tms", retained=False)
        rung = Rung(
            conditions=[
                _contact_row("C90"),
                _contact_row("C91"),
                _contact_row("C92"),
                _contact_row("C93"),
                _contact_row("C94"),
            ],
            instructions=[shift, "", "", timer, ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 5
        assert [row[32] for row in rows] == [
            "shift(C99..C106)",
            ".clock()",
            ".reset()",
            "on_delay(T7,TD7,preset=30,unit=Tms)",
            "",
        ]
        assert rows[4][1] == "C94"

    def test_two_row_shift_is_laid_out_on_three_rows(self) -> None:
        shift = Shift("C99", "C106")
        rung = Rung(
            conditions=[
                [Contact("C96")] + ["-"] * 30,
                [Contact("C97")] + ["-"] * 30,
            ],
            instructions=[shift, ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert [row[32] for row in rows] == ["shift(C99..C106)", ".clock()", ".reset()"]
        assert [row[1] for row in rows] == ["C96", "C97", ""]

    def test_shift_without_a_layout_requires_three_rows(self) -> None:
        """A 2-row shift with no contacts raises CsvWriteError.

        With no contact to lay out, the writer writes the rung as it is stored. The CSV has
        no form for a shift on 2 rows.
        """
        rung = Rung(
            conditions=[_blank_conditions(), _blank_conditions()],
            instructions=[Shift("C99", "C106"), ""],
            comment_rtf=None,
            comment=None,
        )

        with pytest.raises(
            CsvWriteError,
            match="shift on row 1 is 3 rows tall, but the rung has only 2 rows",
        ):
            decoded_rung_to_rows(rung)

    def test_forloop_serializes(self) -> None:
        rung = Rung(
            conditions=[[Contact("C222")] + ["-"] * 30],
            instructions=[ForLoop(count="3", oneshot=False)],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert rows[0][32] == "for(3)"

    def test_next_serializes(self) -> None:
        rung = Rung(
            conditions=[["-"] * 31],
            instructions=[Next()],
            comment_rtf=None,
            comment=None,
        )
        rows = decoded_rung_to_rows(rung)
        assert rows[0][32] == "next()"

    def test_comment_rows_not_padded(self) -> None:
        """A comment row holds only the marker and the text, not 33 columns."""
        rung = Rung(
            conditions=[[""] * 31],
            instructions=[""],
            comment_rtf=None,
            comment="Hello",
        )
        rows = decoded_rung_to_rows(rung)
        comment_row = rows[0]
        assert comment_row == ["#", "Hello"]
        assert len(comment_row) == 2

    def test_unknown_instruction_raises(self) -> None:
        """Unknown instructions cannot be written to CSV."""
        rung = Rung(
            conditions=[[""] * 31],
            instructions=[UnknownInstruction(raw=b"\x00\x01\x02")],
            comment_rtf=None,
            comment=None,
        )
        with pytest.raises(CsvWriteError):
            decoded_rung_to_rows(rung)


class TestGenericTallRoundTrip:
    @pytest.mark.parametrize(("af", "visual_rows"), _generic_tall_af_cases())
    def test_later_tall_block_at_end_roundtrips(
        self,
        tmp_path: Path,
        af: object,
        visual_rows: int,
    ) -> None:
        lead = Coil("Y801")
        rung = Rung(
            conditions=[
                _branch_row("C200"),
                _wire_row(),
                *[_blank_conditions() for _ in range(visual_rows - 1)],
            ],
            instructions=[lead, af, *([""] * (visual_rows - 1))],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert [row[32] for row in rows] == ["out(Y801)", af.to_csv()]

        out_csv = tmp_path / f"later-tall-end-{type(af).__name__}.csv"
        write_csv(out_csv, [rung])
        [round_tripped] = read_csv(out_csv)

        assert round_tripped.logical_rows == rung.logical_rows
        assert round_tripped.conditions == rung.conditions
        assert round_tripped.instructions == rung.instructions

    @pytest.mark.parametrize(("af", "visual_rows"), _generic_tall_af_cases())
    def test_later_tall_block_before_following_af_roundtrips(
        self,
        tmp_path: Path,
        af: object,
        visual_rows: int,
    ) -> None:
        lead = Coil("Y802")
        tail = Coil("Y803")
        rung = Rung(
            conditions=[
                _branch_row("C210"),
                _branch_row(""),
                *[_down_row() for _ in range(visual_rows - 1)],
                _wire_row(),
            ],
            instructions=[lead, af, *([""] * (visual_rows - 1)), tail],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 3
        assert [row[32] for row in rows] == ["out(Y802)", af.to_csv(), "out(Y803)"]

        out_csv = tmp_path / f"later-tall-mid-{type(af).__name__}.csv"
        write_csv(out_csv, [rung])
        [round_tripped] = read_csv(out_csv)

        assert round_tripped.logical_rows == rung.logical_rows
        assert round_tripped.conditions == rung.conditions
        assert round_tripped.instructions == rung.instructions


class TestDehydrateHydrateWires:
    def test_T_wire_pipe_dehydrate_hydrate_roundtrip(self, tmp_path: Path) -> None:
        """The writer drops a padding row with a | under a T, and read_csv restores it."""
        search = Search("DS72", "DS81", "DS71", "DS82", "C81", "==")
        rung = Rung(
            conditions=[_branch_row("C10"), _down_row(), _wire_row()],
            instructions=[search, "", Coil("Y001")],
            comment_rtf=None,
            comment=None,
        )

        # The writer drops the padding row, which holds only blanks and a |.
        rows = decoded_rung_to_rows(rung)
        assert len(rows) == 2
        assert rows[0][2] == "T"  # T preserved in col B

        # read_csv restores the padding row with its | under the T.
        out = tmp_path / "t-wire.csv"
        write_csv(out, [rung])
        [rt] = read_csv(out)

        assert rt == rung

    def test_redundant_verticals_read_as_one_merge(self, tmp_path: Path) -> None:
        """Two verticals joining the same rows are one OR merge, drawn after the last contact."""
        search = Search("DS72", "DS81", "DS71", "DS82", "C81", "==")
        conds_row0 = [Contact("C20")] + ["-"] * 30
        conds_row0[5] = "T"  # col F
        conds_row0[15] = "T"  # col P
        rung = Rung(
            conditions=[
                conds_row0,
                ["", "", "", "", "", "|"] + [""] * 9 + ["|"] + [""] * 15,
                [Contact("C21")] + ["-"] * 30,
            ],
            instructions=[search, "", Coil("Y002")],
            comment_rtf=None,
            comment=None,
        )

        out = tmp_path / "multi-t-wire.csv"
        write_csv(out, [rung])
        [rt] = read_csv(out)

        assert rt.logical_rows == 3
        assert [row[:3] for row in rt.conditions] == [
            (rung.conditions[0][0], "T", "-"),
            (rung.conditions[2][0], "|", ""),
            ("", "-", "-"),
        ]
        assert all(cell not in {"T", "|"} for row in rt.conditions for cell in row[2:])


class TestMultiPinnedRoundTrip:
    def test_count_up_then_retained_timer_roundtrip(self, tmp_path: Path) -> None:
        counter = Counter(
            kind="count_up",
            done="CT8",
            accumulator="CTD8",
            preset="100",
            down_enabled=False,
            reset_enabled=True,
        )
        timer = Timer("on_delay", "T8", "TD8", "10", "Tm", retained=True)
        rung = Rung(
            conditions=[
                _edge_row("C95"),
                _blank_conditions(),
                _contact_row("C96"),
                _contact_row("C97"),
                _contact_row("C98"),
            ],
            instructions=[counter, "", "", timer, ""],
            comment_rtf=None,
            comment=None,
        )

        out_csv = tmp_path / "count-up-timer.csv"
        write_csv(out_csv, [rung])
        # The counter's and the timer's circuits meet only at the rail, so the CSV holds one
        # rung for each.
        counter_rung, timer_rung = read_csv(out_csv)

        assert counter_rung.logical_rows == 3  # Down's row, unused, stays above Reset
        assert counter_rung.instructions == (counter, "", "")
        column_a = [getattr(row[0], "operand", row[0]) for row in counter_rung.conditions]
        assert column_a == ["C95", "", "C96"]
        assert timer_rung.logical_rows == 2
        assert timer_rung.instructions == (timer, "")
        assert [row[0].operand for row in timer_rung.conditions] == ["C97", "C98"]

    def test_shift_then_timer_roundtrip_preserves_blank_timer_row(self, tmp_path: Path) -> None:
        shift = Shift("C120", "C127")
        timer = Timer("on_delay", "T9", "TD9", "50", "Tms", retained=False)
        rung = Rung(
            conditions=[
                _contact_row("C99"),
                _contact_row("C100"),
                _contact_row("C101"),
                _contact_row("C102"),
                _contact_row("C103"),
            ],
            instructions=[shift, "", "", timer, ""],
            comment_rtf=None,
            comment=None,
        )

        out_csv = tmp_path / "shift-timer.csv"
        write_csv(out_csv, [rung])
        [round_tripped] = read_csv(out_csv)

        assert round_tripped.logical_rows == 5
        assert isinstance(round_tripped.instructions[0], Shift)
        assert isinstance(round_tripped.instructions[3], Timer)
        assert round_tripped.instructions[3].retained is False
        assert round_tripped.instructions[4] == ""
        assert isinstance(round_tripped.conditions[4][0], Contact)
        assert round_tripped.conditions[4][0].operand == "C103"


class TestRoundTripValidator:
    def test_accepts_retained_timer(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C300"),
                _contact_row("C301"),
            ],
            instructions=[Timer("on_delay", "T30", "TD30", "10", "Tm", retained=True), ""],
            comment_rtf=None,
            comment=None,
        )

        _validate_roundtrip(rung, decoded_rung_to_rows(rung))

    def test_accepts_count_down_bridge_shape(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C302"),
                _edge_row("C303"),
                _contact_row("C304"),
            ],
            instructions=[
                Counter(
                    kind="count_down",
                    done="CT30",
                    accumulator="CTD30",
                    preset="50",
                    down_enabled=False,
                    reset_enabled=True,
                ),
                "NOP",
                "",
            ],
            comment_rtf=None,
            comment=None,
        )

        _validate_roundtrip(rung, decoded_rung_to_rows(rung))

    def test_accepts_generic_tall_continuation_with_comparison_and_t(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C305"),
                _search_continuation_row(),
            ],
            instructions=[Search("DS72", "DS81", "DS71", "DS82", "C81", "=="), ""],
            comment_rtf=None,
            comment=None,
        )

        _validate_roundtrip(rung, decoded_rung_to_rows(rung))

    def test_accepts_drum_pin_rows(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C306"),
                _contact_row("C307"),
                _contact_row("C308"),
                _contact_row("C309"),
            ],
            instructions=[_event_drum(), "", "", ""],
            comment_rtf=None,
            comment=None,
        )

        _validate_roundtrip(rung, decoded_rung_to_rows(rung))

    def test_raises_on_missing_retained_timer_reset_pin(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C310"),
                _contact_row("C311"),
            ],
            instructions=[Timer("on_delay", "T31", "TD31", "20", "Tm", retained=True), ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        rows[1][32] = ""

        with pytest.raises(CsvWriteError, match=r"AF mismatch at row 1"):
            _validate_roundtrip(rung, rows)

    def test_raises_on_missing_count_down_top_row_contact(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C312"),
                _edge_row("C313"),
                _contact_row("C314"),
            ],
            instructions=[
                Counter(
                    kind="count_down",
                    done="CT31",
                    accumulator="CTD31",
                    preset="75",
                    down_enabled=False,
                    reset_enabled=True,
                ),
                "NOP",
                "",
            ],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        rows[0][1] = ""

        with pytest.raises(CsvWriteError, match=r"condition mismatch at row 1 col A"):
            _validate_roundtrip(rung, rows)

    def test_raises_on_missing_generic_tall_continuation_comparison(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C315"),
                _search_continuation_row(),
            ],
            instructions=[Search("DS90", "DS99", "DS89", "DS100", "C316", "=="), ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        rows[1][1] = ""

        with pytest.raises(CsvWriteError, match=r"condition mismatch at row 2 col A"):
            _validate_roundtrip(rung, rows)

    def test_raises_on_missing_drum_jump_pin(self) -> None:
        rung = Rung(
            conditions=[
                _contact_row("C317"),
                _contact_row("C318"),
                _contact_row("C319"),
                _contact_row("C320"),
            ],
            instructions=[_event_drum(), "", "", ""],
            comment_rtf=None,
            comment=None,
        )

        rows = decoded_rung_to_rows(rung)
        rows[2][32] = ""

        # Without its .jump() label, the jump row reads back as an OR leg of the reset. That
        # leg pushes the jump pin, which is then unused, down a row.
        with pytest.raises(CsvWriteError, match=r"round-trip validation failed"):
            _validate_roundtrip(rung, rows)


class TestOneLayout:
    """``csv_rows`` lays a rung out once when the layout returns it unchanged.

    These tests read every rung back, as the writer reads back a rung whose cells do not
    read back on their own.
    """

    @staticmethod
    def _count_layouts(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
        """Make ``csv_rows`` read every rung back, and count the calls to ``drawn`` from the
        writer and from the read back."""
        _read_back_always(monkeypatch)
        calls = {"writer": 0, "read back": 0}
        for name, module in (("writer", writer_module), ("read back", converter_module)):
            original = module.drawn

            def wrapper(*args: object, _name=name, _original=original, **kwargs: object) -> object:
                calls[_name] += 1
                return _original(*args, **kwargs)

            monkeypatch.setattr(module, "drawn", wrapper)
        return calls

    @staticmethod
    def _retained_timer() -> Rung:
        timer = Timer("on_delay", "T31", "TD31", "20", "Tm", retained=True)
        branch = Branch((Contact("C310"),), (Box(timer, {".reset": Contact("C311")}),))
        (rung,) = lay_out(Circuit(branch, comment="Run the timer"))
        return rung

    def test_a_rung_in_its_layout_is_laid_out_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rung = self._retained_timer()
        expected = csv_rows([rung])
        calls = self._count_layouts(monkeypatch)
        assert csv_rows([rung]) == expected
        assert calls == {"writer": 1, "read back": 0}

    def test_a_rung_that_the_layout_moves_is_read_back_with_a_layout(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The Or leg sits below a blank row, and the layout moves it up.
        rung = Rung(
            conditions=[
                [Contact("X001"), "T", *["-"] * 29],
                ["", "|", *[""] * 29],
                [Contact("X002"), "-", *[""] * 29],
            ],
            instructions=[Coil("Y001"), "", ""],
            comment=None,
        )
        calls = self._count_layouts(monkeypatch)
        rows = csv_rows([rung])
        assert len([row for row in rows if row[0] in ("R", "")]) == 2
        assert calls == {"writer": 1, "read back": 1}

    def test_rows_that_read_back_differently_are_laid_out_and_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rung = self._retained_timer()
        rung_rows = writer_module._rung_rows

        def without_reset(part: Rung) -> list[list[str]]:
            rows = rung_rows(part)
            rows[-1][32] = ""
            return rows

        monkeypatch.setattr(writer_module, "_rung_rows", without_reset)
        calls = self._count_layouts(monkeypatch)
        with pytest.raises(CsvWriteError, match=r"AF mismatch at row 1"):
            csv_rows([rung])
        assert calls == {"writer": 1, "read back": 1}


FIXTURES = GOLDEN_DIR.parent.parent
#: The ladder and coverage golden CSVs, read as ``read_csv(..., unchecked=True)`` reads them.
GOLDEN_CSVS = [
    *sorted(GOLDEN_DIR.glob("*.csv")),
    *sorted((FIXTURES / "coverage" / "golden").glob("*.csv")),
]
#: Decoded rungs: the CLICK v4 captures of rungs as pasted, which are mostly not in CLICK's
#: layout, and of the same rungs after CLICK's check.  The other captures are left out to
#: keep the test short.
DECODED_BINS = sorted(
    [
        *(FIXTURES / "v4_captures").glob("*_pasted.bin"),
        *(FIXTURES / "v4_captures").glob("*_checked.bin"),
    ]
)


def _fixture_rungs(paths: list[Path], read: Callable[[Path], list[Rung]]) -> list[Rung]:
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


def _outcomes(rungs: list[Rung]) -> list[object]:
    """Return, for each rung on its own, its rows, or the error that ``csv_rows`` raises,
    with the warnings that it gives."""
    out: list[object] = []
    for rung in rungs:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                result: object = csv_rows([rung])
            except Exception as exc:  # noqa: BLE001 - the error itself is the outcome
                result = (type(exc).__name__, getattr(exc, "code", None), str(exc))
        out.append((result, [(w.category.__name__, str(w.message)) for w in caught]))
    return out


def _read_back_always(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``csv_rows`` read back the rows of every rung, as it reads back a rung whose
    cells do not read back on their own."""
    monkeypatch.setattr(writer_module, "_cells_read_back", lambda rung: False)


def _unsettled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``csv_rows`` lay out the rows that it reads back for every rung."""
    original = writer_module._drawn

    def drawn_unsettled(rung: Rung, subject: str) -> list[tuple[Rung, bool, bool]]:
        return [(part, exact, False) for part, exact, _ in original(rung, subject)]

    monkeypatch.setattr(writer_module, "_drawn", drawn_unsettled)


@pytest.mark.parametrize("kind", ["golden csv", "decoded bin"])
def test_skipping_the_read_back_layout_changes_no_rows_or_errors(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows read back from a rung that the layout keeps are not laid out again.

    That relies on the layout returning those rows unchanged.  ``csv_rows`` gives the same
    rows, errors and warnings for each fixture rung with the read-back layout and without it.
    Every rung is read back in this test.
    """
    if kind == "golden csv":
        rungs = _fixture_rungs(GOLDEN_CSVS, lambda p: read_csv(p, unchecked=True))
    else:
        rungs = _fixture_rungs(DECODED_BINS, lambda p: decode(p.read_bytes()))
    assert len(rungs) > 100
    _read_back_always(monkeypatch)
    settled = _outcomes(rungs)
    with monkeypatch.context() as patch:
        _unsettled(patch)
        assert _outcomes(rungs) == settled


def test_skipping_the_read_back_layout_changes_no_errors_for_damaged_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rows that lose their last AF cell give the same errors with the read-back layout and
    without it.  Every rung is read back in this test."""
    rungs = _fixture_rungs(GOLDEN_CSVS, lambda p: read_csv(p, unchecked=True))
    _read_back_always(monkeypatch)
    rung_rows = writer_module._rung_rows

    def damaged(part: Rung) -> list[list[str]]:
        rows = rung_rows(part)
        rows[-1][-1] = ""
        return rows

    monkeypatch.setattr(writer_module, "_rung_rows", damaged)
    settled = _outcomes(rungs)
    assert any(isinstance(result, tuple) for result, _ in settled)
    _unsettled(monkeypatch)
    assert _outcomes(rungs) == settled


# ---------------------------------------------------------------------------
# Indexed rung markers (write_csv index=True)
# ---------------------------------------------------------------------------


def _markers(path: Path) -> list[str]:
    """Return the marker column of every data/comment row in a written CSV."""
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        return [row[0] for row in reader if row]


def _simple_rung(operand: str, coil: str) -> Rung:
    """Return a one-row rung of a NO contact on *operand* and a coil on *coil*."""
    return Rung(
        conditions=[[Contact(operand)] + ["-"] * 30],
        instructions=[Coil(coil)],
        comment_rtf=None,
        comment=None,
    )


class TestIndexedMarkers:
    def test_index_true_emits_sequential_rung_markers(self, tmp_path: Path) -> None:
        rungs = [
            _simple_rung("X001", "Y001"),
            _simple_rung("X002", "Y002"),
            _simple_rung("X003", "Y003"),
        ]
        out = tmp_path / "indexed.csv"
        write_csv(out, rungs, index=True)
        assert _markers(out) == ["R1", "R2", "R3"]

    def test_index_false_default_emits_plain_R(self, tmp_path: Path) -> None:
        rungs = [_simple_rung("X001", "Y001"), _simple_rung("X002", "Y002")]
        default_out = tmp_path / "default.csv"
        explicit_out = tmp_path / "explicit.csv"
        write_csv(default_out, rungs)
        write_csv(explicit_out, rungs, index=False)

        assert _markers(default_out) == ["R", "R"]
        assert default_out.read_bytes() == explicit_out.read_bytes()

    def test_index_true_indexes_only_first_row_of_multirow_rung(self, tmp_path: Path) -> None:
        timer = Timer("on_delay", "T3", "TD3", "10", "Tm", retained=True)
        multirow = Rung(
            conditions=[
                [Contact("X001")] + ["-"] * 30,
                ["-"] * 31,
            ],
            instructions=[timer, ""],
            comment_rtf=None,
            comment=None,
        )
        out = tmp_path / "multirow.csv"
        write_csv(out, [multirow, _simple_rung("X002", "Y002")], index=True)
        # The first rung's row is R1, and the marker of its .reset() row stays blank. The
        # second rung's row is R2.
        assert _markers(out) == ["R1", "", "R2"]

    def test_index_true_leaves_comment_rows_untouched(self, tmp_path: Path) -> None:
        commented = Rung(
            conditions=[[Contact("X001")] + ["-"] * 30],
            instructions=[Coil("Y001")],
            comment_rtf=None,
            comment="Line 1\nLine 2",
        )
        out = tmp_path / "comment.csv"
        write_csv(out, [commented], index=True)
        assert _markers(out) == ["#", "#", "R1"]

    def test_index_true_roundtrips_via_read_csv(self, tmp_path: Path) -> None:
        rungs = [
            _simple_rung("X001", "Y001"),
            _simple_rung("X002", "Y002"),
            _simple_rung("X003", "Y003"),
        ]
        indexed = tmp_path / "indexed.csv"
        plain = tmp_path / "plain.csv"
        write_csv(indexed, rungs, index=True)
        write_csv(plain, rungs, index=False)

        from_indexed = read_csv(indexed)
        from_plain = read_csv(plain)

        assert len(from_indexed) == len(from_plain) == 3
        for rt_indexed, rt_plain in zip(from_indexed, from_plain, strict=True):
            assert rt_indexed.logical_rows == rt_plain.logical_rows
            assert rt_indexed.conditions == rt_plain.conditions
            assert rt_indexed.instructions == rt_plain.instructions
            assert rt_indexed.comment == rt_plain.comment


# ---------------------------------------------------------------------------
# Floating rows below pinned-instruction spans
# ---------------------------------------------------------------------------


def _cells(marker: str, cells: dict[int, str], af: str, fill: str = "-") -> list[str]:
    """Return one 33-column CSV data row.

    *cells* maps a condition column's index to its text. Every other condition cell holds
    *fill*.
    """
    return [marker] + [cells.get(i, fill) for i in range(31)] + [af]


def _floating_leg_rows(*span_rows: list[str]) -> list[list[str]]:
    """Return *span_rows* with an OR-leg row added below them.

    The added row has no AF instruction. It holds C1 in column A, and C1 joins the T on the
    row above.
    """
    return [*span_rows, _cells("", {0: "C1"}, "", fill="")]


_FLOATING_CASES = [
    pytest.param(
        _floating_leg_rows(
            _cells("R", {0: "X001"}, "on_delay(T1,TD1,preset=5000,unit=Tms)"),
            _cells("", {0: "rise(C2)", 1: "T"}, ".reset()"),
        ),
        id="timer_retained",
    ),
    pytest.param(
        _floating_leg_rows(
            _cells("R", {0: "X001"}, "count_up(CT1,CTD1,preset=60)"),
            _cells("", {0: "rise(C2)", 1: "T"}, ".reset()"),
        ),
        id="count_up_reset_dehydrated",
    ),
    pytest.param(
        _floating_leg_rows(
            _cells("R", {0: "X001"}, "count_up(CT1,CTD1,preset=60)"),
            _cells("", {0: "X002"}, ".down()"),
            _cells("", {0: "rise(C2)", 1: "T"}, ".reset()"),
        ),
        id="count_up_down_and_reset",
    ),
    pytest.param(
        _floating_leg_rows(
            _cells("R", {0: "X001"}, "count_down(CT3,CTD3,preset=50)"),
            _cells("", {0: "rise(C2)", 1: "T"}, ".reset()"),
        ),
        id="count_down",
    ),
    pytest.param(
        _floating_leg_rows(
            _cells("R", {0: "X001"}, "shift(C99..C106)"),
            _cells("", {0: "X002"}, ".clock()"),
            _cells("", {0: "rise(C2)", 1: "T"}, ".reset()"),
        ),
        id="shift",
    ),
]


class TestFloatingRowBelowPinnedSpan:
    """An OR-leg row below a pinned instruction's rows keeps its place through encode and decode.

    Each case is a CSV with an OR-leg row below the instruction's last pin row. The rows that
    decoded_rung_to_rows writes must equal the CSV rows, both after read_csv and after
    encode and decode. The CSV is already in the writer's form: it has no padding rows for
    unused pins, and the pin rows are next to each other.
    """

    @pytest.mark.parametrize("data_rows", _FLOATING_CASES)
    def test_round_trip_preserves_geometry(
        self, data_rows: list[list[str]], tmp_path: Path
    ) -> None:
        from laddercodec import encode
        from laddercodec.csv import CSV_HEADER

        src = tmp_path / "case.csv"
        with src.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(CSV_HEADER)
            writer.writerows(data_rows)

        rungs = read_csv(src)
        assert len(rungs) == 1

        # The writer writes back exactly the hand-written rows.
        assert decoded_rung_to_rows(rungs[0]) == data_rows

        # After encode and decode, the writer writes the same rows.
        decoded = decode(encode(rungs))
        assert decoded_rung_to_rows(decoded[0]) == data_rows
