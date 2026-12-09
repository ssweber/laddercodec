"""Tests that each ``from_csv_token`` reads a token as ``read_csv`` reads it.

Both read the same instruction, or both refuse with the same error class, code, field and
message. ``read_csv`` adds the cell's location to the message. Each case below is a token
that one of them used to read in another way.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import pytest

from laddercodec import CsvLocation, CsvReadError, FieldError, read_csv
from laddercodec.csv.contract import CONDITION_COLUMNS, CSV_HEADER
from laddercodec.instructions import (
    Call,
    Coil,
    CompareContact,
    Contact,
    Copy,
    Counter,
    Email,
    ForLoop,
    Home,
    Next,
    OutVariant,
    PositionMove,
    Return,
    Shift,
    Timer,
    VelocityMove,
)
from laddercodec.instructions.raw import RawInstruction

GOLDEN = Path(__file__).parents[1] / "fixtures" / "coverage" / "golden"

#: Each case is a class and an AF token that its ``from_csv_token`` read in another way.
AF_TOKENS: list[tuple[type, str]] = [
    (Call, 'call("has\\"quote")'),
    (Call, 'call("unterminated)'),
    (Call, "call()"),
    (Coil, "latch(,oneshot=0)"),
    (Coil, "out(,oneshot=1)"),
    (Coil, "out()"),
    (Coil, "out( )"),
    (Coil, "reset()"),
    (Coil, "out(..C2)"),
    (Coil, "out(C1..)"),
    (Coil, "out(Y001..)"),
    (Coil, 'out(Y1,"x)'),
    (Copy, 'copy("(A",TXT1)'),
    (Copy, 'copy("A,B",TXT1)'),
    (Copy, 'copy("A=B",TXT1)'),
    (Copy, 'copy("A",B",TXT1)'),
    (Copy, 'copy("A\nB",TXT1)'),
    (Copy, 'copy("A\r\nB",TXT[DS1])'),
    (Copy, 'copy(",TXT1)'),
    (Copy, 'copy("ab,DS1)'),
    (Copy, 'copy("A",TXT1,"x")'),
    (Copy, 'copy("A",TXT2,termination_code="$0D")'),
    (Copy, 'copy("AB",TXT1,oneshot="1")'),
    (Copy, 'copy(TXT1,DS1,convert="to_value",oneshot="1")'),
    (Copy, "copy()"),
    (Counter, "count_up(CT1,CTD1,preset=)"),
    (Counter, "count_up(CT1,CTD1,preset=,)"),
    (OutVariant, "flasher(,on_acc=TD12,on_preset=500,off_acc=TD13,off_preset=250,unit=Tms)"),
    (OutVariant, "timed(,on_acc=TD18,on_preset=1000,unit=Tms)"),
    (OutVariant, "toggle()"),
    (ForLoop, "for()"),
    (Timer, "on_delay(T1,preset=5,TD1)"),
    (Return, "return(x)"),
    (Shift, "shift()"),
    (Shift, "shift(..)"),
    (Shift, "shift(C1..)"),
    # A token that read_csv refuses as an instruction of another class.
    (Coil, "copy(,TXT1)"),
    # raw(...) and undecoded(...) tokens that do not follow their syntax.
    (RawInstruction, "raw(Foo)"),
    (RawInstruction, "raw(Foo,zz)"),
    (RawInstruction, "raw(Foo,0x1234,65536)"),
    (RawInstruction, "raw(Foo,0x1234,3,pins=2/1)"),
    (RawInstruction, "raw(Foo,0x1234,1,bad)"),
    (Coil, "raw(Foo,zz)"),
    (Coil, "undecoded(why)"),
    # Tokens that both read the same way.
    (Coil, "out(Y001)"),
    (Copy, 'copy("hi",TXT1)'),
    (Next, "next()"),
    (Next, "next( )"),
    (Next, "next(1)"),
]

#: Each case is a class and a condition token that its ``from_csv_token`` read in another way.
CONDITION_TOKENS: list[tuple[type, str]] = [
    (Contact, "A"),
    (Contact, "1X"),
    (Contact, "ABCD1"),
    (Contact, "XABC"),
    (Contact, "XD0u"),
    (Contact, "DS1=1"),
    (Contact, "DS1<>2"),
    (Contact, "rise()"),
    (Contact, "X001.immediate.immediate"),
    (CompareContact, "A"),
    (CompareContact, "DS1=1"),
    (CompareContact, "X0"),
    (CompareContact, "rise(Q1)"),
    # Tokens that both read the same way.
    (Contact, "~immediate(X003)"),
    (Contact, "Q1"),
    (CompareContact, "DS1==1"),
]


def _outcome(read: Any) -> tuple[object, ...]:
    """Return what *read* returns, or the class, code, field and message of what it raises.

    The message drops the location that ``read_csv`` adds."""
    try:
        return ("read", read())
    except ValueError as exc:
        message = str(exc).split(" (at ", 1)[0]
        return (type(exc), getattr(exc, "code", None), getattr(exc, "field", None), message)


def _read_cell(tmp_path: Path, *, condition: str = "X1", af: str = "out(Y001)") -> Any:
    """Read a one-rung CSV with *condition* in column A and *af* in column AF.

    Return the cell's instruction or condition, as ``read_csv`` reads it."""
    path = tmp_path / "main.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerow(["R", condition, *(["-"] * (len(CONDITION_COLUMNS) - 1)), af])
        if af.startswith("count_"):
            writer.writerow(["", *(["-"] * len(CONDITION_COLUMNS)), ".reset()"])
    [rung] = read_csv(path)
    return rung.instructions[0] if condition == "X1" else rung.conditions[0][0]


