"""Tests that ``to_csv()`` writes an option that the instruction refuses.

A Copy to text, an event drum and a time drum hold an option that their source or kind
does not offer, when ``read_csv(..., unchecked=True)`` reads one. ``to_csv()`` writes that option, so that
a checked read of the text refuses it as the first read did.
"""

from __future__ import annotations

import csv
import warnings
from pathlib import Path

import pytest

from laddercodec import FieldError, RefusedFieldWarning, read_csv, write_csv
from laddercodec.csv import CSV_HEADER
from laddercodec.csv.converter import read_af_token
from laddercodec.operands.unchecked import refusals

_DRUM = (
    "event_drum(outputs=[C1,C2],events=[C3,C4],pattern=[[1,0],[0,1]],"
    "current_step=DS1,completion_flag=C5{extra})"
)
_TIME_DRUM = (
    "time_drum(outputs=[C1,C2],presets=[10,20],unit=Tms,pattern=[[1,0],[0,1]],"
    "current_step=DS1,accumulator=TD1,completion_flag=C5{extra})"
)


def _write(path: Path, *afs: str) -> Path:
    """Write one rung with a contact on each row and *afs* in the AF column, one per row."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADER)
        for row, af in enumerate(afs):
            writer.writerow(["R" if row == 0 else "", f"X{row + 1}", *["-"] * 30, af])
    return path


def _read_unchecked(path: Path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RefusedFieldWarning)
        return read_csv(path, unchecked=True)


@pytest.mark.parametrize(
    ("token", "written"),
    [
        pytest.param(
            "copy(DS1,TXT1,convert=to_text(exponential=1))",
            "copy(DS1,TXT1,convert=to_text(suppress_zero=0,exponential=1,termination_code=none))",
            id="exponential-on-an-integer-register",
        ),
        pytest.param(
            "copy(5,TXT1,convert=to_text(suppress_zero=1,exponential=1))",
            "copy(5,TXT1,convert=to_text(suppress_zero=1,exponential=1,termination_code=none))",
            id="exponential-on-an-integer-constant",
        ),
        pytest.param(
            "copy(TXT1,TXT2,convert=to_text(exponential=1))",
            "copy(TXT1,TXT2,convert=to_text(suppress_zero=0,exponential=1,termination_code=none))",
            id="exponential-on-a-txt-source",
        ),
        pytest.param(
            "copy(DF1,TXT1,convert=to_text(suppress_zero=1))",
            "copy(DF1,TXT1,convert=to_text(exponential=0,suppress_zero=1,termination_code=none))",
            id="suppress-zero-on-a-df-register",
        ),
        pytest.param(
            "copy(1.5,TXT1,convert=to_text(exponential=1,suppress_zero=0,termination_code=$0D))",
            "copy(1.5,TXT1,convert=to_text(exponential=1,suppress_zero=0,termination_code=$0D))",
            id="suppress-zero-off-on-a-real-constant",
        ),
        pytest.param(
            "copy(DF1,CTD1,convert=to_text(suppress_zero=0))",
            "copy(DF1,CTD1,convert=to_text(exponential=0,suppress_zero=0,termination_code=none))",
            id="suppress-zero-on-a-df-register-into-ctd",
        ),
        pytest.param(
            _DRUM.format(extra=",unit=Tm"),
            _DRUM.format(extra=",unit=Tm"),
            id="unit-on-an-event-drum",
        ),
        pytest.param(
            _DRUM.format(extra=",accumulator=TD1"),
            _DRUM.format(extra=",accumulator=TD1"),
            id="accumulator-on-an-event-drum",
        ),
        pytest.param(
            _DRUM.format(extra=",unit=Ts,accumulator=TD1"),
            _DRUM.format(extra=",unit=Ts,accumulator=TD1"),
            id="unit-and-accumulator-on-an-event-drum",
        ),
        pytest.param(
            _DRUM.format(extra=",presets=[1,2]"),
            _DRUM.format(extra=",presets=[1,2]"),
            id="presets-on-an-event-drum",
        ),
        pytest.param(
            _DRUM.format(extra=",unit=Ts,presets=[1,2]"),
            _DRUM.format(extra=",presets=[1,2],unit=Ts"),
            id="presets-and-unit-on-an-event-drum",
        ),
        pytest.param(
            _TIME_DRUM.format(extra=",events=[X1,C3]"),
            _TIME_DRUM.format(extra=",events=[X001,C3]"),
            id="events-on-a-time-drum",
        ),
    ],
)
def test_to_csv_writes_a_refused_option(tmp_path: Path, token: str, written: str) -> None:
    pins = [".reset()"] if "drum(" in token else []
    [rung] = _read_unchecked(_write(tmp_path / "in.csv", token, *pins))
    held = rung.instructions[0]
    kept = [(error.field, error.code) for error in refusals(held)]
    assert kept

    assert held.to_csv() == written

    # A checked read of the written text refuses it for the same reasons.
    again = _write(tmp_path / "again.csv", written, *pins)
    with pytest.raises(FieldError) as raised:
        read_csv(again)
    assert [(error.field, error.code) for error in raised.value.errors] == kept

    # An unchecked read of the written text returns the same instruction, and so does
    # write_csv followed by an unchecked read.
    assert _read_unchecked(again)[0].instructions[0] == held
    out = tmp_path / "out.csv"
    write_csv(out, [rung])
    assert _read_unchecked(out) == [rung]


@pytest.mark.parametrize(
    ("token", "written"),
    [
        pytest.param(
            "copy(DS1,TXT1,convert=to_text(exponential=0))",
            "copy(DS1,TXT1,convert=to_text(suppress_zero=0,termination_code=none))",
            id="integer-source",
        ),
        pytest.param(
            "copy(DF1,TXT1,convert=to_text(exponential=1))",
            "copy(DF1,TXT1,convert=to_text(exponential=1,termination_code=none))",
            id="real-source",
        ),
        pytest.param(
            _DRUM.format(extra=",unit="),
            _DRUM.format(extra=""),
            id="blank-unit-on-an-event-drum",
        ),
        pytest.param(
            _DRUM.format(extra=",presets="),
            _DRUM.format(extra=""),
            id="blank-presets-on-an-event-drum",
        ),
        pytest.param(
            _TIME_DRUM.format(extra=",events=[]"),
            _TIME_DRUM.format(extra=""),
            id="empty-events-on-a-time-drum",
        ),
    ],
)
def test_to_csv_leaves_out_an_option_at_its_default(token: str, written: str) -> None:
    """An option that the source or the drum kind does not offer, and that holds its
    default, is left out."""
    assert read_af_token(token, (token.split("(")[0],), str).to_csv() == written
