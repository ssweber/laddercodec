"""The public circuit types refuse bad parts, and ``lay_out`` draws what CLICK holds."""

from __future__ import annotations

import random

import pytest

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
    FieldError,
    LayoutError,
    Parallel,
    Reason,
    Rung,
    Series,
    Tee,
    Term,
    Timer,
    check,
    csv_rows,
    decode,
    encode,
    lay_out,
)
from laddercodec._layout import canonical
from laddercodec.csv.writer import _same_grid

C = Contact
X1, X2, X3 = C("X001"), C("X002"), C("X003")
Y1, Y2 = Coil("Y001"), Coil("Y002")
RETAINED = Timer("on_delay", "T1", "TD1", "100", "Tms", retained=True)
PLAIN_TIMER = Timer("on_delay", "T1", "TD1", "100", "Tms")


def _refusal(build: object, field: str, words: str) -> FieldError:
    """Return the refusal that calling *build* raises, after checking its field and code."""
    assert callable(build)
    with pytest.raises(FieldError) as caught:
        build()
    error = caught.value
    assert error.code is Code.INVALID_CIRCUIT
    assert error.field == field
    assert words in str(error)
    return error


def _rows(rungs: list[Rung]) -> list[list[str]]:
    """Return each CSV row as its marker, the cells up to the last that holds something, and AF.

    A comment row is returned as it is.
    """
    out = []
    for row in csv_rows(rungs):
        if row[0] == "#":
            out.append(row)
            continue
        cells = row[1:-1]
        while cells and not cells[-1]:
            cells.pop()
        out.append([row[0], *cells, "|", row[-1]])
    return out


def _wire(start: int) -> list[str]:
    """Return the cells from column *start* to AE, all wire."""
    return ["-"] * (31 - start)


# ---------------------------------------------------------------------------
# Refusals at construction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("legs", [(), (X1,)])
def test_parallel_needs_two_legs(legs: tuple[object, ...]) -> None:
    error = _refusal(lambda: Parallel(legs), "Parallel.legs", "A Parallel needs two or more legs")
    assert error.reason is Reason.FORM


@pytest.mark.parametrize(
    ("build", "field"),
    [
        (lambda: Series((X1, Series(()))), "Series.terms[1]"),
        (lambda: Branch((Series(()),), (Box(Y1),)), "Branch.conditions[0]"),
        (lambda: Box(RETAINED, {".reset": Series(())}), "Box.pins[0]"),
    ],
)
def test_empty_series_is_only_an_or_leg(build: object, field: str) -> None:
    _refusal(build, field, "Use one only as a leg of a Parallel")


def test_empty_series_is_an_or_leg() -> None:
    assert Parallel((X1, Series(()))).legs == (X1, Series(()))


@pytest.mark.parametrize("wires", [2, 3])
def test_parallel_needs_a_leg_that_is_not_a_wire(wires: int) -> None:
    error = _refusal(
        lambda: Parallel((Series(()),) * wires),
        "Parallel.legs",
        "A Parallel needs at least one leg that is not a wire",
    )
    assert error.reason is Reason.FORM


@pytest.mark.parametrize(
    ("build", "field"),
    [
        (lambda: Series((X1, Y1)), "Series.terms[1]"),
        (lambda: Parallel((Tee(X1), X2)), "Parallel.legs[0]"),
        (lambda: Branch(("X001",), (Box(Y1),)), "Branch.conditions[0]"),
        (lambda: Box(RETAINED, {".reset": "X002"}), "Box.pins[0]"),
    ],
)
def test_a_leaf_is_a_contact(build: object, field: str) -> None:
    _refusal(build, field, "is not a contact or a circuit")


@pytest.mark.parametrize("instruction", [X1, "nop", None])
def test_box_holds_an_af_instruction_or_nop(instruction: object) -> None:
    _refusal(lambda: Box(instruction), "Box.instruction", "is not an output instruction")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("instruction", "pins", "words"),
    [
        (RETAINED, {".jog": X2}, "'.jog' is not a pin of Timer. Write one of '.reset'"),
        (
            PLAIN_TIMER,
            {".reset": X2},
            "'.reset' is turned off in this Timer. Turn it on with retained=True",
        ),
        (
            Counter("count_up", "CT1", "CTD1", "10"),
            {".down": X2},
            "'.down' is turned off in this Counter. Turn it on with down_enabled=True",
        ),
        (Y1, {".reset": X2}, "A Coil has no pins"),
        ("NOP", {".reset": X2}, "'.reset' is not a pin of NOP. A NOP has no pins"),
    ],
)
def test_a_pin_is_one_the_box_uses(
    instruction: object, pins: dict[str, object], words: str
) -> None:
    _refusal(lambda: Box(instruction, pins), "Box.pins[0]", words)  # type: ignore[arg-type]


