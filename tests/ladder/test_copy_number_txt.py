"""Tests of a Copy or Fill of a number constant into TXT, against CLICK v4's captures.

The captures are in ``tests/fixtures/v4_captures/copy_number_txt/``.
"""

from __future__ import annotations

import struct
import warnings
from pathlib import Path

import pytest

from laddercodec import (
    AddressError,
    BlockCopy,
    Code,
    Copy,
    FieldError,
    Fill,
    LegacyEncodingWarning,
    Pack,
    Reason,
    RefusedFieldWarning,
    Rung,
    UndecodedRungWarning,
    Unpack,
    decode,
    decode_program,
    encode,
    read_csv,
    replace,
    write_csv,
)
from laddercodec.binary_helpers import _build_blob
from laddercodec.instructions import RawInstruction, parse_af_blob
from laddercodec.instructions.copy import _COPY_TAGS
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


def _fill_blob(value: str, stored: dict[int, str] | None = None) -> bytes:
    """Return the blob of a Fill of *value* into TXT1..TXT4, with the tags in *stored*."""
    tags = dict.fromkeys(_COPY_TAGS, "0") | {
        0x6074: value, 0x6075: "", 0x6076: "TXT1", 0x6077: "TXT4",
        0x2223: "2", 0x3218: "8976", 0x0000: "",
    }  # fmt: skip
    return _build_blob("Copy", 0x2721, _COPY_TAGS, list((tags | (stored or {})).values()))


def _clipboard(instruction: object) -> bytes:
    return encode(Rung([["-"] * 31], [instruction], None))


def _program_file(value: str, code: bytes = b"") -> bytes:
    """Return case11's program file with *value* as its Fill's value, and the tags in *code*."""
    data = (CAPTURES / "case11.scr").read_bytes()
    utf16 = value.encode("utf-16-le")
    stored = bytes([len(utf16) + 1]) + utf16 + b"\x00"
    # The end of the blob is an absolute offset, 8 bytes after the type code.
    name = "Copy".encode("utf-16-le") + b"\x00\x21\x27"
    end_at = data.index(name) + len(name) + 8
    old_value = b"\x74\x60\x05F\x00h\x00\x00"
    assert data.count(old_value) == 1
    fill = b"\x23\x22\x02"
    out = data.replace(old_value, b"\x74\x60" + stored).replace(fill, fill + code)
    grown = len(out) - len(data)
    [end] = struct.unpack_from("<I", data, end_at)
    return out[:end_at] + struct.pack("<I", end + grown) + out[end_at + 4 :]


#: The tags of a termination code $0D in a program file.
_CODE_0D = b"\x21\x12\x16\x32\x0d\x00"


# A decoded Fill that is left unchanged writes the tags it was read from. The exceptions are in
# a Fill that keeps no blob:
# - the text flag (0x1201) is written 0;
# - an empty termination flag (0x1221) is written 0, and an empty one-shot flag -1;
# - a code (0x3216) that is left over with a clear termination flag is written 0.


@pytest.mark.parametrize("value", ["Fh", "5", '"A"', "$41", "0.0", "TXT9", "fh"])
@pytest.mark.parametrize("char", ["13", "0"])
def test_a_fill_stored_with_a_termination_code_keeps_it(
    value: str, char: str, tmp_path: Path
) -> None:
    """Fill has no field for the code, so the blob stays raw in the clipboard and the CSV."""
    raw = RawInstruction("Copy", _fill_blob(value, {0x1221: "-1", 0x3216: char}), rows=2, sub=2)
    assert parse_af_blob(raw.blob) is None
    payload = _clipboard(raw)
    [rung] = decode(payload)
    [found] = rung.instructions
    assert isinstance(found, RawInstruction)
    assert found.blob == raw.blob
    assert encode(rung) == payload
    path = tmp_path / "fill.csv"
    write_csv(path, [rung])
    [again] = decode(encode(read_csv(path)))
    [kept] = [t for t in again.instructions if not isinstance(t, str)]
    assert isinstance(kept, RawInstruction)
    assert kept.blob == raw.blob


@pytest.mark.parametrize("value", ["Fh", "5", '"A"', "fh"])
def test_a_program_file_fill_with_a_termination_code_keeps_it(value: str) -> None:
    """The raw blob is the clipboard form, with the func code that the file leaves out."""
    [rung] = decode_program(_program_file(value, _CODE_0D)).rungs
    [found] = [t for t in rung.instructions if not isinstance(t, str)]
    assert isinstance(found, RawInstruction)
    assert found.blob == _fill_blob(value, {0x1221: "-1", 0x3216: "13", 0x1201: "-1"})


