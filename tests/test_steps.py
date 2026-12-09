"""Test steps(), the program steps that CLICK's Program Size shows, and the too-many-steps finding.

``fixtures/program_check/click/`` holds the step count that CLICK's status bar showed for each
case (``program_size.txt``).  ``fixtures/program_check/steps/`` holds two projects of N rungs of
a 20-term Math and an End.  CLICK showed 7,985 steps and no box for 307 rungs.  For 308 rungs it
showed 8,011 steps and the box GUI-039.  ``steps/program_size/`` holds cases of one form each,
with CLICK's Program Size in ``SEND_SIZES``, ``DRUM_SIZES`` and
``MEASURED_SIZES``.

``MATH`` holds the cost of each Math formula that CLICK measured: its Program Size, less 4, in a
project of one rung of that Math and a rung of End.  The rung cases at the end are the probe
rungs whose steps CLICK reported, one element per rung.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from laddercodec import (
    STEP_LIMIT,
    BlockCopy,
    Box,
    Branch,
    Break,
    Call,
    Code,
    Coil,
    CompareContact,
    Contact,
    Continue,
    Copy,
    Counter,
    Drum,
    Email,
    End,
    Fill,
    ForLoop,
    Home,
    Math,
    Next,
    Parallel,
    PositionMove,
    Program,
    Project,
    Return,
    Rung,
    Search,
    Series,
    StepCount,
    Timer,
    Undecoded,
    VelocityMove,
    check,
    decode_program,
    lay_out,
    marker_rung,
    read_bundle,
    read_csv,
    steps,
)
from laddercodec._steps import GUESSED_COST, _field_steps, _formula_steps, at_most, math_steps
from laddercodec.circuit import Circuit
from laddercodec.instructions import parse_af_blob
from laddercodec.instructions.math_formula import parse
from laddercodec.instructions.raw import _compose_blob, _decompose_blob

FIX = Path(__file__).parent / "fixtures" / "program_check"
CLICK = FIX / "click"
STEPS = FIX / "steps"
MAIN = "Main Program"


def _sizes(folder: Path) -> dict[str, int]:
    """Return the step count that CLICK's status bar showed at each save of the case."""
    text = (folder / "program_size.txt").read_text(encoding="ascii")
    return {save: int(n) for save, n in re.findall(r"(\w+): (\d+)/8000", text)}


def _scr_project(folder: Path) -> Project:
    files = sorted(folder.glob("Scr*.tmp"), key=lambda p: int(p.stem[3:]))
    main, *subs = (decode_program(p.read_bytes()) for p in files)
    return Project(main, subs)


#: The cases whose Program Size CLICK showed.  CLICK shows 0 for a project that has no End
#: that always runs in main, or no Return that always runs in a subroutine.
COUNTED = sorted(p.name for p in CLICK.iterdir() if p.is_dir() and _sizes(p).get("checked", 0) > 0)


@pytest.mark.parametrize("case", COUNTED)
def test_steps_gives_clicks_program_size(case: str) -> None:
    size = _sizes(CLICK / case)["checked"]
    for project in (read_bundle(CLICK / case / "program"), _scr_project(CLICK / case / "checked")):
        count = steps(project)
        assert count.total == sum(count.programs.values())
        assert (count.total, count.unmeasured) == (size, ())
        assert at_most(project) >= count.total


def test_steps_counts_each_program() -> None:
    count = steps(read_bundle(CLICK / "q2b" / "program"))
    assert count == StepCount(31, {MAIN: 20, "Sub1": 11}, ())


def test_a_program_alone_is_main_by_prog_idx() -> None:
    project = read_bundle(CLICK / "e7" / "program")
    assert steps(project.main).programs == {MAIN: 5}
    sub = project.subroutines[0]
    assert steps(sub).programs == {"Sub1": 6}
    # As main, its Returns do not stop the count.  laddercodec counts each Return 2 with its
    # contact or rail.  CLICK did not count this program as main.
    assert steps(Program(sub.name, 1, sub.rungs)).programs == {"Sub1": 7}


# -- 8,000 steps -------------------------------------------------------------------------


def test_the_q9_projects_count_clicks_program_size() -> None:
    for case, size in (("q9n307", 7985), ("q9n308", 8011)):
        assert _sizes(STEPS / case)["info"] == size
        count = steps(read_bundle(STEPS / case / "program"))
        assert count == StepCount(size, {MAIN: size}, ())


def test_q9n308_gets_too_many_steps() -> None:
    project = read_bundle(STEPS / "q9n308" / "program")
    (finding,) = check(project)
    assert finding.code == Code.TOO_MANY_STEPS
    assert (finding.click_id, finding.captured) == ("GUI-039", True)
    assert (finding.program, finding.rung, finding.row, finding.column) == (MAIN, 309, None, None)
    assert finding.message == (
        "the project needs 8,011 steps, and CLICK holds at most 8,000 (CLICK: GUI-039). "
        "Remove rungs or instructions worth at least 11 steps."
    )
    box = (STEPS / "q9n308" / "q9n308_box.txt").read_text(encoding="ascii")
    assert box.startswith("GUI-039")


def test_q9n307_is_under_the_limit() -> None:
    project = read_bundle(STEPS / "q9n307" / "program")
    assert steps(project).total == 7985
    assert check(project) == []


def _copies(n: int) -> Project:
    # Each rung costs 5: the contact 1 and the Copy 4.  CLICK measured this form of Copy.
    rung = Rung([[Contact("X001")] + ["-"] * 30], [Copy("1", "DS10")], None)
    return Project(Program(MAIN, 1, [rung] * n + [Rung([["-"] * 31], [End()], None)]))