def test_a_pin_is_named_once() -> None:
    _refusal(
        lambda: Box(RETAINED, ((".reset", X2), (".reset", X3))), "Box.pins[1]", "names the pin"
    )


@pytest.mark.parametrize("pins", [X2, [X2]])
def test_pins_are_a_mapping(pins: object) -> None:
    _refusal(lambda: Box(RETAINED, pins), "Box.pins", "is not a mapping of pin names")  # type: ignore[arg-type]


def test_branch_needs_an_output() -> None:
    error = _refusal(lambda: Branch((X1,)), "Branch.outputs", "A Branch needs at least one output")
    assert error.reason is Reason.MISSING


def test_branch_output_is_a_box_or_branch() -> None:
    _refusal(lambda: Branch((X1,), (Y1,)), "Branch.outputs[0]", "is not a Box or a Branch")


@pytest.mark.parametrize(
    ("build", "field"),
    [
        (lambda: Series(X1), "Series.terms"),
        (lambda: Parallel("X001"), "Parallel.legs"),
        (lambda: Branch(X1, (Box(Y1),)), "Branch.conditions"),
        (lambda: Branch((X1,), Box(Y1)), "Branch.outputs"),
    ],
)
def test_parts_are_a_tuple(build: object, field: str) -> None:
    _refusal(build, field, "is not a tuple of parts")


def test_circuit_holds_a_branch_and_a_text_comment() -> None:
    _refusal(lambda: Circuit(Box(Y1)), "Circuit.branch", "is not a Branch")  # type: ignore[arg-type]
    _refusal(lambda: Circuit(Branch((), (Box(Y1),)), 5), "Circuit.comment", "is not text")  # type: ignore[arg-type]


def test_every_refusal_of_one_part_is_kept() -> None:
    with pytest.raises(FieldError) as caught:
        Branch((Y1,), ())
    assert [e.field for e in caught.value.errors] == ["Branch.conditions[0]", "Branch.outputs"]


# ---------------------------------------------------------------------------
# The types are frozen, hashable and stored as tuples
# ---------------------------------------------------------------------------


def test_parts_are_tuples_and_hash() -> None:
    drum_free = Counter("count_up", "CT1", "CTD1", "10", down_enabled=True)
    a = Box(drum_free, {".reset": X1, ".down": X2})
    b = Box(drum_free, [(".down", X2), (".reset", X1)])
    assert a == b
    assert hash(a) == hash(b)
    assert a.pins == ((".down", X2), (".reset", X1))
    circuit = Circuit(Branch([X1, Parallel([X2, X3])], [a]), "note")
    assert circuit.branch.conditions == (X1, Parallel((X2, X3)))
    assert hash(circuit) == hash(Circuit(Branch((X1, Parallel((X2, X3))), (b,)), "note"))
    with pytest.raises(AttributeError):
        circuit.comment = "other"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# lay_out
# ---------------------------------------------------------------------------


def test_lay_out_series_and_or() -> None:
    circuit = Circuit(Branch((X1, Parallel((X2, C("C1")))), (Box(Y1),)), "Start")
    assert _rows(lay_out(circuit)) == [
        ["#", "Start"],
        ["R", "X001", "T:X002", "T", *_wire(3), "|", "out(Y001)"],
        ["", "", "C1", "|", ""],
    ]


def test_comment_goes_on_the_first_rung_of_a_split() -> None:
    """Outputs that meet only at the rail become one CLICK rung each."""
    rungs = lay_out(Circuit(Branch((), (Box(Y1), Branch((X1,), (Box(Y2),)))), "Two"))
    assert [r.comment for r in rungs] == ["Two", None]
    assert [r.instructions for r in rungs] == [(Y1,), (Y2,)]