@pytest.mark.parametrize("value", ["fh", "fH", "FH", "ah", "0H"])
def test_a_stored_hex_digit_in_another_case_keeps_its_bytes(value: str) -> None:
    blob = _fill_blob(value)
    parsed = parse_af_blob(blob)
    written = f"{value[0].upper()}h"
    assert parsed == Fill(written, "TXT1", "TXT4")
    assert not refusals(parsed)
    assert parsed.build_blob() == blob
    assert replace(parsed).build_blob() == blob
    payload = _clipboard(parsed)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert encode(decode(payload)) == payload
    # A changed Fill writes the form that CLICK's dialog saves.
    changed = replace(parsed, dest_end="TXT5")
    assert _tags(changed.build_blob())[0x6074] == written
    assert _tags(replace(parsed, oneshot=True).build_blob())[0x6074] == written


@pytest.mark.parametrize("value", ["fh", "fH", "FH"])
def test_a_program_file_hex_digit_in_another_case_keeps_its_text(value: str) -> None:
    [found] = [
        t for t in decode_program(_program_file(value)).rungs[0].instructions if isinstance(t, Fill)
    ]
    assert found == Fill("Fh", "TXT1", "TXT4")
    assert found.build_blob() == _fill_blob(value, {0x1201: "-1"})
    assert _tags(replace(found, dest_end="TXT5").build_blob())[0x6074] == "Fh"


@pytest.mark.parametrize("value", ["Fh", "9h", "5", "0.0", '"A"', "$41", "TXT9"])
def test_a_fill_drops_only_the_text_flag(value: str) -> None:
    """CLICK v4 sets 0x1201 in each Fill that it saves, and ignores it on load. A decoded Fill
    writes it as 0."""
    assert parse_af_blob(_fill_blob(value)).build_blob() == _fill_blob(value)
    flagged = parse_af_blob(_fill_blob(value, {0x1201: "-1"}))
    assert flagged == Fill(value, "TXT1", "TXT4")
    assert flagged.build_blob() == _fill_blob(value)


@pytest.mark.parametrize("value", ["Fh", "5", '"A"'])
def test_a_fill_whose_termination_flag_is_stored_empty(value: str) -> None:
    """CLICK runs an empty flag as clear. With no code, the blob is a Fill that writes the flag
    as 0. With a code, it stays raw, so the code is kept."""
    parsed = parse_af_blob(_fill_blob(value, {0x1221: ""}))
    assert parsed == Fill(value, "TXT1", "TXT4")
    assert parsed.build_blob() == _fill_blob(value)
    assert parse_af_blob(_fill_blob(value, {0x1221: "", 0x3216: "13"})) is None


@pytest.mark.parametrize("value", ["Fh", "5", '"A"'])
def test_a_fill_drops_a_code_whose_termination_flag_is_clear(value: str) -> None:
    parsed = parse_af_blob(_fill_blob(value, {0x1221: "0", 0x3216: "13"}))
    assert parsed == Fill(value, "TXT1", "TXT4")
    assert parsed.build_blob() == _fill_blob(value)


def test_a_fill_writes_an_empty_one_shot_flag_set() -> None:
    parsed = parse_af_blob(_fill_blob("Fh", {0x11F8: ""}))
    assert parsed == Fill("Fh", "TXT1", "TXT4", oneshot=True)
    assert _tags(parsed.build_blob())[0x11F8] == "-1"


@pytest.mark.parametrize(("stored", "source"), [("02", "2"), ("fh", "Fh")])
@pytest.mark.parametrize("dest", ["TXT1", "TXT[DS1]"])
def test_a_stored_constant_in_another_form_keeps_its_bytes(
    stored: str, source: str, dest: str
) -> None:
    """A Copy Binary with a code and no end, whose constant is not in the form CLICK saves."""
    copy = Copy(source, dest, convert="to_binary", termination_code="$0D")
    tags = _tags(copy.build_blob()) | {0x6074: stored, 0x6077: ""}
    blob = _build_blob("Copy", 0x2721, _COPY_TAGS, [tags[tag] for tag in _COPY_TAGS])
    parsed = parse_af_blob(blob)
    assert parsed == copy
    assert parsed.build_blob() == blob
    assert _tags(replace(parsed, oneshot=True).build_blob())[0x6074] == source