def test_a_measured_project_over_the_limit_gets_gui_039() -> None:
    assert steps(_copies(1599)).total == 7998
    assert check(_copies(1599)) == []
    project = _copies(1600)
    assert steps(project) == StepCount(8003, {MAIN: 8003}, ())
    (finding,) = check(project)
    assert finding.code == Code.TOO_MANY_STEPS
    assert (finding.click_id, finding.captured) == ("GUI-039", True)
    assert finding.rung == 1601
    assert finding.message == (
        "the project needs 8,003 steps, and CLICK holds at most 8,000 (CLICK: GUI-039). "
        "Remove rungs or instructions worth at least 3 steps."
    )
    assert STEP_LIMIT == 8000


def test_an_estimate_over_the_limit_gets_gui_039() -> None:
    # Each rung costs 7: the contact 1 and the Math 6.  CLICK measured no C address in a
    # Math, so the count is an estimate.
    rung = Rung([[Contact("X001")] + ["-"] * 30], [Math("SUM ( C1 : C8 )", "DS102")], None)
    project = Project(Program(MAIN, 1, [rung] * 1150 + [Rung([["-"] * 31], [End()], None)]))
    assert steps(project) == StepCount(8053, {MAIN: 8053}, ("math",))
    (finding,) = check(project)
    assert (finding.click_id, finding.captured) == ("GUI-039", True)
    assert finding.message == (
        "the project needs about 8,053 steps, and CLICK holds at most 8,000 (CLICK: GUI-039). "
        "Remove rungs or instructions worth at least 53 steps."
    )


def test_the_finding_comes_after_mains_findings() -> None:
    project = _copies(1600)
    long_comment = Rung([[Contact("X001")] + ["-"] * 30], [Copy("1", "DS10")], "x" * 1500)
    project.main.rungs.insert(0, long_comment)
    nested = Rung([[Contact("X002")] + ["-"] * 30], [Call("Sub1")], None)
    closing = Rung([["-"] * 31], [Return()], None)
    project.subroutines.append(Program("Sub1", 2, [nested, closing]))
    found = [(f.program, f.code) for f in check(project)]
    assert found == [
        (MAIN, Code.COMMENT_TOO_LONG),
        (MAIN, Code.TOO_MANY_STEPS),
        ("Sub1", Code.NESTED_CALL),
    ]


def _found(project: Project) -> list[tuple[str | None, Code, str | None, bool]]:
    return [(f.program, f.code, f.click_id, f.captured) for f in check(project)]


def test_a_syntax_check_error_leaves_too_many_steps_uncaptured() -> None:
    # CLICK shows the box only after a Syntax Check with no errors.
    steps_finding = (MAIN, Code.TOO_MANY_STEPS, None, False)
    project = _copies(1600)
    project.main.rungs.pop()
    assert _found(project) == [(MAIN, Code.MISSING_END, None, False), steps_finding]
    (_, finding) = check(project)
    assert finding.message == (
        "the project needs about 8,003 steps, and CLICK holds at most 8,000 (an estimate: "
        "CLICK shows this only after a Syntax Check with no errors). Remove rungs or "
        "instructions worth at least 3 steps."
    )
    project = _copies(1600)
    project.subroutines.append(Program("Sub1", 2, []))
    assert [f.code for f in check(project)] == [Code.TOO_MANY_STEPS, Code.MISSING_RETURN]
    assert check(project)[0].click_id is None
    loop = Rung([[Contact("X002")] + ["-"] * 30], [ForLoop("3")], None)
    project = _copies(1600)
    project.main.rungs.insert(0, loop)
    codes = [f.code for f in check(project)]
    assert codes[-1] == Code.TOO_MANY_STEPS
    assert Code.FOR_WITHOUT_NEXT in codes
    assert check(project)[-1].click_id is None


def test_four_hundred_q9_rungs_and_no_end() -> None:
    # CLICK reported C0201 and showed no box for 400 rungs of the q9 Math and no End.
    math_rung = read_bundle(STEPS / "q9n308" / "program").main.rungs[0]
    project = Project(Program(MAIN, 1, [math_rung] * 400))
    assert steps(project).total == 26 * 400 + 3
    assert _found(project) == [
        (MAIN, Code.MISSING_END, None, False),
        (MAIN, Code.TOO_MANY_STEPS, None, False),
    ]


def test_a_program_alone_gets_no_too_many_steps() -> None:
    assert check(_copies(1600).main) == []


# -- The Math cost ------------------------------------------------------------------------

