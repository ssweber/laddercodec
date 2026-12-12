"""``circuits()`` reads back the circuit that ``lay_out()`` draws, and reads a CSV rung as written.

The round trip runs on random circuits from hypothesis.  Each circuit is in the form that
``circuits()`` returns: no ``Series`` directly inside a ``Series`` or among a ``Branch``'s
conditions, no ``Parallel`` directly inside a ``Parallel``, no ``Series`` of one term, no
inner ``Branch`` that would join the ``Branch`` around it, and the default ``pin_rows``.
The other tests read the CSV shapes that a CLICK keeps and that ``circuits()`` must read,
and the rungs that ``read_csv(..., as_written=True)`` returns.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from laddercodec import (
    Box,
    Branch,
    Circuit,
    Code,
    Coil,
    CompareContact,
    Contact,
    Copy,
    Counter,
    CsvReadError,
    Drum,
    EncodeError,
    LayoutError,
    Parallel,
    Rung,
    Series,
    Shift,
    Term,
    Timer,
    check,
    circuits,
    decode,
    encode,
    lay_out,
    read_bundle,
    read_csv,
)
from laddercodec.csv.contract import CSV_HEADER
from tests.tee_grids import flattened, tee_rung, terms_of

# ---------------------------------------------------------------------------
# Random circuits
# ---------------------------------------------------------------------------

CONTACTS = st.sampled_from(
    [
        Contact("X001"),
        Contact("X002", kind="nc"),
        Contact("C1"),
        Contact("C2", kind="rise"),
        Contact("C3", kind="fall"),
        CompareContact(op="==", left="DS1", right="5"),
        CompareContact(op=">", left="DS2", right="DS3"),
    ]
)


def _parallel(legs: st.SearchStrategy[object]) -> st.SearchStrategy[Parallel]:
    return st.lists(legs, min_size=2, max_size=3).map(Parallel)


def _series(terms: st.SearchStrategy[object]) -> st.SearchStrategy[Series]:
    return st.lists(terms, min_size=2, max_size=3).map(Series)


#: A term that may stand in series: a contact, or a Parallel whose legs are contacts and
#: Series of these terms.
SERIAL_TERMS = st.recursive(
    CONTACTS, lambda inner: _parallel(st.one_of(CONTACTS, _series(inner))), max_leaves=8
)
#: A term that feeds a pin: a contact, a Parallel or a Series of those.
PIN_TERMS = st.one_of(SERIAL_TERMS, _series(SERIAL_TERMS))


@st.composite
def _boxes(draw: st.DrawFn) -> Box:
    kind = draw(
        st.sampled_from(
            ["coil", "nop", "copy", "timer", "retained", "counter", "count_down", "drum", "shift"]
        )
    )
    pin = st.one_of(st.none(), PIN_TERMS)
    if kind == "coil":
        return Box(Coil(draw(st.sampled_from(["Y001", "Y002", "C10"]))))
    if kind == "nop":
        return Box("NOP")
    if kind == "copy":
        return Box(Copy("DS1", "DS2"))
    if kind == "timer":
        return Box(Timer("on_delay", "T1", "TD1", "100", "Tms"))
    if kind == "retained":
        timer = Timer("on_delay", "T2", "TD2", "100", "Tms", retained=True)
        return Box(timer, _used({".reset": draw(pin)}))
    if kind == "counter":
        down = draw(st.booleans())
        counter = Counter("count_up", "CT1", "CTD1", "10", down_enabled=down)
        pins = {".reset": draw(pin)}
        if down:
            pins[".down"] = draw(pin)
        return Box(counter, _used(pins))
    if kind == "count_down":
        # count_down's main input is on box row 1, under the unused Up row.
        return Box(Counter("count_down", "CT2", "CTD2", "10"), _used({".reset": draw(pin)}))
    if kind == "drum":
        jump, jog = draw(st.booleans()), draw(st.booleans())
        drum = Drum(
            "event_drum",
            outputs=("C30",),
            events=("C31",),
            pattern=((1,),),
            current_step="DS10",
            completion_flag="C32",
            jump_enabled=jump,
            jump_step="DS11" if jump else "",
            jog_enabled=jog,
        )
        pins = {".reset": draw(pin)}
        if jump:
            pins[".jump"] = draw(pin)
        if jog:
            pins[".jog"] = draw(pin)
        return Box(drum, _used(pins))
    shift = Shift("C20", "C27")
    return Box(shift, _used({".clock": draw(pin), ".reset": draw(pin)}))


def _used(pins: dict[str, object]) -> dict[str, object]:
    """Return *pins* without the pins that have no term.  Such a pin is drawn blank."""
    return {name: term for name, term in pins.items() if term is not None}


@st.composite
def _branches(draw: st.DrawFn, depth: int, *, top: bool = False) -> Branch:
    """Draw a branch whose conditions and outputs read back as drawn.

    An inner branch has a condition, or it would join the branch around it.  A branch
    whose only output is a branch would join it too, so a lone output is a box.  At the
    top, a branch with no conditions has one output, or CLICK would split it.
    """
    conditions = draw(st.lists(SERIAL_TERMS, min_size=0 if top else 1, max_size=3))
    if top and not conditions:
        return Branch((), (draw(_boxes()),))
    inner = _branches(depth - 1) if depth > 0 else _boxes()
    outputs = draw(
        st.one_of(st.tuples(_boxes()), st.lists(st.one_of(_boxes(), inner), min_size=2, max_size=3))
    )
    return Branch(conditions, outputs)


CIRCUITS = st.builds(
    Circuit, _branches(2, top=True), st.sampled_from([None, "Start the pump", "a\nb"])
)


def _drawn(circuit: Circuit) -> list[Rung]:
    """Return ``lay_out(circuit)``, or reject the example when CLICK can't hold it."""
    try:
        return lay_out(circuit)
    except LayoutError:
        assume(False)
        raise