@pytest.mark.parametrize(("cls", "token"), AF_TOKENS)
def test_an_af_token_reads_as_read_csv_reads_it(tmp_path: Path, cls: type, token: str) -> None:
    assert _outcome(lambda: cls.from_csv_token(token)) == _outcome(
        lambda: _read_cell(tmp_path, af=token)
    )


@pytest.mark.parametrize(("cls", "token"), CONDITION_TOKENS)
def test_a_condition_token_reads_as_read_csv_reads_it(
    tmp_path: Path, cls: type, token: str
) -> None:
    assert _outcome(lambda: cls.from_csv_token(token)) == _outcome(
        lambda: _read_cell(tmp_path, condition=token)
    )


@pytest.mark.parametrize(
    ("cls", "token", "form"),
    [
        (Copy, "copy(DS1,\rDS2)", "as a copy"),
        (Coil, "bogus(Y001)", "as a coil"),
        (Coil, "Y001", "as a coil"),
    ],
)
def test_a_token_that_names_no_instruction_says_the_class_form(
    tmp_path: Path, cls: type, token: str, form: str
) -> None:
    # read_csv refuses the token too, with a message that names no class.
    with pytest.raises(CsvReadError, match="as an instruction"):
        _read_cell(tmp_path, af=token)
    with pytest.raises(CsvReadError, match=f"^{re.escape(f'Could not read {token!r} {form}')}"):
        cls.from_csv_token(token)


@pytest.mark.parametrize(("cls", "form"), [(Coil, "as a coil"), (Counter, "as a counter")])
def test_a_pin_row_token_says_the_class_form(cls: type, form: str) -> None:
    # A pin row's token, such as .reset(), names no instruction.
    with pytest.raises(CsvReadError, match=re.escape(f"Could not read '.reset()' {form}")):
        cls.from_csv_token(".reset()")


def test_quoted_copy_source_reads() -> None:
    for text in ('"(A"', '"A,B"', '"A=B"', '"A\nB"'):
        assert Copy.from_csv_token(f"copy({text},TXT1)") == Copy(text, "TXT1")


@pytest.mark.parametrize(
    ("cls", "token"),
    [
        (Contact, "DS1==1"),
        (Contact, "-"),
        (CompareContact, "X001"),
        (Coil, "copy(DS1,DS2)"),
        (Copy, "out(Y001)"),
    ],
)
def test_a_token_of_another_kind_is_refused(cls: type, token: str) -> None:
    with pytest.raises(CsvReadError, match=f"^{re.escape(f'Could not read {token!r} as a')}"):
        cls.from_csv_token(token)