#: Each formula whose cost CLICK measured.
MATH: list[tuple[str, str, int]] = [
    ("DS101 + DS102 + DS103", "decimal", 7),
    (" + ".join(f"DS{n}" for n in range(101, 110)), "decimal", 16),
    (" + ".join(f"DS{n}" for n in range(101, 111)), "decimal", 18),
    (
        "DS101 - DS102 + DS103 - DS104 + DS105 - DS106 + DS107 - DS108 + DS109 - DS110 + "
        "DS111 - DS112 + DS113 - DS114 + DS115 - DS116 + DS117 - DS118 + DS119 - DS120",
        "decimal",
        33,
    ),
    (" + ".join(f"DS{n}" for n in range(101, 140, 2)), "decimal", 33),
    ("DS101 + 1", "decimal", 5),
    ("DF101 * 1.8", "decimal", 5),
    ("DF101 + 32.0", "decimal", 5),
    ("DS101 * 2 + 3", "decimal", 5),
    ("DD101 + 100000", "decimal", 6),
    ("DH101 + 1h", "hex", 5),
    ("SUM ( DS101 : DS110 )", "decimal", 7),
    ("SQRT ( DF101 )", "decimal", 6),
    ("DS101", "decimal", 4),
    ("( DS101 + DS102 ) * DS103", "decimal", 8),
    ("( DS101 + DS102 ) * ( DS103 + DS104 )", "decimal", 10),
    ("( ( DS101 + DS102 ) * DS103 ) + DS104", "decimal", 10),
    ("DS101 + DS102 + DS103 + DS104", "decimal", 9),
    ("DS101 + 32767", "decimal", 6),
    ("DD101 + 32768", "decimal", 6),
    ("DF101 + 100000.0", "decimal", 6),
    ("DS101 + DS102", "decimal", 6),
    ("SUM ( DS101 : DS110 ) + DS111", "decimal", 8),
    ("DS101 + DS102 + DS103 + DS104 + DS105", "decimal", 10),
    ("DS101 + 100", "decimal", 5),
    ("DS101 + 255", "decimal", 5),
    ("DS101 + 256", "decimal", 5),
    ("DS101 + 1000", "decimal", 5),
    ("DS101 + 9999", "decimal", 5),
    ("DS101 + 10000", "decimal", 6),
    ("DF101 + 1.25", "decimal", 5),
    ("DF101 + 1.255", "decimal", 6),
    ("DF101 + 0.5", "decimal", 5),
    ("ABS ( DS101 ) + ABS ( DS102 )", "decimal", 8),
    ("DH101 + FFFFh", "hex", 6),
    ("SIN ( DF101 )", "decimal", 5),
    ("ACOS ( DF101 )", "decimal", 6),
    ("LN ( DF101 )", "decimal", 5),
    ("DF101 + 123456.78", "decimal", 7),
    ("DS101 + DS102 + DS103 + DS104 + DS105 + DS106", "decimal", 12),
    ("DS101 + DS102 + 10", "decimal", 6),
    ("DS101 + DS102 + 1", "decimal", 6),
    ("DS101 MOD DS102", "decimal", 6),
    ("( DS101 )", "decimal", 5),
    ("LSH ( DH101 , 3h )", "hex", 5),
    ("DF101 * PI", "decimal", 5),
    ("MAX ( DS101 : DS110 ) + 1", "decimal", 7),
    ("ACOS ( DF101 ) + DF102", "decimal", 7),
    ("SQRT ( DF101 ) + DF102", "decimal", 7),
    ("DS101 + 1 + 2 + 3 + 4", "decimal", 6),
    ("DS101 + 10000 + 10000", "decimal", 7),
    ("DD101 + 123456789", "decimal", 7),
    ("DS101 * DS102 * DS103 * DS104 + 10000", "decimal", 10),
    ("DF101 * PI * PI", "decimal", 6),
    ("LN ( DF101 ) * LN ( DF102 )", "decimal", 8),
    ("DF101 + 1E+10", "decimal", 6),
    ("DS101 + 10000 + DS102", "decimal", 7),
    ("DS1", "decimal", 4),
    ("DS10", "decimal", 4),
    ("DS1000", "decimal", 4),
    ("DS1 + DS2", "decimal", 5),
    ("DS10 + DS11", "decimal", 5),
    ("DS1000 + DS1001", "decimal", 6),
    ("DS1 + DS2 + DS3 + DS4", "decimal", 7),
    ("DS10 + DS11 + DS12 + DS13", "decimal", 8),
    ("DS1000 + DS1001 + DS1002 + DS1003", "decimal", 10),
    ("DS1 + 1", "decimal", 4),
    ("DF1 * DF2", "decimal", 5),
    (" + ".join(f"DS{n}" for n in range(1, 21)), "decimal", 25),
    ("DS101 + DS1", "decimal", 5),
    ("TD1 + TD2", "decimal", 5),
    ("CTD1 + CTD2", "decimal", 5),
    ("CTD100 + CTD101", "decimal", 6),
    ("( DF1 * 1.8 ) + 32.0", "decimal", 6),
    ("( DF101 * 1.8 ) + 32.0", "decimal", 7),
    ("( DS101 ) + 1", "decimal", 5),
    ("( DS101 + DS102 ) + 1", "decimal", 7),
    ("( DS101 + 1 ) * DS102", "decimal", 7),
    ("5 + DS101", "decimal", 5),
    ("DS101 * ( -2 )", "decimal", 5),
    ("COS ( DF101 )", "decimal", 5),
    ("SD1 + DS101", "decimal", 5),
    ("DS101 + ( 1 )", "decimal", 5),
    # Formulas from real programs, in program_size/X1.csv to X7.csv.
    ("SD20 * 10000 + SD21 * 100 + SD22", "decimal", 9),
    ("( DS7 * 10 ) + 2991 + 8", "decimal", 7),
    ("100 + DS3", "decimal", 5),
    ("DS2001 - DS2005", "decimal", 6),
    ("DS2002 - TD202", "decimal", 6),
    ("( DS181 * 10 ) + 2991", "decimal", 7),
    ("DS101 - DS102", "decimal", 6),
]


@pytest.mark.parametrize(("formula", "mode", "cost"), MATH, ids=[m[0][:40] for m in MATH])
def test_math_steps_gives_clicks_cost(formula: str, mode: str, cost: int) -> None:
    assert math_steps(parse(formula, mode), mode=mode) == (cost, True)


