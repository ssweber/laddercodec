"""Test a box whose pins tee off its main input wire after contacts they share with it.

A CLICK pin starts at the rail with contacts of its own, or it tees off the box's main input
wire after contacts that it shares with the main input.  CLICK keeps and runs such a box.
All pins of one box start from the same place.  CLICK's syntax check refuses a box with
one pin from the rail and one teed off its main input with C000A ("All inputs of the box
instruction must originate from the same branch").  It redraws a tee off a bare wire, with
no contact before the tee, as pins from the rail.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from laddercodec import (
    Box,
    Branch,
    Circuit,
    Code,
    Contact,
    Counter,
    Drum,
    FieldError,
    LayoutError,
    Parallel,
    Program,
    Series,
    Tee,
    Timer,
    check,
    circuits,
    decode,
    encode,
    lay_out,
    read_csv,
    steps,
    write_csv,
)
from laddercodec.csv.contract import CSV_HEADER

COUNTER = "count_up(CT1,CTD1,preset=5)"
DRUM = (
    "event_drum(outputs=[C30],events=[C31],pattern=[[1]],current_step=DS10,completion_flag=C32)"
)


def _row(marker: str, *cells: str, af: str) -> str:
    """Return a CSV row with *cells* from column A, wires to AE, and *af* in AF."""
    padded = [*cells, *["-"] * (31 - len(cells))]
    return ",".join([marker, *padded, f'"{af}"' if "," in af else af])


def _csv(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "main.csv"
    path.write_text("\n".join([",".join(CSV_HEADER), *rows]) + "\n", encoding="utf-8")
    return path


def _c(name: str) -> Contact:
    return Contact(name)


def _counter() -> Counter:
    return Counter("count_up", "CT1", "CTD1", "5", down_enabled=True)


#: The circuit of the rung in ``TEE_ROWS``: C1 and C2 feed the count input through C3, the
#: Down input through C5, and the Reset input through C6.
TEE = Circuit(
    Branch(
        (_c("C1"), _c("C2")),
        (Box(_counter(), {".down": _c("C5"), ".reset": _c("C6")}, enable=_c("C3")),),
    )
)

TEE_ROWS = (
    _row("R", "C1", "C2", "T", "C3", af=COUNTER),
    _row("", "", "", "T:C5", af=".down()"),
    _row("", "", "", "C6", af=".reset()"),
)


def test_read_csv_lays_out_a_tee_as_the_tee(tmp_path: Path) -> None:
    """The tee comes back as a tee.  C3 moves onto the tee's column, as each contact after
    a branch does."""
    (rung,) = read_csv(_csv(tmp_path, *TEE_ROWS))
    assert check(rung) == []
    rows = [list(row[:4]) for row in rung.conditions]
    assert rows == [
        [_c("C1"), _c("C2"), Tee(_c("C3")), "-"],
        ["", "", Tee(_c("C5")), "-"],
        ["", "", _c("C6"), "-"],
    ]
    assert circuits(rung) == [TEE]
    assert lay_out(TEE) == [rung]


def test_write_csv_keeps_a_tee(tmp_path: Path) -> None:
    (rung,) = lay_out(TEE)
    path = tmp_path / "out.csv"
    write_csv(path, [rung])
    assert read_csv(path) == [rung]
    [decoded] = decode(encode(rung))
    assert circuits(decoded) == [TEE]


def test_a_tee_with_no_contact_of_the_main_input_after_it(tmp_path: Path) -> None:
    """The count input runs on as a wire after C1, and both pins tee off it."""
    rows = (
        _row("R", "C1", "T", af=COUNTER),
        _row("", "", "T:C5", af=".down()"),
        _row("", "", "C6", af=".reset()"),
    )
    (rung,) = read_csv(_csv(tmp_path, *rows))
    assert check(rung) == []
    want = Circuit(
        Branch(
            (_c("C1"),),
            (Box(_counter(), {".down": _c("C5"), ".reset": _c("C6")}, enable=Series(())),),
        )
    )
    assert circuits(rung) == [want]
    assert lay_out(want) == [rung]


def test_a_drum_whose_reset_and_jog_tee_off(tmp_path: Path) -> None:
    rows = (
        _row("R", "C1", "T", af=DRUM),
        _row("", "", "T:C5", af=".reset()"),
        _row("", "", "C6", af=".jog()"),
    )
    (rung,) = read_csv(_csv(tmp_path, *rows))
    assert check(rung) == []
    (circuit,) = circuits(rung)
    (box,) = circuit.branch.outputs
    assert isinstance(box, Box) and isinstance(box.instruction, Drum)
    assert (circuit.branch.conditions, box.enable) == ((_c("C1"),), Series(()))
    assert box.pins == ((".reset", _c("C5")), (".jog", _c("C6")))


def test_a_tee_off_a_bare_wire_is_pins_from_the_rail(tmp_path: Path) -> None:
    """CLICK's syntax check redraws a tee with no contact before it as pins from the rail."""
    rows = (
        _row("R", "-", "T", "C3", af=COUNTER),
        _row("", "", "T:C5", af=".down()"),
        _row("", "", "C6", af=".reset()"),
    )
    (rung,) = read_csv(_csv(tmp_path, *rows))
    assert check(rung) == []
    assert [row[0] for row in rung.conditions] == [_c("C3"), _c("C5"), _c("C6")]
    box = Box(_counter(), {".down": _c("C5"), ".reset": _c("C6")})
    assert circuits(rung) == [Circuit(Branch((_c("C3"),), (box,)))]