RUNS = settings(
    max_examples=300,
    deadline=None,
    database=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)


@RUNS
@given(CIRCUITS)
def test_circuits_reads_back_what_lay_out_draws(circuit: Circuit) -> None:
    (rung,) = _drawn(circuit)
    assert circuits(rung) == [circuit]


#: The contacts before a tee, a pinned box with a pin term, and the main input's term
#: after the tee: a wire, or a term as a pin's.
TEES = st.tuples(
    st.lists(SERIAL_TERMS, min_size=1, max_size=3).map(tuple),
    _boxes().filter(lambda b: bool(b.pins)),
    st.one_of(st.just(Series(())), PIN_TERMS),
)

#: The findings that a box whose pins tee off its main input must not get.
_TEE_FINDINGS = {
    Code.INPUT_SHARES_ENABLE,
    Code.INPUTS_SHARE_CONTACTS,
    Code.INPUTS_FROM_DIFFERENT_BRANCHES,
    Code.INPUT_WITHOUT_CONTACT,
}


@RUNS
@given(TEES)
def test_circuits_reads_pins_that_tee_off_the_main_input_as_pins_from_the_rail(
    tee: tuple[tuple[Term, ...], Box, Term],
) -> None:
    """``check()`` accepts the tee.  ``circuits()`` reads it, drawn or decoded, as pins from
    the rail that each hold a copy of the contacts before the tee.  ``lay_out()`` draws that
    circuit, and ``circuits()`` reads it back."""
    conditions, box, after = tee
    try:
        rung = tee_rung(conditions, box, after)
    except LayoutError:
        assume(False)
        raise
    assume(len(rung.conditions) <= 32)
    assert not [f for f in check(rung) if f.code in _TEE_FINDINGS]
    want = Circuit(
        Branch((*conditions, *terms_of(after)), (flattened(conditions, box, after),))
    )
    assert circuits(rung) == [want]
    assert circuits(decode(encode(rung))[0]) == [want]
    (drawn,) = _drawn(want)
    assert circuits(drawn) == [want]


@RUNS
@given(st.lists(_branches(1), min_size=2, max_size=3), st.sampled_from([None, "Pump"]))
def test_circuits_reads_back_each_rung_of_a_split(branches: list[Branch], comment: str) -> None:
    """Outputs that meet only at the rail are one CLICK rung each, with the comment on the
    first."""
    rungs = _drawn(Circuit(Branch((), tuple(branches)), comment))
    want = [Circuit(b, comment if i == 0 else None) for i, b in enumerate(branches)]
    assert [c for rung in rungs for c in circuits(rung)] == want


@RUNS
@given(CIRCUITS)
def test_circuits_reads_a_decoded_rung(circuit: Circuit) -> None:
    (rung,) = _drawn(circuit)
    try:
        binary = encode(rung)
    except EncodeError:
        assume(False)  # such as a rung of two NOPs, which encode() refuses
        raise
    assert circuits(decode(binary)[0]) == [circuit]


# ---------------------------------------------------------------------------
# Shapes
# ---------------------------------------------------------------------------