@pytest.mark.parametrize(
    ("formula", "mode", "cost"),
    [
        # A C, T or SC address weighs 2, as an X or Y address does, whatever its digits.
        ("SUM ( C1 : C8 )", "decimal", 6),
        ("SUM ( T101 : T108 )", "decimal", 6),
        ("SUM ( SC1 : SC4 )", "decimal", 6),
        # A sign after ( counts as an operator.
        ("DS101 * ( -DS102 )", "decimal", 7),
        ("ABS ( -DS1 )", "decimal", 5),
        # A sign at the start before a function counts as an operator.
        ("-ABS ( DS1 )", "decimal", 5),
        # An address that ends in u counts its digits.
        ("XD0u + 1h", "hex", 4),
        # A signed real and a signed W constant count as unsigned ones do.
        ("DF1 * ( -1.5 )", "decimal", 5),
        ("DD1 * ( -100000 )", "decimal", 6),
    ],
    ids=[
        "c_range",
        "t_range",
        "sc_range",
        "sign_in_parens",
        "sign_in_function",
        "sign_before_function",
        "xd_u",
        "signed_real",
        "signed_w",
    ],
)
def test_a_math_token_past_the_data_counts_by_the_rule(formula: str, mode: str, cost: int) -> None:
    assert math_steps(parse(formula, mode), mode=mode) == (cost, False)


@pytest.mark.parametrize(
    ("formula", "mode", "cost"),
    [
        # Address digits that no measured formula had in that bank.
        ("DD1 + DD1000", "decimal", 5),
        ("SD100 + TD200", "decimal", 6),
        ("DH500 + XD0", "hex", 5),
        # Operators and constants of lengths that no measured formula had.
        ("DS1 / 7", "decimal", 4),
        ("DS1 - 1234567", "decimal", 6),
        ("DH1 XOR 7FFFh", "hex", 5),
        ("DF1 * 1.234568", "decimal", 6),
    ],
)
def test_a_math_of_measured_kinds_of_token_is_measured(formula: str, mode: str, cost: int) -> None:
    assert math_steps(parse(formula, mode), mode=mode) == (cost, True)


def test_an_x_address_weighs_two_whatever_its_digits() -> None:
    assert math_steps(parse("SUM ( X001 : X016 )", "decimal")) == (6, True)


def test_a_math_that_keeps_a_refused_formula_counts_its_words() -> None:
    # 3, 3, 3 and 3 quarter steps.
    assert _formula_steps("DS101 + + DS102", "decimal") == (6, False)
    # 4 for each address and 3 for each operator.
    chain = "DS1000 + DS1001 + DS1002 + DS1003 +"
    assert _formula_steps(chain, "decimal") == (10, False)


# -- Rung costs ---------------------------------------------------------------------------


def _main(*rungs: Rung) -> int:
    """Return the steps of a main program of *rungs*, less the 3 of its End."""
    return steps(Project(Program(MAIN, 1, list(rungs)))).total - 3


def _circuit(conditions: tuple = (), *outputs: Box | Branch, comment: str | None = None) -> list:
    return lay_out(Circuit(Branch(conditions, outputs), comment))


def _x(n: int) -> Contact:
    return Contact(f"X{n:03}")


def _out(address: str) -> Box:
    return Box(Coil(address))


@pytest.mark.parametrize(
    ("rungs", "cost"),
    [
        (_circuit((_x(1),), _out("Y001")), 2),
        (_circuit((), _out("Y001")), 2),
        (_circuit((_x(1), _x(2), _x(3), _x(4)), _out("Y001")), 5),
        (_circuit((Parallel((_x(1), _x(2), _x(3))),), _out("Y001")), 4),
        (_circuit((_x(1),), _out("C1"), _out("C2")), 6),
        (_circuit((_x(1),), _out("C1"), _out("C2"), _out("C3"), _out("C4")), 10),
        (_circuit((_x(1),), _out("C1"), Branch((_x(2),), (_out("C2"),))), 6),
        (_circuit((_x(1),), _out("C1"), comment="Step probe, long comment. " * 16), 2),
        (_circuit((CompareContact(">", "DF1", "1.5"),), _out("C1")), 4),
        (_circuit((_x(1),), Box(Copy("5", "DS13", oneshot=True))), 5),
        (_circuit((_x(1),), Box(Copy("5", "DS1")), Box(Copy("6", "DS2"))), 12),
        (_circuit((_x(1),), Box(Fill("0", "DS121", "DS130"))), 5),
        (_circuit((_x(1),), Box(Math("( ( DS33 * DS34 ) + DS35 ) / DS36", "DS37"))), 10),
        (
            _circuit((_x(1),), Box(ForLoop("3")))
            + _circuit((), Box(Copy("1", "DS1")))
            + _circuit((), Box(Next())),
            10,
        ),
    ],
    ids=[
        "contact_out",
        "rail_out",
        "four_series",
        "three_parallel",
        "two_coils",
        "four_coils",
        "branch_with_contact",
        "long_comment",
        "compare",
        "copy",
        "two_copies",
        "fill",
        "long_formula",
        "for_next",
    ],
)
def test_rung_costs_match_click(rungs: list[Rung], cost: int) -> None:
    assert _main(*rungs) == cost


def test_an_edge_contact_costs_what_the_rail_does() -> None:
    # CLICK's Program Size is 10 for each project: the End 3, the contact or rail 1, the Math 6.
    math = Box(Math("( DF1 * 1.8 ) + 32.0", "DF5"))
    for conditions in ((Contact("X001", kind="rise"),), ()):
        project = Project(Program(MAIN, 1, _circuit(conditions, math)))
        assert steps(project) == StepCount(10, {MAIN: 10}, ())


def test_a_subroutine_costs_its_return_and_its_rungs() -> None:
    main = Program(MAIN, 1, _circuit((_x(1),), Box(Call("Sub1"))))
    sub = Program("Sub1", 2, _circuit((_x(1),), _out("C1")) + _circuit((_x(2),), Box(Return())))
    assert steps(Project(main, [sub])) == StepCount(13, {MAIN: 5, "Sub1": 8}, ())


def test_a_conditional_end_costs_one_step() -> None:
    assert _main(*_circuit((_x(1),), Box(End()))) == 2


