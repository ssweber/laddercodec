"""Tests of a Copy or Fill of a number constant into TXT, against CLICK v4's captures.

The captures are in ``tests/fixtures/v4_captures/copy_number_txt/``.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from laddercodec import (
    AddressError,
    Code,
    Copy,
    FieldError,
    Fill,
    Reason,
    RefusedFieldWarning,
    Rung,
    decode,
    decode_program,
    encode,
)
from laddercodec.instructions import parse_af_blob
from laddercodec.instructions.raw import _decompose_blob
from laddercodec.operands.unchecked import refusals, unchecked

CAPTURES = Path(__file__).resolve().parents[1] / "fixtures" / "v4_captures" / "copy_number_txt"

#: The file name of each capture and the CSV token that its decoded instruction writes.
CAPTURED = [
    ("case01", "copy(Fh,TXT1,convert=to_binary)"),
    ("case02", "copy(000Fh,TXT1,convert=to_binary)"),
    ("case03", "copy(15,TXT1,convert=to_binary)"),
    ("case04", "copy(FFFFh,TXT625,convert=to_binary)"),
    ("case05", "copy(65535,TXT657,convert=to_binary)"),
    ("case06", "copy(Fh,TXT545,convert=to_text(suppress_zero=1,termination_code=$0D))"),
    ("case07", "copy(Fh,TXT561,convert=to_text(suppress_zero=0,termination_code=$0D))"),
    ("case08", "fill(Fh,TXT577..TXT580)"),
    ("case09", "copy(Fh,TXT1,convert=to_binary(termination_code=$0D))"),
    ("case10", "copy(15,TXT1,convert=to_binary(termination_code=$0D))"),
    ("case11", "fill(Fh,TXT1..TXT4)"),  # entered as fh
    ("case12", "fill(0.0,TXT1..TXT4)"),  # entered as Eh
]


def _tags(blob: bytes) -> dict[int, str]:
    return {tag: value for tag, _sentinel, value in _decompose_blob(blob)[4]}


def _clip_blob(clip: bytes) -> bytes:
    """Return a clipboard capture of one Copy or Fill from the start of its blob to the end."""
    return clip[clip.index("Copy".encode("utf-16-le") + b"\x00\x00") :]


def _one(rungs: object) -> Copy | Fill:
    [found] = [t for t in rungs[0].instructions if isinstance(t, (Copy, Fill))]  # type: ignore[index]
    return found


@pytest.mark.parametrize(("case", "csv"), CAPTURED)
def test_a_click_capture_decodes_with_no_warning(case: str, csv: str) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        found = [_one(decode((CAPTURES / f"{case}.bin").read_bytes()))]
        scr = CAPTURES / f"{case}.scr"
        if scr.exists():
            found.append(_one(decode_program(scr.read_bytes()).rungs))
    for one in found:
        assert one.to_csv() == csv
        assert not refusals(one)
        assert one.build_blob() == found[0].build_blob()


@pytest.mark.parametrize(("case", "csv"), CAPTURED)
def test_an_instruction_built_from_the_csv_writes_clicks_tags(case: str, csv: str) -> None:
    """The one tag that may differ is the text flag, 0x1201. CLICK v4 sets it on every save
    and ignores it on load."""
    click = _tags(_clip_blob((CAPTURES / f"{case}.bin").read_bytes()))
    if csv.startswith("fill"):
        value, ends = csv.removeprefix("fill(").removesuffix(")").split(",")
        built: Copy | Fill = Fill(value.lower(), *ends.split(".."))
    else:
        built = Copy.from_csv_token(csv)
    assert built.to_csv() == csv
    ours = _tags(built.build_blob())
    click.pop(0x1201), ours.pop(0x1201)
    assert ours == click
    assert parse_af_blob(built.build_blob()) == built


def test_a_copy_binary_with_no_end_still_decodes() -> None:
    """0.7.0 wrote a Copy Binary of a constant with no end, and CLICK saved it so on a paste.
    Such a blob decodes as the Copy and, while it is unchanged, is written as it was."""
    copy = Copy("15", "TXT1", convert="to_binary")
    blob = copy.build_blob()
    end = "TXT2".encode("utf-16-le")
    assert blob.count(end) == 1
    parsed = parse_af_blob(blob.replace(end, b""))
    assert parsed == copy
    assert _tags(parsed.build_blob())[0x6077] == ""


@pytest.mark.parametrize(
    ("source", "dest", "end"),
    [
        ("5", "TXT1", ""),  # one character
        ("10h", "TXT[DS1]", ""),  # a pointer
        ("10h", "TXT998", "TXT1000"),
        ("1h", "TXT999", "TXT1000"),
        ("-5", "TXT1", "TXT2"),
        ("DS1", "TXT1", ""),
        ("65536", "DF1", ""),  # Copy Binary into a register other than TXT
    ],
)
def test_a_copy_binary_writes_the_end_of_a_number_into_txt(
    source: str, dest: str, end: str
) -> None:
    copy = Copy(source, dest, convert="to_binary")
    assert _tags(copy.build_blob())[0x6077] == end
    assert parse_af_blob(copy.build_blob()) == copy


def test_a_copy_binary_whose_end_is_past_txt1000_is_refused() -> None:
    """CLICK refuses 10h into TXT1000 with Copy Binary. Its dialog shows the end TXT1002."""
    with pytest.raises(AddressError, match="TXT1002") as raised:
        Copy("10h", "TXT1000", convert="to_binary")
    [error] = raised.value.errors
    assert (error.field, error.reason, error.click_id, error.code) == (
        "Copy.dest",
        Reason.RANGE,
        "OBJ-003",
        Code.TEXT_PAST_BANK,
    )


@pytest.mark.parametrize(("source", "dest"), [("1h", "TXT1000"), ("-5", "TXT1000")])
def test_a_copy_binary_one_past_the_last_txt_is_refused(source: str, dest: str) -> None:
    with pytest.raises(AddressError, match="TXT1001"):
        Copy(source, dest, convert="to_binary")


def test_a_stored_copy_binary_past_txt1000_keeps_its_bytes() -> None:
    """0.7.0 wrote 10h into TXT1000 with no end. It decodes with a warning, and is written as
    it was while it is unchanged."""
    kept = Copy("10h", "TXT1000", convert="to_binary", allow=["text-past-bank"])
    end = "TXT1002".encode("utf-16-le")
    blob = kept.build_blob()
    assert blob.count(end) == 1
    stored = blob.replace(end, b"")
    parsed = parse_af_blob(stored)
    assert parsed is not None
    assert [e.click_id for e in refusals(parsed)] == ["OBJ-003"]
    assert parsed.build_blob() == stored
    payload = encode(Rung([[""] * 31], [parsed], None))
    with pytest.warns(RefusedFieldWarning):
        [rung] = decode(payload)
    assert encode(rung) == payload


def test_a_kept_copy_binary_of_a_real_is_written_with_no_end() -> None:
    with pytest.raises(FieldError, match="to_binary is not an option"):
        Copy("1.5", "TXT1", convert="to_binary")
    kept = Copy("1.5", "TXT1", convert="to_binary", allow=["copy-converter-bank"])
    assert _tags(kept.build_blob())[0x6077] == ""
    with unchecked():
        past = Copy("1.5", "TXT1000", convert="to_binary")
    assert [e.field for e in refusals(past)] == ["Copy.convert"]


def test_a_fill_of_eh_into_txt_is_refused_as_a_real() -> None:
    """CLICK saves Eh as 0.0. The character and the real that the message names are accepted."""
    with pytest.raises(FieldError) as raised:
        Fill("Eh", "TXT1", "TXT4")
    [error] = raised.value.errors
    assert (error.reason, error.click_id, error.code) == (
        Reason.FORM,
        None,
        Code.COPY_HEX_READS_AS_REAL,
    )
    assert Fill('"E"', "TXT1", "TXT4").value == '"E"'
    assert Fill("0.0", "TXT1", "TXT4").value == "0.0"