def test_or_legs_and_outputs_keep_source_order() -> None:
    """Parallel legs and Branch outputs are drawn from the top down in the order given."""
    for legs, outputs in [((X1, X2, X3), (Y1, Y2)), ((X3, X1, X2), (Y2, Y1))]:
        (rung,) = lay_out(Circuit(Branch((Parallel(legs),), tuple(Box(y) for y in outputs))))
        contacts = [
            row[0].contact if isinstance(row[0], Tee) else row[0] for row in rung.conditions
        ]
        assert contacts == list(legs)
        assert [i for i in rung.instructions if i] == list(outputs)


def test_wire_only_or_leg_is_drawn_and_check_reports_it() -> None:
    circuit = Circuit(Branch((Parallel((X1, Series(()))),), (Box(Y1),)))
    rungs = lay_out(circuit)
    assert _rows(rungs) == [
        ["R", "X001", "T", *_wire(2), "|", "out(Y001)"],
        ["", "-", "|", ""],
    ]
    assert decode(encode(rungs)) == rungs
    assert [(f.code, f.click_id) for f in check(rungs)] == [(Code.SHORTED_CONTACT, "C0002")]


def test_wire_leg_first_is_drawn_first() -> None:
    (rung,) = lay_out(Circuit(Branch((Parallel((Series(()), X1)),), (Box(Y1),))))
    assert _rows([rung]) == [
        ["R", "-", "T", *_wire(2), "|", "out(Y001)"],
        ["", "X001", "|", ""],
    ]


def test_contact_into_nop_is_drawn_and_check_reports_it() -> None:
    rungs = lay_out(Circuit(Branch((X1,), (Box("NOP"),))))
    assert _rows(rungs) == [["R", "X001", *_wire(1), "|", "NOP"]]
    assert [(f.code, f.click_id) for f in check(rungs)] == [(Code.CONTACT_FEEDS_ONLY_NOP, "C0003")]


def test_nop_on_the_rail() -> None:
    rungs = lay_out(Circuit(Branch((), (Box("NOP"),))))
    assert _rows(rungs) == [["R", *_wire(0), "|", "NOP"]]
    assert check(rungs) == []


def test_pins_go_on_their_rows() -> None:
    rungs = lay_out(Circuit(Branch((X1,), (Box(RETAINED, {".reset": X2}),))))
    assert _rows(rungs) == [
        ["R", "X001", *_wire(1), "|", "on_delay(T1,TD1,preset=100,unit=Tms)"],
        ["", "X002", *_wire(1), "|", ".reset()"],
    ]
    assert check(rungs) == []


def test_a_used_pin_left_out_is_drawn_unwired() -> None:
    rungs = lay_out(Circuit(Branch((X1,), (Box(RETAINED),))))
    assert _rows(rungs) == [
        ["R", "X001", *_wire(1), "|", "on_delay(T1,TD1,preset=100,unit=Tms)"],
        ["", "|", ".reset()"],
    ]
    assert [f.code for f in check(rungs)] == [Code.UNWIRED_INPUT]


# ---------------------------------------------------------------------------
# LayoutError: what CLICK can't hold
# ---------------------------------------------------------------------------


def _layout_error(circuit: Circuit, code: Code, click_id: str | None = None) -> LayoutError:
    """Return the error that ``lay_out`` raises, after checking its code and message."""
    with pytest.raises(LayoutError) as caught:
        lay_out(circuit)
    error = caught.value
    assert error.code is code
    assert error.click_id == click_id
    # The message names no row or column of the drawing, and it gives an example.
    assert "row " not in str(error)
    assert "column " not in str(error)
    assert "such as" in str(error) or "For example" in str(error)
    if code not in (Code.LAYOUT_TOO_TALL, Code.SHARED_INPUT_NET, Code.OUTPUT_ABOVE_BOX_INPUTS):
        assert isinstance(error.__cause__, LayoutError)
        assert error.__cause__.code is code
    # rows is set only for a rung that is too tall, and term only for one that is too wide.
    if code is not Code.LAYOUT_TOO_TALL:
        assert error.rows is None
    if code is not Code.LAYOUT_TOO_WIDE:
        assert error.term is None
    return error


def test_32_rows_fit_and_33_raise() -> None:
    coils = [Box(Coil(f"C{n}")) for n in range(1, 34)]
    (rung,) = lay_out(Circuit(Branch((X1,), tuple(coils[:32]))))
    assert rung.logical_rows == 32
    error = _layout_error(Circuit(Branch((X1,), tuple(coils))), Code.LAYOUT_TOO_TALL)
    assert "needs 33 rows" in str(error)
    assert error.rows == 33
    assert error.term is None