def test_counting_stops_at_the_first_end_that_always_runs() -> None:
    end = _circuit((), Box(End()))
    out = _circuit((_x(1),), _out("Y001"))
    assert _main(*end, *out) == 0
    assert _main(*out, *end, *out) == 2


def test_a_pin_row_costs_its_contacts() -> None:
    timer = Timer("on_delay", "T1", "TD1", "1000", "Tms", retained=True)
    rungs = _circuit((_x(1),), Box(timer, {".reset": _x(2)}))
    assert _main(*rungs) == 4
    counter = Counter("count_down", "CT1", "CTD1", "10")
    rungs = _circuit((_x(1),), Box(counter, {".reset": _x(2)}))
    assert _main(*rungs) == 4


def test_a_reset_of_a_range_costs_two() -> None:
    assert _main(*_circuit((_x(1),), Box(Coil("C1", "reset", range_end="C8")))) == 3


#: Rungs of one form that CLICK did not measure, of a kind that it measured in other forms:
#: the condition, the box, and the steps of the rung by the rule.  None of them is named in
#: ``unmeasured``.
FORMS_THE_RULE_COVERS = {
    # A contact costs 1 in any bank and with any digits.
    **{
        f"contact_{address}": (Contact(address), Coil("C1"), 1 + 1)
        for address in ("Y001", "X101", "C2000", "T1", "CT250", "SC1")
    },
    "nc_contact": (Contact("Y001", kind="nc"), Coil("C1"), 1 + 1),
    # Copy costs 4 whatever its operands.
    "copy_long_addresses": (_x(1), Copy("DS1001", "DS2000"), 1 + 4),
    "copy_constant": (_x(1), Copy("12345", "DD1"), 1 + 4),
    "compare_hex": (CompareContact("==", "DH1", "FFFFh"), Coil("C1"), 3 + 1),
    "compare_txt_registers": (CompareContact("==", "TXT1", "TXT2"), Coil("C1"), 3 + 1),
    "counter_register_preset": (_x(1), Counter("count_up", "CT1", "CTD1", "DS1"), 1 + 2),
    "timer_long_addresses": (_x(1), Timer("on_delay", "T500", "TD500", "DS1000", "Ts"), 1 + 2),
    "fill_long_range": (_x(1), Fill("0", "DS1000", "DS2000"), 1 + 4),
    "blockcopy_short": (_x(1), BlockCopy("DS1", "DS2", "DS3", "DS4"), 1 + 5),
}


@pytest.mark.parametrize("form", sorted(FORMS_THE_RULE_COVERS))
def test_a_form_the_rule_covers_is_counted_by_the_rule(form: str) -> None:
    condition, box, cost = FORMS_THE_RULE_COVERS[form]
    project = Project(Program(MAIN, 1, _circuit((condition,), Box(box))))
    assert steps(project) == StepCount(3 + cost, {MAIN: 3 + cost}, ())
    assert at_most(project) >= 3 + cost


#: Rungs of one form past what CLICK measured: the condition, the box, the steps of the rung
#: by the rule, and the name that ``unmeasured`` gives.  A text of L characters costs
#: ``ceil((L - 1) / 2)`` more.
FORMS_PAST_THE_DATA = {
    # A Copy of a text of 1 or 3 characters is measured.
    "copy_text_2": (_x(1), Copy('"AB"', "TXT1"), 1 + 5, "copy"),
    "copy_text_5": (_x(1), Copy('"ABCDE"', "TXT1"), 1 + 6, "copy"),
    "copy_text_8": (_x(1), Copy('"ABCDEFGH"', "TXT1"), 1 + 8, "copy"),
    # A $hh code counts as a text of its characters.
    "copy_code": (_x(1), Copy("$0D", "TXT1"), 1 + 5, "copy"),
    "fill_text": (_x(1), Fill('"A"', "TXT1", "TXT10"), 1 + 4, "fill"),
    "search_text": (
        _x(1),
        Search("TXT101", "TXT110", '"ABCDEFGH"', "DS112", "C2", "=="),
        1 + 10,
        "search",
    ),
    "compare_text": (CompareContact("==", "TXT1", '"ABCDEF"'), Coil("C1"), 6 + 1, "compare"),
}


@pytest.mark.parametrize("form", sorted(FORMS_PAST_THE_DATA))
def test_a_form_past_the_data_counts_by_the_rule_and_is_named(form: str) -> None:
    condition, box, cost, name = FORMS_PAST_THE_DATA[form]
    project = Project(Program(MAIN, 1, _circuit((condition,), Box(box))))
    assert steps(project) == StepCount(3 + cost, {MAIN: 3 + cost}, (name,))
    assert at_most(project) >= 3 + cost


def test_a_break_or_continue_in_a_loop_is_named() -> None:
    for box, name in ((Break(), "break"), (Continue(), "continue")):
        # CLICK measured each outside a loop, at 1 and its contact 1.
        count = steps(Project(Program(MAIN, 1, _circuit((_x(1),), Box(box)))))
        assert count == StepCount(3 + 2, {MAIN: 5}, ())
        # In a loop it costs 1 too.  For 2, Next 1, two contacts and a rail.
        rungs = (
            _circuit((_x(1),), Box(ForLoop("3")))
            + _circuit((_x(2),), Box(box))
            + _circuit((), Box(Next()))
        )
        count = steps(Project(Program(MAIN, 1, rungs)))
        assert (count.total, count.unmeasured) == (3 + 2 + 1 + 1 + 1 + 1 + 1, (name,))


def test_a_nop_beside_a_contact_costs_nothing_and_is_named() -> None:
    rung = Rung([[_x(1)] + ["-"] * 30], ["NOP"], None)
    assert steps(Project(Program(MAIN, 1, [rung]))) == StepCount(3 + 1, {MAIN: 4}, ("NOP",))