@pytest.mark.parametrize("token", ["raw(Foo,zz)", "undecoded(why)"])
@pytest.mark.parametrize("unchecked", [False, True])
def test_a_token_with_bad_syntax_raises_csv_read_error_at_its_cell(
    tmp_path: Path, token: str, *, unchecked: bool
) -> None:
    """The error names no field, keeps the code invalid-token and has the AF cell's location.
    ``unchecked=True`` keeps no such error."""
    path = tmp_path / "main.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        writer.writerow(["R", "X1", *(["-"] * (len(CONDITION_COLUMNS) - 1)), token])
    with pytest.raises(CsvReadError) as raised:
        read_csv(path, unchecked=unchecked)
    error = raised.value
    assert (error.code, error.field, error.reason, error.click_id) == (
        "invalid-token",
        None,
        None,
        None,
    )
    location = CsvLocation.of(error)
    assert location is not None
    assert (location.line, location.column_name) == (2, "AF")


def test_a_raw_rows_value_is_still_a_field_error() -> None:
    with pytest.raises(FieldError) as raised:
        RawInstruction.from_csv_token("raw(Foo,0102,rows=0)")
    assert (raised.value.field, raised.value.code) == ("RawInstruction.rows", "invalid-raw")


# ---------------------------------------------------------------------------
# Email, Home, PositionMove and VelocityMove read the box's blob
# ---------------------------------------------------------------------------

MOTION = [
    (Email, "email"),
    (Home, "home"),
    (PositionMove, "position"),
    (VelocityMove, "velocity"),
]


def _golden_tokens(name: str) -> list[str]:
    with (GOLDEN / f"raw_instructions__{name}.csv").open(newline="", encoding="utf-8") as f:
        return [row[-1] for row in csv.reader(f) if row[-1].startswith("raw(")]


@pytest.mark.parametrize(("cls", "name"), MOTION)
def test_a_box_token_reads_the_bytes_read_csv_reads(cls: type, name: str) -> None:
    tokens = _golden_tokens(name)
    assert tokens
    for token in tokens:
        raw = RawInstruction.from_csv_token(token)
        built = cls.from_csv_token(token)
        assert built.build_blob() == raw.blob
        # The hex form of the same box reads the same instruction.
        assert cls.from_csv_token(f"raw({raw.class_name},{raw.blob.hex()})") == built


@pytest.mark.parametrize(("cls", "name"), MOTION)
def test_a_box_token_with_another_box_is_refused(cls: type, name: str) -> None:
    token = cls().to_csv()
    marker = token.split(",")[1]
    other = token.replace(f",{marker},", ",0x9999,", 1)
    with pytest.raises(CsvReadError, match=r"^Not an? \w+ token: "):
        cls.from_csv_token(other)


@pytest.mark.parametrize(("cls", "name"), MOTION)
def test_a_box_token_with_an_odd_field_is_refused(cls: type, name: str) -> None:
    token = cls().to_csv().replace("rows=3,sub=3,", "rows=3,sub=3,zz=1,")
    with pytest.raises(CsvReadError, match="^Invalid field spec: 'zz=1'") as raised:
        cls.from_csv_token(token)
    assert raised.value.code == "invalid-token"


@pytest.mark.parametrize(
    ("cls", "token"),
    [
        # A tag that Home does not write.
        (Home, "raw(Home,0x2734,1,rows=3,sub=3,9999=5,0000=)"),
        # Two tags in an order that VelocityMove does not write.
        (
            VelocityMove,
            VelocityMove().to_csv().replace("609b=,609c=,", "609c=,609b=,"),
        ),
    ],
)
def test_a_box_token_that_the_class_would_rewrite_is_refused(cls: type, token: str) -> None:
    # read_csv keeps the token's bytes in a RawInstruction.
    RawInstruction.from_csv_token(token)
    name = cls.__name__
    with pytest.raises(CsvReadError, match=f"as {name}, because {name} would write other bytes"):
        cls.from_csv_token(token)
