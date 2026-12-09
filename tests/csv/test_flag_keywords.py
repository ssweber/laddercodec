"""Tests that a flag keyword in an AF token must be ``1`` or ``0``.

The reader refuses any other text and does not read it as off. It refuses a blank flag as
missing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from laddercodec import CsvLocation, FieldError, Reason, read_csv
from laddercodec.csv.converter import af_node_to_token
from laddercodec.csv.token_parser import parse_af_token
from tests.csv.test_blank_args import RECEIVE, SEND
from tests.csv.test_locations import AF, GOOD, _wired, _write


def _read(token: str) -> Any:
    return af_node_to_token(parse_af_token(token))


#: A Send of two DS registers. A Send offers Word Swap for it.
SEND_WORDS = SEND.replace(
    "register_type=coil),source=C11", "register_type=holding),source=DS1..DS2"
)
assert SEND_WORDS != SEND


_FLAGS = [
    ("math(DS1 + 1,DS2,mode=decimal,oneshot={v})", "Math.oneshot"),
    ("search(DS1..DS10 == 1,result=DS20,found=C1,continuous={v})", "Search.continuous"),
    ("search(DS1..DS10 == 1,result=DS20,found=C1,oneshot={v})", "Search.oneshot"),
    ("for(3,oneshot={v})", "ForLoop.oneshot"),
    (
        "timed(C1,on_acc=TD1,on_preset=3,unit=Ts,maintained={v})",
        "OutVariant.maintained",
    ),
    (SEND_WORDS[:-1] + ",word_swap={v})", "Send.word_swap"),
    (RECEIVE[:-1] + ",word_swap={v})", "Receive.word_swap"),
]


@pytest.mark.parametrize(("token", "field"), _FLAGS)
def test_a_flag_text_that_is_not_1_or_0_is_refused(token: str, field: str) -> None:
    with pytest.raises(FieldError) as raised:
        _read(token.format(v="yes"))
    assert (raised.value.field, raised.value.reason) == (field, Reason.FLAG)
    assert str(raised.value).startswith(f"{field}: 'yes' is not 1 or 0")


@pytest.mark.parametrize(("token", "field"), _FLAGS)
def test_an_unchecked_read_refuses_a_flag_at_its_cell(
    token: str, field: str, tmp_path: Path
) -> None:
    """``read_csv(..., unchecked=True)`` does not keep the refusal of a flag. It raises it,
    with the location of the AF cell."""
    path = _write(tmp_path / "main.csv", [GOOD, ("R", _wired("X1"), token.format(v="yes"))])
    with pytest.raises(FieldError) as raised:
        read_csv(path, unchecked=True)
    assert (raised.value.field, raised.value.reason) == (field, Reason.FLAG)
    want = CsvLocation(file=path, line=3, rung_line=3, row=0, column=AF)
    assert CsvLocation.of(raised.value) == want


@pytest.mark.parametrize(("token", "field"), _FLAGS)
def test_a_blank_flag_is_missing(token: str, field: str) -> None:
    with pytest.raises(FieldError) as raised:
        _read(token.format(v=""))
    assert (raised.value.field, raised.value.reason) == (field, Reason.MISSING)


@pytest.mark.parametrize(("token", "field"), _FLAGS)
def test_a_flag_of_1_or_0_is_read(token: str, field: str) -> None:
    attr = field.split(".")[1]
    assert getattr(_read(token.format(v="1")), attr) is True
    assert getattr(_read(token.format(v="0")), attr) is False