#: The step count that CLICK showed for the probe project: whole, then after each deletion of
#: its main rungs from the bottom up.  The last three rungs (For, the Copy in the loop, Next)
#: went in one deletion, and each other rung alone.  The last reading is main's End and the
#: subroutine.
PROBE_READINGS = (
    290, 280, 278, 262, 246, 241, 234, 228, 221, 215, 209, 199, 193, 188, 182,
    177, 171, 166, 160, 148, 143, 138, 133, 128, 123, 119, 115, 111, 108, 105,
    102, 97, 95, 92, 90, 88, 86, 82, 78, 74, 70, 66, 64, 62, 60, 58, 56, 50,
    40, 34, 30, 27, 25, 20, 17, 15, 13, 11,
)  # fmt: skip
#: Then, with main at its End: the subroutine without its rung 2, without its rung 1 too,
#: with only its closing Return, and the project without the subroutine.
PROBE_SUB_READINGS = (9, 7, 7, 3)


#: The Program Size that CLICK showed for each case in ``steps/program_size/``: at most one
#: rung and a rung of End, or seven drum rungs and an End in U5.  V37 and V63 to V66 did not
#: run.
SEND_SIZES = {f"U{n}": 11 for n in range(6, 15)}
DRUM_SIZES = {
    **{"U1": 18, "U2": 19, "U3": 19, "U4": 21, "U5": 131},
    # Event drums, time drums, then time and event drums, of 1, 3, 4, 8 and 16 steps or
    # of 1, 2, 3, 4, 8 and 16 steps.
    **{"W1": 17, "W2": 19, "W3": 20, "W4": 24, "W5": 32},
    **{"W6": 17, "W7": 18, "W8": 19, "W9": 20, "W10": 24, "W11": 32},
    **{"W12": 19, "W13": 21, "W14": 23, "W15": 25, "W16": 33, "W17": 49},
}
MEASURED_SIZES = {
    **{"V1": 3, "V2": 3, "V3": 3, "V4": 3, "V5": 5, "V6": 5, "V7": 5},
    **{"V8": 6, "V9": 6, "V10": 6},
    **{f"V{n}": 10 for n in range(11, 16)},
    **{"V16": 8, "V17": 9, "V18": 9, "V19": 10, "V20": 10, "V21": 9, "V22": 9, "V23": 9},
    **{"V24": 11, "V25": 11, "V26": 11, "V27": 9, "V28": 9, "V29": 9, "V30": 10},
    **{"V31": 10, "V32": 10, "V33": 10, "V34": 9, "V35": 9, "V36": 9},
    **{f"V{n}": 8 for n in (38, 39, 40, 41, 43, 44, 45, 46, 47, 48)},
    **{"V42": 9, "V49": 9, "V50": 9, "V51": 9},
    **{"V52": 10, "V53": 10, "V54": 10, "V55": 10, "V56": 5, "V57": 5, "V58": 5},
    **{"V59": 9, "V60": 11, "V61": 10, "V62": 12},
    # Shapes from real programs.  X14 pasted the same bytes as X15, so it has no file here.
    **{"X1": 13, "X2": 11, "X3": 9, "X4": 10, "X5": 10, "X6": 11, "X7": 10},
    **{"X8": 13, "X9": 11, "X10": 13, "X11": 11, "X12": 11, "X13": 7},
    **{"X15": 8, "X16": 6, "X17": 6},
    # A rung of one Math each.
    **{"M1": 11, "M2": 20, "M3": 22, "M4": 37, "M5": 37, "M6": 9, "M7": 9, "M8": 9},
    **{"M9": 9, "M10": 10, "M11": 9, "M12": 11, "M13": 10, "M14": 8, "M15": 12},
    **{"N1": 14, "N2": 14, "N3": 13, "N4": 10, "N5": 10, "N6": 10, "N7": 10, "N8": 12},
    **{"N9": 14, "P1": 9, "P2": 9, "P3": 9, "P4": 9, "P5": 9, "P6": 10, "P7": 9, "P8": 10},
    **{"P9": 9, "P10": 12, "P11": 10, "Q1": 9, "Q2": 10, "Q3": 9, "Q4": 11, "Q5": 16},
    **{"Q6": 10, "Q7": 10, "Q8": 10, "Q9": 9, "Q10": 9, "Q11": 9, "Q12": 11, "R1": 11},
    **{"R2": 11, "R3": 10, "R4": 11, "R5": 11, "R6": 14, "R7": 10, "R8": 12, "R9": 10},
    **{"R10": 11, "S1": 8, "S2": 8, "S3": 8, "S4": 9, "S5": 9, "S6": 10, "S7": 11, "S8": 12},
    **{"S9": 14, "S10": 8, "S11": 9, "S12": 29, "S13": 9, "S14": 9, "S15": 9, "S16": 10},
    **{"T1": 10, "T2": 11, "T3": 9, "T4": 11, "T5": 11, "T6": 9, "T7": 9, "T8": 9, "T9": 9},
    **{"T10": 9, "T11": 10},
}


def _size_case(case: str) -> StepCount:
    rungs = read_csv(STEPS / "program_size" / f"{case}.csv")
    return steps(Project(Program(MAIN, 1, rungs)))


@pytest.mark.parametrize(("case", "size"), sorted(SEND_SIZES.items()))
def test_send_and_receive_give_clicks_program_size(case: str, size: int) -> None:
    assert _size_case(case) == StepCount(size, {MAIN: size}, ())


@pytest.mark.parametrize(("case", "size"), sorted(MEASURED_SIZES.items()))
def test_each_measured_form_gives_clicks_program_size(case: str, size: int) -> None:
    assert _size_case(case) == StepCount(size, {MAIN: size}, ())