def test_tall_boxes_count_every_row() -> None:
    """A Copy spans two rows, so 17 of them need 34."""
    copies = tuple(Box(Copy(str(n), f"DS{n}")) for n in range(1, 18))
    error = _layout_error(Circuit(Branch((X1,), copies)), Code.LAYOUT_TOO_TALL)
    assert "needs 34 rows" in str(error)
    assert error.rows == 34


def test_31_contacts_fit_and_32_raise() -> None:
    contacts = [C(f"C{n}") for n in range(1, 33)]
    (rung,) = lay_out(Circuit(Branch(tuple(contacts[:31]), (Box(Y1),))))
    assert list(rung.conditions[0]) == contacts[:31]
    error = _layout_error(Circuit(Branch(tuple(contacts), (Box(Y1),))), Code.LAYOUT_TOO_WIDE)
    assert error.term is contacts[31]
    assert error.rows is None


def _series(count: int, start: int = 1) -> list[Contact]:
    """Return *count* distinct contacts on C bits, from C<start> up."""
    return [C(f"C{n}") for n in range(start, start + count)]


def _too_wide(branch: Branch) -> object:
    """Return the term of the too-wide error that ``lay_out`` raises for *branch*."""
    return _layout_error(Circuit(branch), Code.LAYOUT_TOO_WIDE).term


def test_too_wide_names_the_callers_own_contact() -> None:
    """term is the object that the caller passed in, not an equal copy."""
    contacts = [C("X001") for _ in range(32)]
    term = _too_wide(Branch(tuple(contacts), (Box(Y1),)))
    assert term == contacts[0]
    assert term is contacts[31]


def test_too_wide_names_the_first_contact_past_ae() -> None:
    """Two outputs each have a contact past AE.  term is the first one drawn."""
    first, second = C("C101"), C("C102")
    outputs = (
        Branch((C("C100"), first), (Box(Y1),)),
        Branch((C("C200"), second), (Box(Y2),)),
    )
    assert _too_wide(Branch(tuple(_series(30)), outputs)) is first


def test_too_wide_names_a_contact_past_ae_in_an_or_leg() -> None:
    """The contact past AE is the second contact of the first Or leg."""
    a, b, c = C("C101"), C("C102"), C("C103")
    or_block = Parallel((Series((a, b)), c))
    assert _too_wide(Branch((*_series(30), or_block), (Box(Y1),))) is b


def test_too_wide_names_the_last_contact_in_ae_before_a_split() -> None:
    """31 contacts fill A to AE.  Two outputs need a line down in AF, past AE."""
    contacts = _series(31)
    assert _too_wide(Branch(tuple(contacts), (Box(Y1), Box(Y2)))) is contacts[30]


def test_too_wide_names_the_last_or_leg_in_ae() -> None:
    """An Or block in AE closes with a line down in AF.  term is its last leg."""
    a, b = C("C101"), C("C102")
    assert _too_wide(Branch((*_series(30), Parallel((a, b))), (Box(Y1),))) is b


def test_too_wide_names_the_contact_beside_a_wire_leg_in_ae() -> None:
    """A wire-only Or leg beside a contact in AE also closes with a line down in AF."""
    a = C("C101")
    assert _too_wide(Branch((*_series(30), Parallel((a, Series(())))), (Box(Y1),))) is a


def test_too_wide_names_the_contact_beside_a_wire_leg_past_ae() -> None:
    """An Or block starts in AF, and its wire-only leg is drawn first.  term is the Or
    block's contact, because it is also past AE."""
    contacts = _series(31)
    or_block = Parallel((Series(()), C("C101")))
    assert _too_wide(Branch((*contacts, or_block), (Box(Y1),))) is or_block.legs[1]


def test_too_wide_skips_a_contact_in_ae_that_fits() -> None:
    """Only the Or block runs past AE.  The contact in AE on the next output fits, because
    it feeds its box directly."""
    a, b, fits = C("C101"), C("C102"), C("C103")
    outputs = (
        Branch((Parallel((a, b)),), (Box(Y1),)),
        Branch((fits,), (Box(Y2),)),
    )
    assert _too_wide(Branch(tuple(_series(30)), outputs)) is b