def _csv(tmp_path: Path, *rows: str, name: str = "main.csv") -> Path:
    path = tmp_path / name
    path.write_text("\n".join([",".join(CSV_HEADER), *rows]) + "\n", encoding="utf-8")
    return path


def _row(marker: str, *cells: str, af: str) -> str:
    """Return a CSV row with *cells* from column A, wires to AE, and *af* in AF."""
    padded = [*cells, *["-"] * (31 - len(cells))]
    return ",".join([marker, *padded, f'"{af}"' if "," in af else af])


TIMER = "on_delay(T1,TD1,preset=1,unit=Tms)"


def test_circuits_reads_a_nop_behind_a_contact_in_a_rung_that_splits(tmp_path: Path) -> None:
    """CLICK keeps a NOP behind a contact.  ``circuits()`` splits the rung at the rail as
    it splits any other rung, though ``read_csv`` keeps it as written."""
    path = _csv(
        tmp_path,
        _row("R", "-", "X001", af=TIMER),
        _row("", "X002", "T", af="NOP"),
        _row("", "X003", af="out(Y001)"),
    )
    (rung,) = read_csv(path)
    timer = Timer("on_delay", "T1", "TD1", "1", "Tms")
    assert circuits(rung) == [
        Circuit(Branch((Contact("X001"),), (Box(timer),))),
        Circuit(
            Branch(
                (Parallel((Contact("X002"), Contact("X003"))),),
                (Box("NOP"), Box(Coil("Y001"))),
            )
        ),
    ]
    with pytest.raises(LayoutError) as caught:
        lay_out(Circuit(Branch((), tuple(c.branch for c in circuits(rung)))))
    assert caught.value.code is Code.LAYOUT_NOP_SPLIT


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(
            [
                _row("R", "X001", af=TIMER),
                _row("", "X002", af="out(Y001)"),
                ",T" + "," * 30 + ",.reset()",
            ],
            id="coil-then-reset",
        ),
        pytest.param(
            [
                _row("R", "X001", af=TIMER),
                _row("", "", "T:X002", af="out(Y001)"),
                _row("", "X003", af=".reset()"),
                _row("", "T:X004", "T:X005", af="out(Y002)"),
            ],
            id="coil-between-box-and-reset",
        ),
    ],
)
@pytest.mark.parametrize("as_written", [False, True])
def test_a_pin_row_that_no_box_takes_raises(
    tmp_path: Path, rows: list[str], as_written: bool
) -> None:
    """A pin row under a coil belongs to no box.  Every reader raises for it."""
    path = _csv(tmp_path, *rows)
    with pytest.raises(CsvReadError, match=r"out\(\) has no pins, so the \.reset\(\) row"):
        read_csv(path, as_written=as_written)
    (tmp_path / "bundle").mkdir()
    _csv(tmp_path / "bundle", *rows)
    with pytest.raises(CsvReadError, match=r"out\(\) has no pins"):
        read_bundle(tmp_path / "bundle", as_written=as_written)


def test_circuits_raises_for_a_bridge(tmp_path: Path) -> None:
    path = _csv(
        tmp_path,
        _row("R", "X001", "T", "X003", "T", af="out(Y001)"),
        ",," + "X005,|,|" + "," * 27 + ",",
        ",X002,-,X004" + "," * 28 + ",",
    )
    (rung,) = read_csv(path)
    with pytest.raises(LayoutError) as caught:
        circuits(rung)
    assert caught.value.code is Code.NOT_SERIES_PARALLEL


@pytest.mark.parametrize(
    ("beside", "code", "click_id"),
    [
        pytest.param(Contact("X001"), Code.SHORTED_CONTACT, "C0002", id="one-contact"),
        pytest.param(
            Series((Contact("X001"), Contact("X002"))),
            Code.NOT_SERIES_PARALLEL,
            "C0001",
            id="contacts-in-series",
        ),
    ],
)
def test_circuits_raises_for_a_wire_only_or_leg(beside: object, code: Code, click_id: str) -> None:
    """``lay_out()`` draws a wire-only Or leg, and the wire joins the nets on both sides of
    the leg beside it.  Beside one contact, the circuit can't hold that contact.  Beside
    contacts in series, the circuit is not series-parallel."""
    leg = Parallel((beside, Series(())))  # type: ignore[arg-type]
    (rung,) = lay_out(Circuit(Branch((leg, Contact("X009")), (Box(Coil("Y001")),))))
    with pytest.raises(LayoutError) as caught:
        circuits(rung)
    assert (caught.value.code, caught.value.click_id) == (code, click_id)