@pytest.mark.parametrize(("case", "size"), sorted(DRUM_SIZES.items()))
def test_a_drum_gives_clicks_program_size(case: str, size: int) -> None:
    assert _size_case(case) == StepCount(size, {MAIN: size}, ())


def test_a_drums_jump_and_jog_cost_their_contacts() -> None:
    basic, jog, jump = (_size_case(case).total for case in ("U1", "U2", "U3"))
    assert jog - basic == jump - basic == DRUM_SIZES["U2"] - DRUM_SIZES["U1"] == 1


def _p(*legs: object) -> Parallel:
    return Parallel(legs)


def _s(*terms: object) -> Series:
    return Series(terms)


#: The OR shapes whose cost was not measured: the conditions and outputs, the steps by the
#: rule, and the names that ``unmeasured`` gives.
OR_SHAPES = {
    # X001, then X002 OR (X003, X004): contacts 4, Out 1, the leg of two 1, the block 1.
    "two_contact_leg_after_a_contact": (
        (_x(1), _p(_x(2), _s(_x(3), _x(4)))),
        (_out("C1"),),
        7,
        ("OR shapes",),
    ),
    # (X001, X002) OR ((X003 OR X005), X004): contacts 5, Out 1, the leg of two 1.
    "nested": (
        (_p(_s(_x(1), _x(2)), _s(_p(_x(3), _x(5)), _x(4))),),
        (_out("C1"),),
        7,
        ("OR shapes",),
    ),
    # X001 to C1, and X002 OR X003 to C2: contacts 3, Outs 2, two outputs 1 + 1, the block 1.
    "leg_under_a_second_output": (
        (_x(1),),
        (_out("C1"), Branch((_p(_x(2), _x(3)),), (_out("C2"),))),
        8,
        ("OR shapes", "output shapes"),
    ),
    # (X001, (X002 OR X005)) OR (X003, X004): contacts 5, Out 1, the inner block 1, the leg
    # of two 1.
    "legs_of_two_with_a_block": (
        (_p(_s(_x(1), _p(_x(2), _x(5))), _s(_x(3), _x(4))),),
        (_out("C1"),),
        8,
        ("OR shapes",),
    ),
    # (X001 OR X002), (X003 OR X004): contacts 4, Out 1, the second block 1.
    "two_blocks": (
        (_p(_x(1), _x(2)), _p(_x(3), _x(4))),
        (_out("C1"),),
        6,
        ("OR shapes",),
    ),
    # Three blocks of two: contacts 6, Out 1, the second and third blocks 2.
    "three_blocks": (
        (_p(_x(1), _x(2)), _p(_x(3), _x(4)), _p(_x(5), _x(6))),
        (_out("C1"),),
        9,
        ("OR shapes",),
    ),
    # (X001 OR X002), X009, (X003 OR X004), X010, (X005 OR X006): contacts 8, Out 1, the
    # second and third blocks 2.
    "three_blocks_and_contacts": (
        (_p(_x(1), _x(2)), _x(9), _p(_x(3), _x(4)), _x(10), _p(_x(5), _x(6))),
        (_out("C1"),),
        11,
        ("OR shapes",),
    ),
    # X001 OR (X002, (X003 OR X004), (X005 OR X006), (X007 OR X008)): contacts 8, Out 1,
    # the leg of two 1, the three inner blocks 3.
    "deep_leg": (
        (_p(_x(1), _s(_x(2), _p(_x(3), _x(4)), _p(_x(5), _x(6)), _p(_x(7), _x(8)))),),
        (_out("C1"),),
        13,
        ("OR shapes",),
    ),
    # X001, (X002 OR (X003, X004)), (X005 OR (X006, X007)): contacts 7, Out 1, the two
    # blocks 2, the two legs of two 2.
    "two_blocks_with_legs_of_two": (
        (_x(1), _p(_x(2), _s(_x(3), _x(4))), _p(_x(5), _s(_x(6), _x(7)))),
        (_out("C1"),),
        12,
        ("OR shapes",),
    ),
}


@pytest.mark.parametrize("shape", sorted(OR_SHAPES))
def test_an_unmeasured_or_shape_counts_by_the_rule(shape: str) -> None:
    conditions, outputs, cost, names = OR_SHAPES[shape]
    project = Project(Program(MAIN, 1, _circuit(conditions, *outputs)))
    assert steps(project) == StepCount(3 + cost, {MAIN: 3 + cost}, names)
    assert at_most(project) >= 3 + cost


def _probe() -> Project:
    return read_bundle(STEPS / "probe" / "program")


def test_steps_gives_each_probe_reading() -> None:
    project = _probe()
    *body, end = project.main.rungs
    groups = [[rung] for rung in body[:-3]] + [body[-3:]]
    assert len(groups) + 1 == len(PROBE_READINGS)
    for deleted, reading in enumerate(PROBE_READINGS):
        kept = [rung for group in groups[: len(groups) - deleted] for rung in group]
        main = Program(MAIN, 1, [*kept, end])
        count = steps(Project(main, project.subroutines))
        assert count.total == reading, deleted
        assert count.unmeasured == (), deleted


def test_steps_gives_each_probe_subroutine_reading() -> None:
    project = _probe()
    main = Program(MAIN, 1, project.main.rungs[-1:])
    sub = project.subroutines[0]
    first, _, closing = sub.rungs
    subs = ([first, closing], [closing], [closing])
    for rungs, reading in zip(subs, PROBE_SUB_READINGS, strict=False):
        assert steps(Project(main, [Program(sub.name, sub.prog_idx, rungs)])).total == reading
    assert steps(Project(main)).total == PROBE_SUB_READINGS[-1]