def test_too_wide_counts_a_pins_contacts_from_the_rail() -> None:
    """The main input has 30 contacts and fits.  The pin's 32nd contact is past AE."""
    pin = _series(32, 500)
    box = Box(RETAINED, {".reset": Series(tuple(pin))})
    assert _too_wide(Branch(tuple(_series(30)), (box,))) is pin[31]


def test_a_pin_of_31_contacts_fits() -> None:
    """A pin starts again at the rail, so 31 contacts on it fit behind a long main input."""
    pin = Series(tuple(_series(31, 500)))
    (rung,) = lay_out(Circuit(Branch(tuple(_series(30)), (Box(RETAINED, {".reset": pin}),))))
    assert rung.logical_rows == 2


class _Random:
    """Build random circuits that are close to 31 columns wide."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.count = 0

    def contact(self) -> Contact:
        self.count += 1
        return C(f"C{self.count}")

    def term(self, depth: int) -> Term:
        if depth > 0 and self.rng.random() < 0.3:
            legs: list[Term] = [self.term(depth - 1) for _ in range(self.rng.randint(2, 3))]
            if self.rng.random() < 0.3:
                legs.insert(self.rng.randrange(len(legs) + 1), Series(()))
            return Parallel(legs)
        if depth > 0 and self.rng.random() < 0.2:
            return Series([self.term(depth - 1) for _ in range(self.rng.randint(2, 3))])
        return self.contact()

    def box(self) -> Box:
        self.count += 1
        if self.rng.random() < 0.15:
            reset = Series([self.contact() for _ in range(self.rng.randint(28, 33))])
            timer = Timer("on_delay", "T1", "TD1", "100", "Tms", retained=True)
            return Box(timer, {".reset": reset})
        return Box(Coil(f"C{self.count}"))

    def branch(self, width: int, depth: int) -> Branch:
        terms = [self.term(depth) for _ in range(width)]
        outputs: list[Box | Branch] = []
        for _ in range(self.rng.randint(1, 3)):
            if depth > 0 and self.rng.random() < 0.3:
                outputs.append(self.branch(self.rng.randint(1, 3), depth - 1))
            else:
                outputs.append(self.box())
        return Branch(terms, outputs)


def _columns(branch: Branch) -> list[tuple[Contact, int]]:
    """Return each contact of *branch* in the order drawn, with the column it starts in.

    A contact starts one column right of the longest run before it.  A wire leg takes one
    column.  A pin starts at the rail.
    """
    out: list[tuple[Contact, int]] = []

    def term(node: Term, col: int) -> int:
        if isinstance(node, Parallel):
            return max(term(leg, col) for leg in node.legs)
        if isinstance(node, Series):
            if not node.terms:
                return col + 1
            for part in node.terms:
                col = term(part, col)
            return col
        out.append((node, col))
        return col + 1

    def walk(node: Branch, col: int) -> None:
        for part in node.conditions:
            col = term(part, col)
        for item in node.outputs:
            if isinstance(item, Branch):
                walk(item, col)
            else:
                for _name, pin in item.pins:
                    term(pin, 0)

    walk(branch, 0)
    return out


@pytest.mark.parametrize("seed", range(400))
def test_too_wide_term_is_a_contact_of_the_circuit(seed: int) -> None:
    """For any circuit that is too wide, term is one of the caller's contacts.  It is the
    first contact past AE, and otherwise a contact in AE."""
    maker = _Random(seed)
    branch = maker.branch(maker.rng.randint(22, 30), 2)
    try:
        lay_out(Circuit(branch))
    except LayoutError as error:
        if error.code is not Code.LAYOUT_TOO_WIDE:
            assert error.term is None
            return
        columns = _columns(branch)
        past = [contact for contact, col in columns if col >= 31]
        if past:
            assert error.term is past[0]
        else:
            assert any(error.term is contact for contact, col in columns if col == 30)


_C000A = Code.SHARED_INPUT_NET
_C000A_ABOVE = Code.OUTPUT_ABOVE_BOX_INPUTS
_C000A_MESSAGE = (
    "An output hangs off the input circuit of a box whose pin is used (C000A). Put the output "
    "in a rung of its own, such as Circuit(Branch((Contact('X001'),), (Box(Coil('Y001')),)))."
)


@pytest.mark.parametrize(
    ("outputs", "code"),
    [
        ((Box(RETAINED, {".reset": X2}), Box(Y1)), _C000A),
        ((Box(Y1), Box(RETAINED, {".reset": X2})), _C000A_ABOVE),
    ],
    ids=["after", "above"],
)
def test_box_beside_a_pinned_box_on_its_net_is_c000a(outputs: tuple[Box, Box], code: Code) -> None:
    """A coil after or above a retentive timer on the timer's main input net is refused
    with C000A.  One message fits both sides.  It says to put the coil in a rung of its own.
    """
    error = _layout_error(Circuit(Branch((X1,), outputs)), code, "C000A")
    assert str(error) == _C000A_MESSAGE
    assert "above" not in str(error)
    assert "after" not in str(error)


def test_coil_above_a_pinned_box_is_what_check_reports() -> None:
    """lay_out refuses the coil above the timer with the code that check() gives the same
    rung drawn as a grid."""
    timer = RETAINED
    grid = Rung(
        [[X1, "T", *["-"] * 29], ["", "-", *["-"] * 29], [X2, *["-"] * 30]],
        [Coil("Y001"), timer, ""],
        None,
    )
    [finding] = check(grid)
    error = _layout_error(
        Circuit(Branch((X1,), (Box(Y1), Box(timer, {".reset": X2})))), _C000A_ABOVE, "C000A"
    )
    assert (finding.code, finding.click_id) == (error.code, error.click_id)


@pytest.mark.parametrize("side", ["after", "above"])
def test_box_beside_a_branch_to_a_pinned_box_is_c000a(side: str) -> None:
    """The coil hangs off X001's net, and the timer's main input circuit runs through it.

    CLICK refuses that circuit with the coil above the timer with C000A.
    """
    timer_branch = Branch((X3,), (Box(RETAINED, {".reset": X2}),))
    nested = Branch((C("C1"),), (timer_branch,))
    code = _C000A if side == "after" else _C000A_ABOVE
    for branch in (timer_branch, nested):
        outputs = (branch, Box(Y1)) if side == "after" else (Box(Y1), branch)
        _layout_error(Circuit(Branch((X1,), outputs)), code, "C000A")


def test_box_above_a_branch_beside_a_pinned_box_lays_out() -> None:
    """The coil hangs off X004's net, which is not on the timer's main input circuit, so
    lay_out draws it above the timer."""
    timer_branch = Branch((X3,), (Box(RETAINED, {".reset": X2}),))
    coil_branch = Branch((C("X004"),), (Box(Y1),))
    (rung,) = lay_out(Circuit(Branch((X1,), (coil_branch, timer_branch))))
    assert check(rung) == []


def test_box_after_a_branch_beside_a_pinned_box_cannot_be_drawn() -> None:
    """The coil hangs off X004's net, which is not on the timer's main input circuit."""
    timer_branch = Branch((X3,), (Box(RETAINED, {".reset": X2}),))
    coil_branch = Branch((C("X004"),), (Box(Y1),))
    circuit = Circuit(Branch((X1,), (timer_branch, coil_branch)))
    error = _layout_error(circuit, Code.LAYOUT_CANNOT_DRAW)
    assert "two of its wires would cross" in str(error)
    assert "move each of those boxes into a Circuit of its own" in str(error)


def test_c000a_lays_out_with_each_later_box_in_its_own_circuit() -> None:
    """The message for C000A says to put each output in a rung of its own.  If one of two
    later boxes stays, the circuit is still refused."""
    timer = Box(RETAINED, {".reset": X2})
    later = (Box(Y1), Box(Y2))
    _layout_error(Circuit(Branch((X1,), (timer, *later))), _C000A, "C000A")
    _layout_error(Circuit(Branch((X1,), (timer, later[0]))), _C000A, "C000A")
    rungs = [r for box in (timer, *later) for r in lay_out(Circuit(Branch((X1,), (box,))))]
    assert check(rungs) == []


@pytest.mark.parametrize(
    ("outputs", "want"),
    [
        ((Box("NOP"), Box(Y1)), [[["R", *_wire(0), "|", "out(Y001)"]]]),
        (
            (Box("NOP"), Branch((X1,), (Box(Y2),))),
            [[["R", "X001", *_wire(1), "|", "out(Y002)"]]],
        ),
        (
            (
                Branch((X1,), (Box(Coil("Y003")),)),
                Branch((X2,), (Box(Coil("Y004")),)),
                Box("NOP"),
            ),
            [
                [["R", "X001", *_wire(1), "|", "out(Y003)"]],
                [["R", "X002", *_wire(1), "|", "out(Y004)"]],
            ],
        ),
    ],
    ids=["beside a coil on the rail", "above a contact into a coil", "after two branches"],
)
def test_nop_on_the_rail_beside_another_output_is_dropped(
    outputs: tuple[Box | Branch, ...], want: list[list[list[str]]]
) -> None:
    """A NOP that the rail feeds with no contact is dropped when the rung has another output.

    The rest of the circuit is laid out without it, and outputs that meet only at the rail
    split into rungs.  The comment goes on the first rung."""
    rungs = lay_out(Circuit(Branch((), outputs), comment="Pumps"))
    assert [[r for r in _rows([rung]) if r[0] != "#"] for rung in rungs] == want
    assert [rung.comment for rung in rungs] == ["Pumps", *[None] * (len(want) - 1)]
    assert check(rungs) == []


def test_nop_behind_a_contact_beside_another_output_on_the_rail() -> None:
    circuit = Circuit(Branch((), (Branch((X1,), (Box("NOP"),)), Branch((X2,), (Box(Y1),)))))
    error = _layout_error(circuit, Code.LAYOUT_NOP_SPLIT)
    assert "one of them is a NOP behind a contact" in str(error)


def test_two_nops_on_the_rail() -> None:
    """Neither NOP is dropped, because the rung has no box that is not a NOP."""
    error = _layout_error(Circuit(Branch((), (Box("NOP"), Box("NOP")))), Code.LAYOUT_NOP_SPLIT)
    assert "or all of them are NOPs" in str(error)
    assert "Circuit(Branch((), (Box('NOP'),)))" in str(error)


class _Shapes:
    """Build random circuits of many shapes: compares, wire legs, NOPs and pinned boxes."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.count = 0

    def contact(self) -> Contact | CompareContact:
        self.count += 1
        if self.rng.random() < 0.1:
            return CompareContact("==", f"DS{self.count % 4500 + 1}", "5")
        return C(f"C{self.count % 2000 + 1}")

    def term(self, depth: int) -> Term:
        roll = self.rng.random()
        if depth <= 0 or roll < 0.5:
            return self.contact()
        parts = [self.term(depth - 1) for _ in range(self.rng.randint(2, 3))]
        if roll < 0.75:
            return Series(parts)
        if self.rng.random() < 0.15:
            parts.insert(self.rng.randint(0, len(parts)), Series(()))
        return Parallel(parts)

    def box(self) -> Box:
        roll = self.rng.random()
        self.count += 1
        k = self.count % 250 + 1
        if roll < 0.5:
            return Box(Coil(f"Y{k % 16 + 1:03d}"))
        if roll < 0.6:
            return Box("NOP")
        if roll < 0.75:
            timer = Timer("on_delay", f"T{k}", f"TD{k}", "100", "Tms", retained=True)
            return Box(timer, {".reset": self.term(1)} if self.rng.random() < 0.8 else {})
        if roll < 0.85:
            down = self.rng.random() < 0.5
            counter = Counter("count_up", f"CT{k}", f"CTD{k}", "10", down_enabled=down)
            labels = zip(counter.pin_names(), counter.pin_labels(), strict=True)
            used = [name for name, label in labels if label]
            pins = {name: self.term(1) for name in used if self.rng.random() < 0.7}
            return Box(counter, pins)
        return Box(Copy("5", f"DS{k}"))

    def branch(self, depth: int) -> Branch:
        terms = [self.term(2) for _ in range(self.rng.randint(0, 3))]
        outputs: list[Box | Branch] = [
            self.branch(depth - 1) if depth > 0 and self.rng.random() < 0.35 else self.box()
            for _ in range(self.rng.randint(1, 3))
        ]
        return Branch(terms, outputs)


def test_the_layout_keeps_each_rung_of_lay_out() -> None:
    """The grid layout returns each rung of ``lay_out()`` unchanged, or finds no layout.

    ``csv_rows`` writes the rungs of a ``Circuit`` without the grid layout, and relies on this.
    """
    shapes = _Shapes(seed=7)
    laid_out = 0
    for _ in range(800):
        circuit = Circuit(shapes.branch(2))
        try:
            rungs = lay_out(circuit)
        except LayoutError:
            continue
        for rung in rungs:
            laid_out += 1
            parts = canonical(rung)
            assert parts is None or (len(parts) == 1 and _same_grid(rung, parts[0])), circuit
    assert laid_out > 400