#: A blob of each Copy type, by its value in tag 0x2223.
_EACH_TYPE = {
    "0": Copy("Fh", "TXT1", convert="to_binary", termination_code="$0D"),
    "1": BlockCopy("TXT1", "TXT4", "TXT5", "TXT8", termination_code="$0D"),
    "2": Fill("Fh", "TXT1", "TXT4"),
    "3": Pack("C1", "C16", "DH1", kind="pack_bits"),
    "4": Unpack("DH1", "C1", "C16", kind="unpack_to_bits"),
}


@pytest.mark.parametrize(
    "text",
    ["abc", "", "\u00b2", "9" * 5000, "0" * 5000 + "9", "-1", "2.0"],
    ids=["abc", "empty", "superscript", "long", "zeros", "negative", "real"],
)
@pytest.mark.parametrize("flag", ["0", "-1", ""])
@pytest.mark.parametrize("tag", _COPY_TAGS[:-1], ids=hex)
@pytest.mark.parametrize("kind", _EACH_TYPE)
def test_a_copy_blob_never_costs_the_rung(kind: str, tag: int, flag: str, text: str) -> None:
    """Whatever text a tag holds, the blob decodes or stays raw with its bytes."""
    tags = _tags(_EACH_TYPE[kind].build_blob())
    assert tags[0x2223] == kind
    stored = [(tags | {0x1221: flag, tag: text})[t] for t in _COPY_TAGS]
    blob = _build_blob("Copy", 0x2721, _COPY_TAGS, stored)
    raw = RawInstruction("Copy", blob, rows=2, sub=2)
    payload = _clipboard(raw)
    with warnings.catch_warnings():
        warnings.simplefilter("error", UndecodedRungWarning)
        warnings.simplefilter("ignore", RefusedFieldWarning)
        warnings.simplefilter("ignore", LegacyEncodingWarning)
        [rung] = decode(payload)
        again = encode(rung)
    [found] = rung.instructions
    if isinstance(found, RawInstruction):
        assert found.blob == blob
        assert again == payload
    else:
        assert isinstance(found, type(_EACH_TYPE[kind])) or tag == 0x2223
    if tag == 0x2223 and text in ("abc", "\u00b2", "2.0"):
        assert isinstance(found, RawInstruction)


def test_a_program_file_fill_with_the_code_00_stays_raw() -> None:
    """The file leaves the code out when it is $00, and stores the set flag alone."""
    [rung] = decode_program(_program_file("5", b"\x21\x12")).rungs
    [found] = [t for t in rung.instructions if not isinstance(t, str)]
    assert isinstance(found, RawInstruction)
    assert found.blob == _fill_blob("5", {0x1221: "-1", 0x1201: "-1"})


def test_a_kept_blob_keeps_the_text_flag() -> None:
    blob = _fill_blob("fh", {0x1201: "-1"})
    assert parse_af_blob(blob).build_blob() == blob


@pytest.mark.parametrize(
    ("source", "dest", "end"),
    [("10h", "TXT[DS1]", ""), ("-5", "TXT1", "TXT2"), ("+5", "TXT1", "TXT2")],
)
def test_a_copy_binary_with_a_termination_code_is_accepted(
    source: str, dest: str, end: str
) -> None:
    copy = Copy(source, dest, convert="to_binary", termination_code="$0D")
    tags = _tags(copy.build_blob())
    assert (tags[0x6077], tags[0x1221], tags[0x3216]) == (end, "-1", "13")
    assert parse_af_blob(copy.build_blob()) == copy
    assert Copy.from_csv_token(copy.to_csv()) == copy


@pytest.mark.parametrize(
    ("value", "click_id"),
    [
        ("10h", "OBJ-023"),
        ("0Fh", "OBJ-023"),
        ("000Fh", "OBJ-023"),
        ("00Ah", "OBJ-023"),
        ("00h", None),
        ("0000h", None),
        ("0Eh", None),
    ],
)
def test_the_id_of_a_fill_of_several_hex_digits(value: str, click_id: str | None) -> None:
    with pytest.raises(FieldError) as raised:
        Fill(value, "TXT1", "TXT4")
    [error] = raised.value.errors
    assert (error.code, error.click_id) == (Code.CONSTANT_OUT_OF_RANGE, click_id)