def _typed(blob: bytes, edits: dict[str, str]) -> bytes:
    """Return the Math *blob* with each address of *edits* saved as typed."""
    class_name, type_code, parts, extra, fields = _decompose_blob(blob)
    edited = []
    for tag, sentinel, value in fields:
        if tag in (0x61FD, 0x6228):
            for display, typed in edits.items():
                value = value.replace(display, typed)
        edited.append((tag, sentinel, value))
    return _compose_blob(class_name, type_code, parts, extra, edited)


def test_a_math_saved_as_typed_counts_the_text_clicks_saved() -> None:
    blob = _typed(Math("DS1 + DS2", "DS4").build_blob(), {"DS1": "DS001", "DS2": "DS002"})
    math = parse_af_blob(blob)
    assert isinstance(math, Math)
    assert math.expression == "DS1 + DS2"
    # DS1 + DS2 costs 5, and DS001 + DS002 costs 6.
    count = steps(Project(Program(MAIN, 1, _circuit((_x(1),), Box(math)))))
    assert (count.total, count.unmeasured) == (3 + 1 + 6, ("math",))


def _event_drum(current_step: str) -> Drum:
    return Drum(
        "event_drum",
        outputs=("C301", "C302"),
        events=("C303", "C304", "C305"),
        pattern=((1, 0), (0, 1), (1, 1)),
        current_step=current_step,
        completion_flag="C306",
    )


def test_a_drum_costs_its_base_and_each_step() -> None:
    copy = BlockCopy("DS101", "DS110", "DS111", "DS120")
    drum = _event_drum("DS50")
    rungs = _circuit((_x(1),), Box(copy)) + _circuit((_x(1),), Box(drum, {".reset": _x(2)}))
    count = steps(Project(Program(MAIN, 1, rungs)))
    # CLICK counted this drum of 3 steps 14, in the probe project.
    assert (count.total, count.unmeasured) == (3 + 6 + (2 + 14), ())


#: Drums of forms that CLICK did not measure: the drum, and its steps by the rule.  A drum
#: costs 1 more when its current step has 4 digits, its accumulator 3 or more, or its
#: completion flag 4 or more.
UNMEASURED_DRUMS = {
    # A current step of 4 digits with short other addresses.
    "event_drum_one_long": (_event_drum("DS1000"), 11 + 3 + 1),
    # An event drum with long addresses.
    "event_drum_long": (
        Drum(
            "event_drum",
            outputs=("C1001", "C1002"),
            events=("C1003",),
            pattern=((1, 0),),
            current_step="DS1000",
            completion_flag="C1004",
        ),
        11 + 1 + 1,
    ),
    # A time and event drum with short addresses.
    "time_event_drum_short": (
        Drum(
            "time_event_drum",
            outputs=("C1", "C2"),
            presets=("1000",),
            events=("C11",),
            unit="Tms",
            pattern=((1, 0),),
            current_step="DS1",
            accumulator="TD1",
            completion_flag="C20",
        ),
        11 + 2,
    ),
    # A time drum with register presets, outputs of 4 digits and short addresses.
    "time_drum_register_presets": (
        Drum(
            "time_drum",
            outputs=("C1311", "C1312"),
            presets=("DS1302", "DS1303"),
            unit="Ts",
            pattern=((1, 0), (0, 1)),
            current_step="DS185",
            accumulator="TD4",
            completion_flag="C208",
        ),
        11 + 2,
    ),
}


@pytest.mark.parametrize("form", sorted(UNMEASURED_DRUMS))
def test_an_unmeasured_drum_counts_by_the_rule(form: str) -> None:
    drum, cost = UNMEASURED_DRUMS[form]
    rungs = _circuit((Contact("C182"),), Box(drum, {".reset": Contact("C188")}))
    project = Project(Program(MAIN, 1, rungs))
    assert steps(project) == StepCount(3 + 2 + cost, {MAIN: 3 + 2 + cost}, (drum.kind,))
    assert at_most(project) >= 3 + 2 + cost


def test_a_drum_with_middle_addresses_is_short() -> None:
    # A current step of 3 digits and a completion flag of 3 digits, as CLICK measured short.
    rungs = _circuit((Contact("C182"),), Box(_event_drum("DS500"), {".reset": Contact("C188")}))
    assert steps(Project(Program(MAIN, 1, rungs))) == StepCount(19, {MAIN: 19}, ())


def test_a_time_drum_with_a_two_digit_accumulator_is_measured() -> None:
    # The probe's R55 is a short time drum with an accumulator of 2 digits.
    drum = Drum(
        "time_drum",
        outputs=("C206", "C207"),
        presets=("1000", "1000"),
        unit="Tms",
        pattern=((1, 0), (0, 1)),
        current_step="DS500",
        accumulator="TD50",
        completion_flag="C500",
    )
    rungs = _circuit((Contact("C182"),), Box(drum, {".reset": Contact("C188")}))
    assert steps(Project(Program(MAIN, 1, rungs))) == StepCount(18, {MAIN: 18}, ())


@pytest.mark.parametrize(
    ("box", "name"),
    [
        (Email(), "email"),
        (Home(), "home"),
        (PositionMove(), "position"),
        (VelocityMove(), "velocity"),
    ],
)
def test_a_kind_that_click_never_measured_counts_a_guess_and_is_named(
    box: object, name: str
) -> None:
    rung = Rung([[_x(1)] + ["-"] * 30], [box], None)
    count = steps(Project(Program(MAIN, 1, [rung])))
    assert count.unmeasured == (name,)
    assert count.total == 3 + 1 + GUESSED_COST + _field_steps(box)


def test_an_undecoded_marker_counts_a_guess_and_is_named() -> None:
    marker = marker_rung(Undecoded("why", 0))
    assert steps(Project(Program(MAIN, 1, [marker]))).unmeasured == ("undecoded",)
