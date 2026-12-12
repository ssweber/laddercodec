"""Tests that ``read_csv`` keeps or refuses every keyword, option and value in an AF cell.

A keyword that the instruction never has, a keyword given twice, and a pin row argument
that no box reads raise ``CsvReadError`` with the code ``invalid-token``. They raise on a
checked and an unchecked read alike. A keyword that the instruction has a field for, but
that its kind does not offer, is a refused field. An unchecked read keeps it in that field.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from laddercodec import Code, CsvLocation, CsvReadError, FieldError, Reason, read_csv
from laddercodec.csv.converter import af_node_to_token
from laddercodec.csv.token_parser import parse_af_token
from laddercodec.instructions import Drum, Search
from laddercodec.operands.unchecked import refusals, unchecked
from tests.csv.test_blank_args import EVENT_DRUM, RECEIVE, SEND, TIME_DRUM, TIME_EVENT_DRUM
from tests.csv.test_locations import AF, GOOD, _wired, _write


def _read(token: str) -> Any:
    return af_node_to_token(parse_af_token(token))


def _read_unchecked(token: str) -> Any:
    with unchecked():
        return _read(token)


#: Each case is a token and a keyword that the token's instruction never has.
UNKNOWN: list[tuple[str, str]] = [
    ("copy(DS1,TXT1,convert=to_text(foo=1))", "foo="),
    ("copy(DS1,DS2,foo=1)", "foo="),
    ("on_delay(T1,TD1,preset=5,unit=Tms,foo=1)", "foo="),
    ("off_delay(T1,TD1,preset=5,unit=Tms,retained=1)", "retained="),
    ("count_up(CT1,CTD1,preset=5,unit=Tms)", "unit="),
    ("count_down(CT1,CTD1,preset=5,foo=1)", "foo="),
    (TIME_DRUM[:-1] + ",foo=1)", "foo="),
    (EVENT_DRUM[:-1] + ",jump_step=DS2)", "jump_step="),
    ("search(DS1..DS10 == 1,result=DS20,found=C1,foo=1)", "foo="),
    ("math(DS1 + 1,DS2,mode=decimal,foo=1)", "foo="),
    ("shift(C1..C8,foo=1)", "foo="),
    ("out(Y1,foo=1)", "foo="),
    ("for(3,foo=1)", "foo="),
    ("timed(C1,on_ac=TD1,on_preset=3,unit=Ts)", "on_ac="),
    (SEND[:-1] + ",foo=1)", "foo="),
]


@pytest.mark.parametrize("read", [_read, _read_unchecked], ids=["checked", "unchecked"])
@pytest.mark.parametrize(("token", "keyword"), UNKNOWN)
def test_a_keyword_the_instruction_never_has_raises(read: Any, token: str, keyword: str) -> None:
    with pytest.raises(CsvReadError) as raised:
        read(token)
    assert raised.value.code is Code.INVALID_TOKEN
    assert f"does not accept {keyword}" in str(raised.value) or (
        f"takes no keywords. Remove {keyword}" in str(raised.value)
    )


@pytest.mark.parametrize("read", [_read, _read_unchecked], ids=["checked", "unchecked"])
@pytest.mark.parametrize(
    ("drum", "args"),
    [(EVENT_DRUM, "X1"), (TIME_DRUM, "X1,X2"), (TIME_EVENT_DRUM, "X9")],
    ids=["event", "time", "time-event"],
)
def test_a_positional_argument_in_a_drum_call_raises(read: Any, drum: str, args: str) -> None:
    """A drum call takes only keywords, so the reader has no field for ``X1``."""
    name, rest = drum.split("(", 1)
    with pytest.raises(CsvReadError) as raised:
        read(f"{name}({args},{rest}")
    assert raised.value.code is Code.INVALID_TOKEN
    shown = " and ".join(args.split(","))
    assert str(raised.value) == f"{name}(...) takes only keywords. Remove {shown}."


@pytest.mark.parametrize("read", [_read, _read_unchecked], ids=["checked", "unchecked"])
@pytest.mark.parametrize(
    "token",
    [
        "end(foo=1)",
        "next(foo=1)",
        "break(foo=1)",
        "continue(foo=1)",
        "return(foo=1)",
        'call("S",foo=1)',
        "toggle(C1,foo=1)",
    ],
)
def test_a_keyword_in_a_call_with_no_keywords_raises(read: Any, token: str) -> None:
    with pytest.raises(CsvReadError) as raised:
        read(token)
    assert raised.value.code is Code.INVALID_TOKEN


def test_an_unknown_call_is_refused_for_its_name_before_a_repeated_keyword() -> None:
    with pytest.raises(CsvReadError, match="as an instruction. Check its name"):
        _read("nonsense(1,a=1,a=2)")


#: Each case is a token with a keyword given twice, and the message's first value.
TWICE: list[tuple[str, str]] = [
    ("copy(DS1,DS2,oneshot=1,oneshot=0)", "oneshot=1"),
    ("on_delay(T1,TD1,preset=5,unit=Tms,preset=6)", "preset=5"),
    ("search(DS1..DS10 == 1,result=DS20,found=C1,result=DS21)", "result=DS20"),
    ("copy(DS1,TXT1,convert=to_text(suppress_zero=1,suppress_zero=0))", "suppress_zero=1"),
    (RECEIVE[:-1] + ',remote_start="DS2")', 'remote_start="DS1"'),
]


@pytest.mark.parametrize("read", [_read, _read_unchecked], ids=["checked", "unchecked"])
@pytest.mark.parametrize(("token", "first"), TWICE)
def test_a_keyword_given_twice_raises(read: Any, token: str, first: str) -> None:
    """The reader does not keep the last value and drop the first."""
    with pytest.raises(CsvReadError) as raised:
        read(token)
    key = first.split("=")[0]
    assert f"has {key}= more than once. Keep one, such as {first}." in str(raised.value)


#: Each case is a drum token with a list that its kind does not offer, and that list.
NOT_OFFERED: list[tuple[str, str, tuple[str, ...]]] = [
    (EVENT_DRUM[:-1] + ",presets=[1])", "presets", ("1",)),
    (TIME_DRUM[:-1] + ",events=[X1])", "events", ("X001",)),
]


@pytest.mark.parametrize(("token", "name", "held"), NOT_OFFERED)
def test_a_drum_list_its_kind_does_not_offer_is_refused(
    token: str, name: str, held: tuple[str, ...]
) -> None:
    with pytest.raises(FieldError) as raised:
        _read(token)
    assert (raised.value.field, raised.value.code) == (f"Drum.{name}", Code.OPTION_NOT_OFFERED)
    drum = _read_unchecked(token)
    assert isinstance(drum, Drum)
    assert getattr(drum, name) == held
    assert [e.field for e in refusals(drum)] == [f"Drum.{name}"]


@pytest.mark.parametrize("op", ["==", "!=", ">=", "<=", ">", "<"])
def test_a_search_with_a_blank_value_reads_the_operator(op: str) -> None:
    """``DS1..DS10 >=`` reads as ``>=`` and a blank value. It used to read as ``>`` with
    the value ``=``."""
    token = f"search(DS1..DS10 {op} ,result=DS20,found=C1)"
    with pytest.raises(FieldError) as raised:
        _read(token)
    assert (raised.value.field, raised.value.reason) == ("Search.value", Reason.MISSING)
    search = _read_unchecked(token)
    assert isinstance(search, Search)
    assert (search.op, search.value) == (op, "")


def test_a_shift_with_a_second_argument_raises() -> None:
    """The end bit does not hold ``C8,C9``."""
    with pytest.raises(CsvReadError, match="as a shift register"):
        _read_unchecked("shift(C1..C8,C9)")


TIMER = "on_delay(T1,TD1,preset=5,unit=Tms)"


@pytest.mark.parametrize(
    ("box", "pin"),
    [
        (TIMER, ".reset(C1)"),
        (TIMER, ".reset(foo=1)"),
        (EVENT_DRUM, ".reset(C1)"),
        ("count_up(CT1,CTD1,preset=5)", ".reset(C1)"),
    ],
)
@pytest.mark.parametrize("checked", [True, False], ids=["checked", "unchecked"])
def test_a_pin_row_argument_that_no_box_reads_raises(
    box: str, pin: str, checked: bool, tmp_path: Path
) -> None:
    path = _write(
        tmp_path / "main.csv",
        [GOOD, ("R", _wired("X1"), box), ("", _wired("X2"), pin)],
    )
    with pytest.raises(CsvReadError) as raised:
        read_csv(path, unchecked=not checked)
    assert raised.value.code is Code.INVALID_TOKEN
    assert f"Could not read {pin!r} as a pin row" in str(raised.value)
    want = CsvLocation(file=path, line=4, rung_line=3, row=1, column=AF)
    assert CsvLocation.of(raised.value) == want


def test_a_jump_pin_takes_one_step(tmp_path: Path) -> None:
    rows = [
        ("R", _wired("X1"), EVENT_DRUM),
        ("", _wired("X2"), ".reset()"),
        ("", _wired("X3"), ".jump(DS2,DS3)"),
    ]
    with pytest.raises(CsvReadError, match="Write it as .jump"):
        read_csv(_write(tmp_path / "bad.csv", rows))
    rows[2] = ("", _wired("X3"), ".jump(DS2)")
    (rung,) = read_csv(_write(tmp_path / "good.csv", rows))
    (drum,) = [inst for inst in rung.instructions if isinstance(inst, Drum)]
    assert drum.jump_step == "DS2"
