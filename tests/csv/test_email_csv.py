"""Tests for the CSV form of an Email."""

from __future__ import annotations

from pathlib import Path

import pytest

from laddercodec import Contact, Rung, decode, encode, read_csv, write_csv
from laddercodec.instructions import Email, RawInstruction


def _rung(email: Email) -> Rung:
    blank = [""] * 31
    return Rung([[Contact("X1"), *["-"] * 30], blank, blank], [email, "", ""], None)


@pytest.mark.parametrize(
    "email",
    [
        Email(tag_60a5="1,2"),
        Email(tag_60a6="1,2,3", tag_60a7="4,5"),
        Email(tag_6235='"a"b"', tag_6236='"a, b"'),
        Email(tag_6235="DS1, DS2"),
        Email(tag_622a='"one\ntwo, three"'),
        Email(tag_6217=" é漢 "),
    ],
)
def test_an_email_that_the_fields_form_cannot_hold_is_written(email: Email, tmp_path: Path) -> None:
    """The CSV reads back as the same bytes, so it decodes as the same Email."""
    write_csv(tmp_path / "m.csv", [_rung(email)])
    [back] = read_csv(tmp_path / "m.csv")
    assert isinstance(back.instructions[0], RawInstruction)
    assert back.instructions[0].blob == email.build_blob()
    assert encode(back) == encode(_rung(email))
    assert decode(encode(back))[0].instructions[0] == email


def test_other_emails_keep_the_fields_form() -> None:
    token = Email(tag_60a5="1", tag_6235='"a, b"').to_csv()
    assert token.startswith("raw(Email,0x2737,1,rows=3,sub=3,60a5=1,60a6=,")
    assert '6235="a, b"' in token
    assert token.endswith("68b1[250]=,68b0[250]=,20ca=2,3218=9748,0000=)")