def test_circuits_of_a_rung_with_no_circuit_is_empty() -> None:
    blank = Rung([[""] * 31], [""], "Only a comment")
    assert circuits(blank) == []


@pytest.mark.parametrize(
    "box",
    [
        Box(Counter("count_down", "CT2", "CTD2", "10"), {".reset": Contact("X002")}),
        Box(
            Drum(
                "event_drum",
                outputs=("C30",),
                events=("C31",),
                pattern=((1,),),
                current_step="DS10",
                completion_flag="C32",
                jump_enabled=True,
                jump_step="DS11",
                jog_enabled=True,
            ),
            {
                ".reset": Parallel((Contact("X002"), Contact("X003"))),
                ".jump": Contact("X004"),
                ".jog": Series((Contact("X005"), Contact("X006"))),
            },
        ),
    ],
    ids=["count_down", "drum"],
)
def test_circuits_reads_back_a_box_with_a_lead_row_or_three_pins(box: Box) -> None:
    """count_down's main input is under a lead row, and a drum has three pins."""
    circuit = Circuit(Branch((Contact("X001"),), (box,)))
    (rung,) = lay_out(circuit)
    assert circuits(rung) == [circuit]


def test_circuits_flattens_a_series_among_the_conditions() -> None:
    """The grid draws a ``Series`` among the conditions as its contacts in a row."""
    series = Series((Contact("X001"), Contact("X002")))
    (rung,) = lay_out(Circuit(Branch((series,), (Box(Coil("Y001")),))))
    flat = Branch((Contact("X001"), Contact("X002")), (Box(Coil("Y001")),))
    assert circuits(rung) == [Circuit(flat)]


@pytest.mark.parametrize("token", ["garbage", 5, Contact("X002")])
def test_circuits_raises_for_an_output_that_is_not_an_instruction(token: object) -> None:
    """A ``Rung`` built by hand can hold any object as an output.  A ``Box`` can't."""
    rung = Rung([[Contact("X001"), *["-"] * 30]], [token], None)  # type: ignore[list-item]
    with pytest.raises(LayoutError) as caught:
        circuits(rung)
    assert caught.value.code is Code.INVALID_CIRCUIT


# ---------------------------------------------------------------------------
# read_csv(..., as_written=True)
# ---------------------------------------------------------------------------


def test_as_written_returns_each_csv_rung_as_drawn(tmp_path: Path) -> None:
    """Without ``as_written``, CLICK's split makes two rungs.  With it, the CSV rung comes
    back as one rung, as drawn, and ``circuits()`` splits it."""
    rows = [
        "#,Two outputs",
        _row("R", "X001", af=TIMER),
        _row("", "X002", af=".reset()"),
        _row("", "X003", af="out(Y001)"),
    ]
    path = _csv(tmp_path, *rows)
    laid_out = read_csv(path)
    (drawn,) = read_csv(path, as_written=True)
    assert len(laid_out) == 2
    assert drawn.comment == "Two outputs"
    assert len(drawn.conditions) == 3
    assert drawn.instructions[1:] == ("", Coil("Y001"))
    assert drawn.instructions[0].pin_rows == (1,)
    assert circuits(drawn) == [c for rung in laid_out for c in circuits(rung)]


def test_as_written_pads_a_tall_box_and_keeps_a_rung_that_check_reports(
    tmp_path: Path,
) -> None:
    rows = [_row("R", "X001", af="copy(DS1,DS2)")]
    (drawn,) = read_csv(_csv(tmp_path, *rows), as_written=True)
    assert drawn.instructions == (Copy("DS1", "DS2"), "")

    bridge = [
        _row("R", "X001", "T", "X003", "T", af="out(Y001)"),
        ",," + "X005,|,|" + "," * 27 + ",",
        ",X002,-,X004" + "," * 28 + ",",
    ]
    path = _csv(tmp_path, *bridge, name="bridge.csv")
    assert read_csv(path, as_written=True) == read_csv(path)


def test_as_written_reads_a_rung_taller_than_click_holds(tmp_path: Path) -> None:
    """``read_csv`` checks the height only of the rungs that it lays out."""
    rows = [_row("R" if n == 0 else "", f"C{n + 1}", af=f"out(C{n + 101})") for n in range(33)]
    path = _csv(tmp_path, *rows)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        (drawn,) = read_csv(path, as_written=True)
    assert len(drawn.conditions) == 33
    assert len(read_csv(path)) == 33