def test_lay_out_draws_a_tee_at_the_rail_as_pins_from_the_rail() -> None:
    """With no condition before the box, the pins start at the rail."""
    pins = {".down": _c("C5"), ".reset": _c("C6")}
    teed = Circuit(Branch((), (Box(_counter(), pins, enable=_c("C3")),)))
    plain = Circuit(Branch((_c("C3"),), (Box(_counter(), pins),)))
    assert lay_out(teed) == lay_out(plain)
    assert circuits(lay_out(teed)[0]) == [plain]


def test_a_tee_whose_main_input_and_pins_have_or_legs() -> None:
    circuit = Circuit(
        Branch(
            (Parallel((_c("C1"), _c("C2"))),),
            (
                Box(
                    _counter(),
                    {".down": Parallel((_c("C5"), _c("C7"))), ".reset": _c("C6")},
                    enable=Parallel((_c("C3"), _c("C4"))),
                ),
            ),
        )
    )
    (rung,) = lay_out(circuit)
    assert check(rung) == []
    assert circuits(rung) == [circuit]


def test_a_box_with_enable_needs_a_pin_term() -> None:
    with pytest.raises(FieldError) as caught:
        Box(_counter(), enable=_c("C3"))
    assert caught.value.code is Code.INVALID_CIRCUIT
    with pytest.raises(FieldError):
        Box(_counter(), {".reset": _c("C6")}, enable="C3")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("rows", "captured"),
    [
        pytest.param(
            (
                _row("R", "C1", "C2", "T", "C3", af=COUNTER),
                _row("", "", "", "C5", af=".down()"),
                _row("", "C6", af=".reset()"),
            ),
            True,
            id="counter-tee-and-rail",
        ),
        pytest.param(
            (
                _row("R", "C1", "T", "C2", "T", "C3", af=COUNTER),
                _row("", "", "|", "", "C5", af=".down()"),
                _row("", "", "C6", af=".reset()"),
            ),
            False,
            id="counter-two-tees",
        ),
        pytest.param(
            (
                _row("R", "C1", "T", af=DRUM),
                _row("", "", "C5", af=".reset()"),
                _row("", "C6", af=".jog()"),
            ),
            False,
            id="drum-tee-and-rail",
        ),
    ],
)
def test_pins_that_start_from_different_places_are_c000a(
    tmp_path: Path, rows: tuple[str, ...], captured: bool
) -> None:
    path = _csv(tmp_path, *rows)
    (rung,) = read_csv(path)
    assert rung == read_csv(path, as_written=True)[0]  # kept as drawn
    (finding,) = check(rung)
    assert (finding.code, finding.click_id, finding.captured) == (
        Code.INPUTS_FROM_DIFFERENT_BRANCHES,
        "C000A",
        captured,
    )
    assert (finding.row, finding.column) == (0, 31)
    with pytest.raises(LayoutError) as caught:
        circuits(rung)
    assert (caught.value.code, caught.value.click_id) == (
        Code.INPUTS_FROM_DIFFERENT_BRANCHES,
        "C000A",
    )


def test_a_box_on_the_tee_net_below_the_pins_is_not_a_tee(tmp_path: Path) -> None:
    """No capture shows CLICK's check on a box that hangs off the net that the pins tee off.
    ``check()`` reports the pins as before, and the rung stays as drawn."""
    rows = (
        _row("R", "C1", "T", "C3", af=COUNTER),
        _row("", "", "T:C5", af=".down()"),
        _row("", "", "T:C6", af=".reset()"),
        _row("", "", "C7", af="out(Y001)"),
    )
    path = _csv(tmp_path, *rows)
    (rung,) = read_csv(path)
    assert rung == read_csv(path, as_written=True)[0]
    assert [f.code for f in check(rung)] == [Code.INPUT_SHARES_ENABLE] * 2


def test_steps_names_a_tee_as_an_unmeasured_pin_shape() -> None:
    (rung,) = lay_out(TEE)
    count = steps(Program("Main Program", 1, [rung]))
    assert "pin shapes" in count.unmeasured


def test_a_timer_reset_teed_off_with_no_contact_of_its_own_is_still_c0205(
    tmp_path: Path,
) -> None:
    rows = (
        _row("R", "C1", "T", "C3", af="on_delay(T1,TD1,preset=1,unit=Tms)"),
        _row("", "", "-", af=".reset()"),
    )
    (rung,) = read_csv(_csv(tmp_path, *rows))
    assert isinstance(rung.instructions[0], Timer)
    (finding,) = check(rung)
    assert (finding.code, finding.click_id) == (Code.INPUT_WITHOUT_CONTACT, "C0205")
