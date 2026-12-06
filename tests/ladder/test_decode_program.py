from __future__ import annotations

import dataclasses
import gzip
import importlib
import struct
from pathlib import Path

import pytest

from laddercodec import DecodeError, Undecoded, UndecodedRungWarning, decode
from laddercodec._layout import canonical
from laddercodec.csv import read_csv
from laddercodec.decode import AF_DOWN_WIRE, inspect_cells
from laddercodec.decode_program import (
    _is_trailing_placeholder,
    _parse_header,
    _parse_row_block,
    _parse_row_topology_block,
    _parse_scr_tags,
    _parse_section_entries,
    _parse_wiredown_table,
    _read_scr_string,
    _ScrRow,
    _tag_wire_type,
    _walk_rung_records,
    decode_program,
)
from laddercodec.instructions import from_tags_af, parse_af_blob, parse_condition_blob
from laddercodec.instructions.home import from_tags as home_from_tags
from laddercodec.instructions.math import Math
from laddercodec.instructions.position import from_tags as position_from_tags
from laddercodec.instructions.raw import _decompose_blob, _fields_to_tag_dicts
from laddercodec.instructions.send_receive import (
    _RD_TYPE_CODE,
    _SD_TYPE_CODE,
    Receive,
    Send,
)
from laddercodec.instructions.send_receive import from_tags as send_receive_from_tags
from laddercodec.instructions.timer import Timer
from tests.scr_defaults import fixture_pairs, read_clipboard

decode_program_module = importlib.import_module("laddercodec.decode_program")
_SCR_FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "scr_captures"
_COL_NAMES = {
    idx: chr(ord("A") + idx) if idx < 26 else f"A{chr(ord('A') + idx - 26)}" if idx < 31 else "AF"
    for idx in range(32)
}
_COL_IDX_BY_NAME = {name: idx for idx, name in _COL_NAMES.items()}


def _topology_blocks_by_section(
    scr_data: bytes,
) -> dict[int, object]:
    """Return the topology block of each rung that has instructions, keyed by its section
    index, its position among those rungs."""
    records = _walk_rung_records(scr_data, _parse_header(scr_data))
    return {idx: record.topology for idx, record in enumerate(r for r in records if r.instructions)}


def _load_fixture_pair(name: str):
    scr_data = (_SCR_FIXTURE_DIR / f"{name}.scr").read_bytes()
    clip_data = (_SCR_FIXTURE_DIR / f"{name}.bin").read_bytes()

    clip_result = decode(clip_data)
    clip_rungs = clip_result
    program = decode_program(scr_data)
    return clip_rungs, program.rungs


def _token_to_str(tok) -> str:
    if isinstance(tok, str):
        return tok
    if hasattr(tok, "to_csv"):
        return tok.to_csv()
    return repr(tok)


def _rung_to_lines(rung) -> list[str]:
    return [
        ",".join(_token_to_str(tok) for tok in rung.conditions[row_idx])
        + "|"
        + _token_to_str(rung.instructions[row_idx])
        for row_idx in range(rung.logical_rows)
    ]


def _right_wire_columns(rung, row_idx: int) -> list[int]:
    right_columns: list[int] = []
    for col_idx, tok in enumerate(rung.conditions[row_idx]):
        if tok == "":
            continue
        if isinstance(tok, str):
            if tok in ("-", "T"):
                right_columns.append(col_idx)
            continue
        right_columns.append(col_idx)

    af = rung.instructions[row_idx]
    if af != "":
        right_columns.append(31)

    return right_columns


def _row_block_details(data: bytes, block) -> list[tuple[int, list[tuple[int, int]]]]:
    """Parse the row blocks of a topology block again, as (flag, [(seg, col), ...]) for each
    row block after the first.

    This reads the counted byte framing directly, so that a test can check it without the
    parsed row objects.  It asserts that a column count of 32 (``20 00``) follows the row
    blocks.
    """
    pos = block.start + 2
    first_count = struct.unpack_from("<H", data, pos + 1)[0]
    pos += 3 + first_count * 2
    details: list[tuple[int, list[tuple[int, int]]]] = []
    for _ in range(block.row_word - 1):
        flag = data[pos]
        count = struct.unpack_from("<H", data, pos + 1)[0]
        pos += 3
        entries = [(data[pos + i * 2], data[pos + i * 2 + 1]) for i in range(count)]
        pos += count * 2
        details.append((flag, entries))
    assert data[pos : pos + 2] == b"\x20\x00"
    return details


def _compact_scr_blob(
    class_name: str,
    type_code: int,
    visual_sub_rows: int,
    body: bytes,
) -> bytes:
    class_bytes = class_name.encode("utf-16-le") + b"\x00"
    header = bytearray()
    header.append(len(class_bytes))
    header += class_bytes
    header += type_code.to_bytes(2, "little")
    header += b"\x00" * 6
    header += b"\x01"
    header += b"\x00" * visual_sub_rows
    end_offset = 1 + len(class_bytes) + 2 + 6 + 1 + visual_sub_rows + 4 + len(body)
    header += end_offset.to_bytes(4, "little")
    return bytes(header) + body


def _rebase_compact_scr_blob(blob: bytes, blob_start: int, visual_sub_rows: int) -> bytes:
    """Return ``blob`` with its end offset set to ``blob_start + len(blob)``.

    ``visual_sub_rows`` is the part count that the clipboard would hold.
    """
    rebased = bytearray(blob)
    str_len = rebased[0]
    end_offset_pos = 1 + str_len + 2 + 6 + 1 + visual_sub_rows
    struct.pack_into("<I", rebased, end_offset_pos, blob_start + len(blob))
    return bytes(rebased)


def _compact_scr_string_field(tag: int, value: str) -> bytes:
    encoded = value.encode("utf-16-le") + b"\x00"
    return tag.to_bytes(2, "little") + bytes([len(encoded)]) + encoded


def _compact_scr_byte_field(tag: int, value: int) -> bytes:
    return tag.to_bytes(2, "little") + bytes([value])


def _compact_scr_flag_field(tag: int) -> bytes:
    return tag.to_bytes(2, "little")


def _compact_scr_u16_field(tag: int, value: int) -> bytes:
    return tag.to_bytes(2, "little") + value.to_bytes(2, "little")


def _compact_scr_variant_u16_field(tag: int, entries: dict[int, int]) -> bytes:
    out = bytearray(tag.to_bytes(2, "little"))
    for sub_idx, value in entries.items():
        out += sub_idx.to_bytes(2, "little")
        out += value.to_bytes(2, "little")
    out += (0xFFFF).to_bytes(2, "little")
    return bytes(out)


def _section_instruction_from_token(row: int, col: int, token) -> tuple:
    blob = token.build_blob()
    class_name, type_code, part_count, _extra_bytes, fields = _decompose_blob(blob)
    tags, variant_u16_tags, variant_string_tags = _fields_to_tag_dicts(fields)
    return (
        row,
        col,
        class_name,
        type_code,
        tags,
        part_count,
        variant_u16_tags,
        variant_string_tags,
    )


def test_decode_program_matches_or_topology_fixture():
    clip_rungs, scr_rungs = _load_fixture_pair("or_topology")

    assert len(scr_rungs) == len(clip_rungs)
    assert [_rung_to_lines(r) for r in scr_rungs] == [_rung_to_lines(r) for r in clip_rungs]


def test_parse_scr_tags_handles_compact_math_nickname_flag():
    raw = _compact_scr_blob(
        "Math",
        0x271A,
        1,
        b"".join(
            [
                _compact_scr_string_field(0x6065, "DS124"),
                _compact_scr_string_field(0x61FF, "@ + 200"),
                _compact_scr_string_field(0x6228, "<z_AckAndClearAllAlm_loop> + 200"),
                _compact_scr_string_field(0x6229, "@#+#H200"),
                _compact_scr_string_field(0x61FD, "DS123#+#H200"),
                _compact_scr_byte_field(0x2224, 1),
                (0x6888).to_bytes(2, "little"),
            ]
        ),
    )

    class_name, type_code, tags, variant_u16_tags, variant_string_tags = _parse_scr_tags(
        raw,
        0,
        len(raw),
        1,
    )
    parsed = from_tags_af(
        class_name,
        type_code,
        tags,
        variant_u16_tags,
        variant_string_tags,
    )

    assert parsed == Math(expression="DS123 + 200", dest="DS124", mode="decimal", oneshot=False)


def test_parse_scr_tags_handles_compact_timer_variant_fields():
    raw = _compact_scr_blob(
        "Tmr",
        0x2718,
        2,
        b"".join(
            [
                _compact_scr_string_field(0x6068, "T141"),
                _compact_scr_string_field(0x606A, "DS588"),
                _compact_scr_string_field(0x6069, "TD141"),
                _compact_scr_byte_field(0x21F9, 1),
                _compact_scr_byte_field(0x21FB, 1),
                _compact_scr_variant_u16_field(0x3A05, {0: 8725, 1: 8726}),
                (0x0000).to_bytes(2, "little"),
            ]
        ),
    )

    class_name, type_code, tags, variant_u16_tags, variant_string_tags = _parse_scr_tags(
        raw,
        0,
        len(raw),
        2,
    )
    parsed = from_tags_af(
        class_name,
        type_code,
        tags,
        variant_u16_tags,
        variant_string_tags,
    )

    assert parsed == Timer(
        kind="on_delay",
        done="T141",
        accumulator="TD141",
        preset="DS588",
        unit="Ts",
        retained=True,
    )


#: Out variant blobs CLICK v4 stored in a program file after a Guided Paste.
#: SCR omits zero-valued tags, so the Tms unit index (0x21F9 = 0) is absent.
_SCR_OUT_VARIANT_BLOBS = {
    "timed(C1606,on_acc=TD119,on_preset=1000,unit=Tms)": (
        "07 4f 00 75 00 74 00 00 15 27 00 00 00 00 00 00 01 01 1d 2e 00 00 66 60 0b 43"
        " 00 31 00 36 00 30 00 36 00 00 b3 60 09 31 00 30 00 30 00 30 00 00 b4 60 0b 54"
        " 00 44 00 31 00 31 00 39 00 00 48 22 03 18 32 26 20 00 00"
    ),
    "flasher(C1609,on_acc=TD120,on_preset=1000,off_acc=TD121,off_preset=1000,unit=Tms)": (
        "07 4f 00 75 00 74 00 00 15 27 00 00 00 00 00 00 01 01 ed 35 00 00 66 60 0b 43"
        " 00 31 00 36 00 30 00 39 00 00 b3 60 09 31 00 30 00 30 00 30 00 00 b4 60 0b 54"
        " 00 44 00 31 00 32 00 30 00 00 b5 60 09 31 00 30 00 30 00 30 00 00 b6 60 0b 54"
        " 00 44 00 31 00 32 00 31 00 00 48 22 02 18 32 24 20 00 00"
    ),
}


@pytest.mark.parametrize("expected", list(_SCR_OUT_VARIANT_BLOBS))
def test_scr_out_variant_without_unit_tag_decodes_as_tms(expected: str):
    raw = bytes.fromhex(_SCR_OUT_VARIANT_BLOBS[expected])
    parsed = from_tags_af(*_parse_scr_tags(raw, 0, len(raw), 1))
    assert parsed is not None
    assert parsed.to_csv() == expected


#: A quoted text of 130 characters: the most that CLICK's Compare and Search dialogs accept.
_LONG_TEXT = '"' + "A" * 128 + '"'

#: The blobs that CLICK v4 saved in a program file for a Search and a Compare whose text
#: is ``_LONG_TEXT``. Each length byte ``ff`` is followed by the u16 byte count ``05 01``
#: (261: 130 UTF-16LE characters and one NUL byte). The run of A's is written as an
#: expression. The bytes are the same as the save's.
_SCR_LONG_TEXT_BLOBS = {
    "search": (
        bytes.fromhex(
            "0d 53 00 65 00 61 00 72 00 63 00 68 00 00 22 27 00 00 00 00 00 00 01 01"
            " 98 02 00 00 65 60 ff 05 01"
        )
        + _LONG_TEXT.encode("utf-16-le")
        + bytes.fromhex(
            "00 66 60 09 54 00 58 00 54 00 31 00 00 67 60 0b 54 00 58 00 54 00 31 00 30"
            " 00 00 79 60 09 44 00 53 00 33 00 30 00 00 7a 60 05 43 00 31 00 00 00 00"
        )
    ),
    "compare": (
        bytes.fromhex(
            "0f 43 00 6f 00 6d 00 70 00 61 00 72 00 65 00 00 14 27 00 00 00 00 00 00 01 01"
            " 75 02 00 00 66 60 09 54 00 58 00 54 00 31 00 00 67 60 ff 05 01"
        )
        + _LONG_TEXT.encode("utf-16-le")
        + bytes.fromhex("00 00 00")
    ),
}


def test_scr_search_with_a_long_text_reads_the_tags_after_it():
    from laddercodec.instructions.search import Search

    raw = _SCR_LONG_TEXT_BLOBS["search"]
    parsed = from_tags_af(*_parse_scr_tags(raw, 0, len(raw), 1))
    assert isinstance(parsed, Search)
    assert (parsed.value, parsed.table_start, parsed.table_end) == (_LONG_TEXT, "TXT1", "TXT10")
    assert (parsed.result, parsed.found) == ("DS30", "C1")
    assert parse_af_blob(parsed.build_blob()) == parsed


def test_scr_compare_with_a_long_text_decodes_the_text():
    from laddercodec.instructions import from_tags_condition
    from laddercodec.instructions.comparison import CompareContact

    raw = _SCR_LONG_TEXT_BLOBS["compare"]
    parsed = from_tags_condition(*_parse_scr_tags(raw, 0, len(raw), 1))
    assert parsed == CompareContact(op="==", left="TXT1", right=_LONG_TEXT)
    assert parse_condition_blob(parsed.build_blob()) == parsed


@pytest.mark.parametrize(("left", "right"), [("TXT1", '"A""B"'), ('"A"B"', "TXT1")])
def test_scr_compare_with_a_quote_inside_its_text_decodes_the_text(left: str, right: str):
    from laddercodec.instructions import from_tags_condition
    from laddercodec.instructions.comparison import CompareContact

    body = (
        _compact_scr_string_field(0x6066, left)
        + _compact_scr_string_field(0x6067, right)
        + bytes(3)
    )
    raw = _compact_scr_blob("Compare", 0x2714, 1, body)
    parsed = from_tags_condition(*_parse_scr_tags(raw, 0, len(raw), 1))
    assert parsed == CompareContact(op="==", left=left, right=right)
    assert parse_condition_blob(parsed.build_blob()) == parsed


def _scr_count(byte_count: int, *, long_form: bool) -> bytes:
    """Return a string's byte count in the one-byte form or in the ``ff`` + u16 form."""
    if long_form:
        return b"\xff" + byte_count.to_bytes(2, "little")
    return bytes([byte_count])


# These strings are built from the rule. The count is the number of bytes: the UTF-16LE
# text and one NUL byte. A count of 0xFF or more needs the long form. For a count that
# fits in one byte, the tests check that both forms decode.
@pytest.mark.parametrize(
    ("chars", "long_form"),
    [(63, False), (64, False), (126, False), (63, True), (126, True), (127, True), (500, True)],
)
def test_parse_scr_tags_reads_each_string_length_form(chars: int, long_form: bool):
    text = "B" * chars
    encoded = text.encode("utf-16-le") + b"\x00"
    body = (
        (0x6065).to_bytes(2, "little")
        + _scr_count(len(encoded), long_form=long_form)
        + encoded
        + _compact_scr_string_field(0x6066, "DS1")
        + _compact_scr_byte_field(0x2224, 1)
        + (0x0000).to_bytes(2, "little")
    )
    raw = _compact_scr_blob("Math", 0x271A, 1, body)
    _cls, _type, tags, _v_u16, _v_str = _parse_scr_tags(raw, 0, len(raw), 1)
    assert tags == {0x6065: text, 0x6066: "DS1", 0x2224: "1", 0x0000: ""}


def test_parse_scr_tags_reads_a_long_variant_string():
    """A variant string entry uses the same length forms. This blob is built from the rule."""
    text = "C" * 130
    encoded = text.encode("utf-16-le") + b"\x00"
    short = "X1".encode("utf-16-le") + b"\x00"
    body = (
        (0x6872).to_bytes(2, "little")
        + (0).to_bytes(2, "little")
        + _scr_count(len(encoded), long_form=True)
        + encoded
        + (1).to_bytes(2, "little")
        + _scr_count(len(short), long_form=False)
        + short
        + (0xFFFF).to_bytes(2, "little")
        + _compact_scr_string_field(0x6065, "DS1")
        + (0x0000).to_bytes(2, "little")
    )
    raw = _compact_scr_blob("Drum", 0x271B, 1, body)
    _cls, _type, tags, _v_u16, v_str = _parse_scr_tags(raw, 0, len(raw), 1)
    assert v_str == {0x6872: {0: text, 1: "X1"}}
    assert tags == {0x6065: "DS1", 0x0000: ""}


def test_parse_scr_tags_stops_at_a_long_string_that_runs_past_the_end():
    """This blob is built from the rule."""
    body = (0x6065).to_bytes(2, "little") + _scr_count(0x0105, long_form=True) + b"A\x00" * 8
    raw = _compact_scr_blob("Math", 0x271A, 1, body)
    _cls, _type, tags, _v_u16, _v_str = _parse_scr_tags(raw, 0, len(raw), 1)
    assert tags == {}


def test_parse_scr_tags_ends_the_walk_at_a_long_variant_string_past_the_end():
    """This blob is built from the rule."""
    body = (
        (0x6872).to_bytes(2, "little")
        + (0).to_bytes(2, "little")
        + _scr_count(0x0105, long_form=True)
        + b"C\x00" * 8
    )
    raw = _compact_scr_blob("Drum", 0x271B, 1, body)
    _cls, _type, tags, _v_u16, v_str = _parse_scr_tags(raw, 0, len(raw), 1)
    assert v_str == {0x6872: {}}
    assert tags == {}


def test_parse_scr_tags_stops_at_a_string_past_the_blob_end():
    """A string that ends after the blob's end offset is not read, even when the data
    holds it."""
    body = _compact_scr_string_field(0x6065, "DS1")
    raw = _compact_scr_blob("Math", 0x271A, 1, body)
    _cls, _type, tags, _v_u16, _v_str = _parse_scr_tags(raw, 0, len(raw) - 1, 1)
    assert tags == {}


def test_read_scr_string_returns_none_for_a_cut_off_long_count():
    assert _read_scr_string(b"\xff\x05", 0) is None


def test_parse_header_rejects_a_long_name_count_past_the_end():
    """This header is built from the rule."""
    data = _synthetic_scr([None])
    long_data = data[:0x42] + _scr_count(0x0FFF, long_form=True) + data[0x43:]
    assert len(long_data) < 0x0FFF
    with pytest.raises(DecodeError, match="truncated SCR name or column count"):
        _parse_header(long_data)


def test_parse_header_reads_a_name_in_the_long_length_form():
    """The program name uses the same length forms. This header is built from the rule."""
    data = _synthetic_scr([None])
    name_bytes = "Synth".encode("utf-16-le") + b"\x00"
    assert data[0x42] == len(name_bytes)
    long_data = data[:0x42] + _scr_count(len(name_bytes), long_form=True) + data[0x43:]
    header = _parse_header(long_data)
    assert header.name == "Synth"
    assert header.rungs_start == _parse_header(data).rungs_start + 2


def test_parse_section_entries_accepts_large_instruction_counts():
    blobs: list[bytes] = []
    for idx in range(21):
        raw_blob = _compact_scr_blob(
            "ContactNO",
            0x2711,
            1,
            _compact_scr_string_field(0x6065, f"C{idx + 1}") + (0x0000).to_bytes(2, "little"),
        )
        entry_start = 6 + sum(len(existing) for existing in blobs)
        blob = _rebase_compact_scr_blob(raw_blob, entry_start + 8, 1)
        blobs.append(bytes([1, idx % 31]) + b"\x00" * 6 + blob + b"\x00\x00")

    section = struct.pack("<H", len(blobs)) + struct.pack("<I", 1) + b"".join(blobs)
    parsed = _parse_section_entries(section, 6, 21, len(section))
    assert parsed is not None
    instructions, end_pos = parsed
    assert end_pos == len(section)
    assert [(row, col, name) for row, col, name, *_ in instructions] == [
        (0, idx % 31, "ContactNO") for idx in range(21)
    ]


def test_parse_wiredown_table_uses_explicit_row_indices():
    data = b"\x00\x00" + b"\x05\x00\x02\x03\x04\x05\x06" + b"\x00\x00" * 30
    assert _parse_wiredown_table(data, 0, len(data)) == ({1: (1, 2, 3, 4, 5)}, len(data))


def test_parse_wiredown_table_requires_all_32_columns():
    data = b"\x00\x00" * 31  # one column entry short
    assert _parse_wiredown_table(data, 0, len(data)) is None


def test_parse_row_block_accepts_seg1_first_entry():
    # A continuation row whose first right-wired cell has segment flag 1:
    # `00 01 00 | 01 00` is flag=0, count=1, entry seg=1 col=0.  A parser that
    # expects `00 00` after the count rejects the whole topology block and drops
    # the rung's wires without a warning.
    data = bytes.fromhex("0001000100")
    assert _parse_row_block(data, 0, len(data)) == (_ScrRow(0, ((1, 0),)), 5)


def test_parse_row_block_empty_row():
    data = bytes.fromhex("010000")
    assert _parse_row_block(data, 0, len(data)) == (_ScrRow(1, ()), 3)


def test_parse_row_block_preserves_flags_and_segment_bits():
    # Row flags and the segment of each entry are independent, and neither marks
    # visual row zero.  The first stored row of a topology block, which comes before
    # the grid rows, can have flags 3 and entries.
    data = bytes.fromhex("03 03 00 01 1f 01 00 00 01")
    assert _parse_row_block(data, 0, len(data)) == (
        _ScrRow(3, ((1, 31), (1, 0), (0, 1))),
        9,
    )


@pytest.mark.parametrize(
    "raw",
    [
        "01 01 01",  # u16 count 257, not a count of 1 with ignored padding
        "01 02 00 01 00",  # truncated entries
        "01 02 00 01 00 00 00",  # duplicate column
        "01 01 00 02 00",  # unsupported entry flag
        "04 00 00",  # unsupported row flag
    ],
)
def test_parse_row_block_rejects_invalid_records(raw):
    data = bytes.fromhex(raw)
    assert _parse_row_block(data, 0, len(data)) is None


def test_parse_scr_tags_handles_compact_home_raw_fields():
    raw = _compact_scr_blob(
        "Home",
        0x2734,
        1,
        b"".join(
            [
                _compact_scr_byte_field(0x222D, 1),
                _compact_scr_byte_field(0x222E, 1),
                _compact_scr_string_field(0x6096, "DD101"),
                _compact_scr_string_field(0x6097, ""),
                _compact_scr_string_field(0x609E, ""),
                _compact_scr_string_field(0x609F, "X003"),
                _compact_scr_string_field(0x60A0, ""),
                _compact_scr_string_field(0x609C, "DD102"),
                _compact_scr_string_field(0x609D, "DD103"),
                _compact_scr_byte_field(0x222F, 0),
                _compact_scr_byte_field(0x2230, 255),
                _compact_scr_string_field(0x60A1, "0"),
                _compact_scr_string_field(0x60A3, "C102"),
                _compact_scr_string_field(0x60A4, ""),
                _compact_scr_string_field(0x607B, "C103"),
                _compact_scr_string_field(0x607D, ""),
                _compact_scr_string_field(0x6083, ""),
                _compact_scr_byte_field(0x2232, 0),
                _compact_scr_byte_field(0x2233, 0),
                _compact_scr_u16_field(0x3218, 9739),
                (0x0000).to_bytes(2, "little"),
            ]
        ),
    )

    class_name, type_code, tags, _v_u16, _v_str = _parse_scr_tags(
        raw,
        0,
        len(raw),
        1,
    )
    parsed = home_from_tags(class_name, type_code, tags)

    assert parsed is not None
    assert (
        parsed.to_csv()
        == "raw(Home,0x2734,1,rows=3,sub=3,222d=1,222e=1,6096=DD101,6097=,609e=,609f=X003,60a0=,"
        "609c=DD102,609d=DD103,222f=0,11f5=0,2230=255,60a1=0,60a3=C102,60a4=,607b=C103,"
        "607d=,6083=,2232=0,2233=0,3218=9739,0000=)"
    )


def test_parse_scr_tags_handles_compact_position_raw_fields():
    raw = _compact_scr_blob(
        "Position",
        0x2736,
        1,
        b"".join(
            [
                _compact_scr_byte_field(0x222D, 2),
                _compact_scr_string_field(0x6098, "DD301"),
                _compact_scr_string_field(0x6099, ""),
                _compact_scr_string_field(0x609A, "DD304"),
                _compact_scr_byte_field(0x2206, 0),
                _compact_scr_string_field(0x609B, "DD119"),
                _compact_scr_string_field(0x609C, "DD120"),
                _compact_scr_string_field(0x609D, "DD121"),
                _compact_scr_byte_field(0x222F, 2),
                _compact_scr_byte_field(0x2231, 0),
                _compact_scr_string_field(0x60A2, ""),
                _compact_scr_string_field(0x60A3, "C315"),
                _compact_scr_string_field(0x60A4, ""),
                _compact_scr_string_field(0x607B, "C316"),
                _compact_scr_string_field(0x607D, ""),
                _compact_scr_string_field(0x6083, ""),
                _compact_scr_u16_field(0x3218, 9745),
                (0x0000).to_bytes(2, "little"),
            ]
        ),
    )

    class_name, type_code, tags, _v_u16, _v_str = _parse_scr_tags(
        raw,
        0,
        len(raw),
        1,
    )
    parsed = position_from_tags(class_name, type_code, tags)

    assert parsed is not None
    assert (
        parsed.to_csv()
        == "raw(Position,0x2736,1,rows=3,sub=3,222d=2,6098=DD301,6099=,609a=DD304,2206=0,609b=DD119,"
        "609c=DD120,609d=DD121,222f=2,11f5=0,2231=0,60a2=,60a3=C315,60a4=,607b=C316,"
        "607d=,6083=,3218=9745,0000=)"
    )


def test_topology_row_blocks_match_or_topology_clipboard_columns():
    scr_data = (_SCR_FIXTURE_DIR / "or_topology.scr").read_bytes()
    clip_data = (_SCR_FIXTURE_DIR / "or_topology.bin").read_bytes()

    clip_result = decode(clip_data)
    clip_rungs = clip_result

    topo_map = _topology_blocks_by_section(scr_data)

    for rung_idx, clip_rung in enumerate(clip_rungs):
        if clip_rung.logical_rows < 2:
            continue

        block = topo_map.get(rung_idx)
        assert block is not None
        assert len(block.rows_right_cols) == clip_rung.logical_rows

        expected = [
            sorted(_right_wire_columns(clip_rung, row_idx))
            for row_idx in range(clip_rung.logical_rows)
        ]
        actual = [sorted(cols) for cols in block.rows_right_cols]

        assert actual == expected


def test_row_block_seg_flags_match_clipboard_segment_flags():
    scr_data = (_SCR_FIXTURE_DIR / "or_topology.scr").read_bytes()
    clip_data = (_SCR_FIXTURE_DIR / "or_topology.bin").read_bytes()

    clip_result = decode(clip_data)
    clip_rungs = clip_result

    topo_map = _topology_blocks_by_section(scr_data)

    saw_wrapped_order = False

    for rung_idx, clip_rung in enumerate(clip_rungs):
        if clip_rung.logical_rows < 2:
            continue

        block = topo_map.get(rung_idx)
        assert block is not None

        for row_idx, (_flag, entries) in enumerate(_row_block_details(scr_data, block)):
            ordered_columns = [col for _seg, col in entries]
            expected_columns = _right_wire_columns(clip_rung, row_idx)
            assert set(ordered_columns) == set(expected_columns)

            if not entries:
                continue

            if ordered_columns != sorted(ordered_columns):
                saw_wrapped_order = True

            cell_dumps = inspect_cells(
                clip_data,
                [(rung_idx, row_idx, _COL_NAMES[col_idx]) for col_idx in ordered_columns],
            )
            seg_by_col = {_COL_IDX_BY_NAME[cell.col]: cell.flags[0] for cell in cell_dumps}

            # Each entry's seg byte is that cell's own +0x19 segment flag.
            for seg, col in entries:
                assert seg == seg_by_col[col]

    assert saw_wrapped_order


def test_decode_program_matches_coverage_fixture():
    clip_rungs, scr_rungs = _load_fixture_pair("coverage")

    assert len(clip_rungs) == 114
    assert len(scr_rungs) == 114
    assert [_rung_to_lines(r) for r in scr_rungs] == [_rung_to_lines(r) for r in clip_rungs]


def _strip_blank_tail(lines: list[str]) -> list[str]:
    """Return ``lines`` without the blank rows at its end.  The CSV writer drops the blank
    rows that pad a rung."""
    blank = "," * 30 + "|"
    while lines and lines[-1] == blank:
        lines = lines[:-1]
    return lines


def test_coverage_scr_and_bin_both_match_golden_csv():
    csv_rungs = read_csv(_SCR_FIXTURE_DIR / "coverage.csv")
    clip_rungs, scr_rungs = _load_fixture_pair("coverage")

    csv_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in csv_rungs]
    scr_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in scr_rungs]
    bin_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in clip_rungs]

    assert bin_lines == csv_lines
    assert scr_lines == csv_lines


def test_decode_program_matches_shift_scr_fixture():
    clip_rungs, scr_rungs = _load_fixture_pair("shift_scr")

    assert len(scr_rungs) == len(clip_rungs) == 2
    assert [_rung_to_lines(r) for r in scr_rungs] == [_rung_to_lines(r) for r in clip_rungs]


def test_decode_program_matches_counter_scr_fixture():
    clip_rungs, scr_rungs = _load_fixture_pair("counter_scr")

    assert len(scr_rungs) == len(clip_rungs)
    assert [_rung_to_lines(r) for r in scr_rungs] == [_rung_to_lines(r) for r in clip_rungs]


def test_decode_program_past_256_rungs_matches_clipboard():
    fixture = _SCR_FIXTURE_DIR / "rungs_266"
    clip_rungs = decode(gzip.decompress(fixture.with_suffix(".bin.gz").read_bytes()))
    scr_rungs = decode_program(fixture.with_suffix(".scr").read_bytes()).rungs

    assert len(scr_rungs) == len(clip_rungs) == 266
    assert [_rung_to_lines(r) for r in scr_rungs] == [_rung_to_lines(r) for r in clip_rungs]


def test_decode_program_pin_rows_match_pasted_golden():
    """OR branches under a pin push the later pins down, and SCR stores the rung row of
    each part of the box.

    ``pins.scr`` is CLICK's program file after pasting an older version of the ``pins__v4``
    coverage golden.  In that version, an unused pin's row was not yet moved below the OR
    branches above it.  In ``pins.scr``, rung drum_reset_or3 (index 1) therefore has the two
    Reset branches sharing the unused Jump row, with pin rows (1, 2, 4).  The golden has
    (1, 4, 5).  The test compares every rung but that one.  Recapture ``pins.scr`` to
    compare that rung too.
    """
    golden = _SCR_FIXTURE_DIR.parents[0] / "coverage" / "golden" / "pins__v4.bin"
    clip_rungs = decode(golden.read_bytes())
    assert isinstance(clip_rungs, list)
    scr_rungs = decode_program((_SCR_FIXTURE_DIR / "pins.scr").read_bytes()).rungs

    assert [r.instructions[0].pin_rows for r in scr_rungs] == [  # type: ignore[union-attr]
        (1, 3, 4),
        (1, 2, 4),
        (1, 2, 4),
        (1, 3, 5),
        (1, 3),
        (1, 3),
    ]
    same = [i for i in range(len(clip_rungs)) if i != 1]
    assert [_rung_to_lines(scr_rungs[i]) for i in same] == [
        _rung_to_lines(clip_rungs[i]) for i in same
    ]


def test_send_receive_elided_device_id_defaults():
    """SCR blobs leave out each field that is at its class default, and the default
    device_id differs by class.

    A Send with no 0x320E or 0x60B2 tag has device_id 0, and a Receive with neither tag
    has device_id 1.  A Send at device_id 0 stores neither tag, and a Send at device_id 1
    stores both."""
    # With no 0x2211 tag, the function code is the default: FC05 for a Send and FC01 for
    # a Receive.  Both work on bits, so the addresses are bits.
    base = {
        0x220C: "2",  # protocol: modbus tcp
        0x320F: "2",  # remote_start address type: raw string
        0x6085: "C12",  # remote_start
        0x607E: "C3",  # source / dest
        0x622B: "10.0.0.9",
    }

    send = send_receive_from_tags("SD", _SD_TYPE_CODE, dict(base), {})
    assert isinstance(send, Send)
    assert send.target.device_id == 0

    receive = send_receive_from_tags("RD", _RD_TYPE_CODE, dict(base), {})
    assert isinstance(receive, Receive)
    assert receive.target.device_id == 1

    explicit = dict(base) | {0x320E: "5"}
    send = send_receive_from_tags("SD", _SD_TYPE_CODE, explicit, {})
    receive = send_receive_from_tags("RD", _RD_TYPE_CODE, explicit, {})
    assert send is not None and send.target.device_id == 5
    assert receive is not None and receive.target.device_id == 5


def test_time_drums_synthetic_bin_matches_canonical_csv():
    """The BIN file is not a native clipboard capture.  It was encoded from the CSV as written.

    ``read_csv`` returns the CSV's rungs as CLICK's check draws them, so the test lays out
    the BIN's rungs the same way before it compares them.
    """
    csv_rungs = read_csv(_SCR_FIXTURE_DIR / "time_drums.csv")
    clip_rungs, scr_rungs = _load_fixture_pair("time_drums")

    csv_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in csv_rungs]
    scr_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in scr_rungs]
    bin_lines = [_strip_blank_tail(_rung_to_lines(r)) for r in clip_rungs]
    drawn = [part for rung in clip_rungs for part in canonical(rung) or [rung]]

    assert len(scr_rungs) == len(clip_rungs) == 15
    assert [_strip_blank_tail(_rung_to_lines(r)) for r in drawn] == csv_lines
    # The native SCR file stores wires above later rail rows in rungs 12 and 13, and
    # decoding must keep them.  Those two rungs therefore differ from the generated BIN.
    assert [i for i in range(15) if scr_lines[i] != bin_lines[i]] == [12, 13]


def test_time_drums_scr_drops_stray_pin_row_nop():
    """A drum saved with a stray NOP on its reset row decodes to the drum, a T wire and a
    ``.reset()`` pin.  Decoding drops the stray NOP."""
    from laddercodec.instructions import Drum

    _clip, scr_rungs = _load_fixture_pair("time_drums")
    rung = scr_rungs[14]
    assert isinstance(rung.instructions[0], Drum)
    assert rung.conditions[0][1] == "T"  # column B branch wire preserved
    assert "NOP" not in rung.instructions  # the NOP left over from editing is dropped


@pytest.mark.parametrize("flags", [*range(16), 0x80])
@pytest.mark.parametrize("comment", [None, "first"])
def test_parse_header_uses_numeric_widths_and_independent_flags(flags, comment):
    data = bytearray(_synthetic_scr([comment]))
    widths_pos = 0x43 + data[0x42] + 2
    widths = (300, *([72] * 30), 410)
    struct.pack_into("<32H", data, widths_pos, *widths)
    data[widths_pos + 64] = flags
    header = _parse_header(bytes(data))
    assert header.name == "Synth"
    assert header.prog_idx == 2
    assert header.column_widths == widths
    assert header.display_flags == flags
    assert header.rung_count == 1
    assert header.rungs_start == widths_pos + 67
    assert len(_walk_rung_records(bytes(data), header)) == 1
    program = decode_program(bytes(data))
    assert [r.comment for r in program.rungs] == ([] if comment is None else [comment])


def _synthetic_rtf(text: str) -> bytes:
    return (
        b"{\\rtf1\\ansi\\ansicpg1252\\deff0\\deflang1033"
        b"{\\fonttbl{\\f0\\fnil\\fcharset0 Arial;}}\r\n"
        b"\\viewkind4\\uc1\\pard\\fs20 " + text.encode("ascii") + b"\r\n\\par }\r\n"
    )


def _synthetic_scr(rung_comments: list[str | None]) -> bytes:
    """Build a minimal subroutine SCR of empty rungs with the given comments."""
    buf = bytearray(b"SC-SCR  ")
    buf += b"\x00" * (0x40 - len(buf))
    buf += struct.pack("<H", 2)  # prog_idx (subroutine: no file tail)
    name_bytes = "Synth".encode("utf-16-le") + b"\x00"
    buf.append(len(name_bytes))
    buf += name_bytes
    buf += struct.pack("<H", 32)  # cols_per_row
    buf += struct.pack("<H", 72) * 31 + struct.pack("<H", 144)  # column widths
    buf += b"\x0d" + struct.pack("<H", len(rung_comments))  # display flags, rung count

    for index, comment in enumerate(rung_comments):
        buf += struct.pack("<H", index)  # the rung index, counted from zero
        rtf = _synthetic_rtf(comment) if comment is not None else b""
        buf += struct.pack("<I", len(rtf)) + rtf
        # Two counted rows, the first stored row (flags 3) and one grid row, then the
        # column count 32 and a counted down list for each column
        buf += struct.pack("<H", 2) + b"\x03\x00\x00" + b"\x01\x00\x00"
        buf += b"\x20\x00" + b"\x00" * 64
        buf += b"\x00\x00"  # instr_count = 0 (empty rung)
    return bytes(buf)


def test_decode_program_keeps_comments_for_consecutive_empty_rungs():
    data = _synthetic_scr(["first", "second", "third", None])

    program = decode_program(data)

    # The last record has no comment.  It is a placeholder, and decoding drops it.
    # The empty rungs with comments are real rungs and keep their own comments.
    assert program.name == "Synth"
    assert [r.comment for r in program.rungs] == ["first", "second", "third"]
    assert all(r.logical_rows == 1 for r in program.rungs)


def _framing_marker(data: bytes | bytearray, rung: int, error: str) -> list:
    """Decode *data*, assert that its last rung is the marker that stands for rung *rung* to
    the end, and return the rungs before it."""
    with pytest.warns(UndecodedRungWarning, match=error):
        program = decode_program(bytes(data))
    *decoded, last = program.rungs
    assert len(decoded) == rung
    marker = last.instructions[0]
    assert isinstance(marker, Undecoded)
    assert (marker.rung, marker.row, marker.column) == (rung, None, None)
    assert marker.stop == "return"  # _synthetic_scr is a subroutine
    assert marker.to_the_end is True
    assert "decoding stopped" not in marker.error
    assert program.undecoded == [marker]
    return decoded


def test_corrupt_rung_index_stops_decoding_at_a_marker():
    """When rung 2's index is wrong, decoding cannot confirm where rung 1 ends, so the
    marker starts at rung 1."""
    data = bytearray(_synthetic_scr(["first", "second", "third"]))
    records = _walk_rung_records(bytes(data), _parse_header(data))
    prefix = records[1].topology.end + 2  # after rung 1's section count
    struct.pack_into("<H", data, prefix, 9)

    decoded = _framing_marker(data, 1, "rung index mismatch at 0x[0-9A-F]+: expected 2, got 9")
    assert [r.comment for r in decoded] == ["first"]


def test_topology_row_blocks_match_coverage_clipboard_columns():
    scr_data = (_SCR_FIXTURE_DIR / "coverage.scr").read_bytes()
    clip_rungs, _scr_rungs = _load_fixture_pair("coverage")

    topo_map = _topology_blocks_by_section(scr_data)

    # Rungs whose row-0 block has 31 entries (col A occupied, no AF wire).
    for rung_idx in [58, 70, 71, 72, 75, 76]:
        block = topo_map.get(rung_idx)
        assert block is not None
        assert len(block.rows_right_cols[0]) == 31
        assert len(block.rows_right_cols) == clip_rungs[rung_idx].logical_rows

        expected_rows = [
            sorted(_right_wire_columns(clip_rungs[rung_idx], row_idx))
            for row_idx in range(1, clip_rungs[rung_idx].logical_rows)
        ]
        actual_rows = [sorted(cols) for cols in block.rows_right_cols[1:]]
        assert actual_rows == expected_rows


def test_count_down_topology_blocks_use_uniform_row_blocks():
    """The decoder needs no special case for count_down rungs.  After the first stored row,
    each row block maps to one grid row, whatever its row flags are."""
    scr_data = (_SCR_FIXTURE_DIR / "counter_scr.scr").read_bytes()

    topo_map = _topology_blocks_by_section(scr_data)

    for rung_idx, expected_start, expected_rows in (
        (2, None, [set(), set(range(32)), set()]),
        (3, None, [set(), set(range(32)), set(range(31))]),
        (6, 0xA58, [set(range(7)), set(range(7, 32)), set(range(31))]),
        (7, 0xC93, [set(range(7)), set(range(7)), set(range(7, 32)), set(range(31))]),
    ):
        block = topo_map.get(rung_idx)
        assert block is not None
        if expected_start is not None:
            assert block.start == expected_start
        assert block.row_word == len(expected_rows) + 1
        assert [set(cols) for cols in block.rows_right_cols] == expected_rows


def test_topology_row_block_entries_can_use_wrapped_order():
    """A row block stores its entries in placement order, not in ascending column order.
    These native captures store a row's columns as [6,1,0,3,2,4,5] and [1..31,0]."""
    counter_data = (_SCR_FIXTURE_DIR / "counter_scr.scr").read_bytes()
    counter_map = _topology_blocks_by_section(counter_data)
    block = counter_map[6]
    _flag, entries = _row_block_details(counter_data, block)[0]
    assert [col for _seg, col in entries] == [6, 1, 0, 3, 2, 4, 5]

    coverage_data = (_SCR_FIXTURE_DIR / "coverage.scr").read_bytes()
    coverage_map = _topology_blocks_by_section(coverage_data)
    for rung_idx, wrapped_row in ((48, 0), (49, 1)):
        block = coverage_map[rung_idx]
        _flag, entries = _row_block_details(coverage_data, block)[wrapped_row]
        assert [col for _seg, col in entries] == [*range(1, 32), 0]


def test_rung_walk_yields_a_topology_block_for_every_section():
    """In every SCR fixture, each rung with instructions has a topology block whose first
    stored row has flags 3."""
    for scr_path in sorted(_SCR_FIXTURE_DIR.glob("*.scr")):
        scr_data = scr_path.read_bytes()
        topo_map = _topology_blocks_by_section(scr_data)

        for rung_idx, block in topo_map.items():
            assert block.stored_rows[0].flags == 3, f"{scr_path.name} rung {rung_idx}"


@pytest.mark.parametrize(
    ("scr_path", "clip_path"), fixture_pairs(), ids=lambda path: path.parent.name + "/" + path.stem
)
def test_topology_block_has_a_row_for_each_clipboard_row(scr_path: Path, clip_path: Path):
    """After its first stored row, a rung's topology block has one row for each grid row of
    the same rung in the native clipboard capture."""
    scr_data = scr_path.read_bytes()
    records = _walk_rung_records(scr_data, _parse_header(scr_data))
    # The empty rungs that CLICK keeps below the last programmed rung are not on the
    # clipboard.
    while records and _is_trailing_placeholder(records[-1]):
        records.pop()
    clip_rungs = decode(read_clipboard(clip_path))
    assert len(records) == len(clip_rungs)
    for rung_idx, (record, rung) in enumerate(zip(records, clip_rungs, strict=True)):
        assert len(record.topology.rows_right_cols) == rung.logical_rows, (
            f"{scr_path.name} rung {rung_idx}: row block count mismatch"
        )


def test_tag_wire_type_covers_all_implicit_tags():
    """Every tag constant that a decoder reads has a known wire type.

    The spec tables list only the tags whose wire type is not the default.  String tags
    (0x60xx–0x62xx) are not listed, and ``_parse_scr_tags`` reads them through its default
    path.  This test checks that ``_tag_wire_type`` returns something other than "unknown"
    for every tag that a decoder reads, so that no tag is dropped without notice.
    ``tag_value``, ``tag_int`` and ``tag_flag`` also choose their default by wire type.
    """
    import inspect
    import re

    # Read the whole module of each family, so that the helpers that from_tags calls
    # (_extract_fields, _from_tags_rd, ...) are covered too.
    from laddercodec.instructions import AF_FAMILY_SPECS, CONDITION_FAMILY_SPECS

    modules = {
        inspect.getmodule(spec.from_tags)
        for spec in (*CONDITION_FAMILY_SPECS, *AF_FAMILY_SPECS)
        if spec.from_tags is not None
    }
    source = "\n".join(inspect.getsource(module) for module in modules if module is not None)

    # Extract tag constants from various accessor patterns
    tag_pattern = re.compile(
        r"(?:"
        r"tags\.get\(|"
        r"tag_(?:value|int|flag)\(\s*tags,\s*(?:[^,()]+\bif\b[^,()]+\belse\s+)?|"
        r"variant_strings\.get\(|"
        r"variant_u16\.get\(|"
        r"_raw_field\(|"
        r"_raw_empty_array_fields\("
        r")(0x[0-9A-Fa-f]{4})"
        r"|"
        r"(0x[0-9A-Fa-f]{4})\s+in\s+tags"
    )
    tag_ids: set[int] = set()
    for m in tag_pattern.finditer(source):
        hex_str = m.group(1) or m.group(2)
        tag_ids.add(int(hex_str, 16))

    # 0x0000 is the null terminator, not a real tag
    tag_ids.discard(0x0000)
    # Check the pattern itself.  If it misses an accessor, it finds a handful of tags
    # instead of about 100, and the check below passes without testing anything.
    assert len(tag_ids) > 90, f"accessor pattern found only {len(tag_ids)} tag ids"

    unknowns = sorted(t for t in tag_ids if _tag_wire_type(t) == "unknown")
    assert not unknowns, (
        "Tags used at call sites but _tag_wire_type returns 'unknown':\n"
        + "\n".join(f"  0x{t:04X}" for t in unknowns)
    )


def test_native_time_drums_preserves_rows_above_later_rail_rows():
    program = decode_program((_SCR_FIXTURE_DIR / "time_drums.scr").read_bytes())
    for index, preceding_rows in ((12, 1), (13, 2)):
        rung = program.rungs[index]
        assert rung.logical_rows == 4
        for row in range(preceding_rows):
            assert rung.conditions[row] == ("", "T", *(["-"] * 29))
        assert rung.conditions[preceding_rows] == ("-",) * 31
        # The wires stay in their stored rows, and the drum is on stored row 1.
        assert rung.instructions[0].__class__.__name__ == "Drum"
        assert "NOP" not in rung.instructions


def test_rotate_populated_special_row_is_a_real_record():
    path = _SCR_FIXTURE_DIR.parent / "tumbler/subroutines/Rotate.scr"
    data = path.read_bytes()
    header = _parse_header(data)
    records = _walk_rung_records(data, header)
    assert len(records) == header.rung_count
    block = records[24].topology
    assert block.start == 0x3858
    assert block.stored_rows[0].flags == 3
    assert block.stored_rows[0].right_cols == frozenset(range(32))
    assert block.stored_rows[0].entries[-1] == (0, 31)
    assert block.rows_right_cols == (frozenset(range(32)),)
    assert records[24].instructions == []
    assert records[25].topology.start > block.end


def test_corrupt_topology_is_not_skipped_before_a_valid_rung():
    data = bytearray(_synthetic_scr([None, "must not recover here"]))
    header = _parse_header(data)
    # Write an invalid row count in rung zero.  The framing of the later rung stays valid.
    struct.pack_into("<H", data, header.rungs_start + 6, 0)
    assert _framing_marker(data, 0, "unparseable rung topology") == []
    with pytest.raises(DecodeError, match=r"unparseable rung topology.*\(rung 1\)"):
        _walk_rung_records(bytes(data), header)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_declared_rung_indices_include_zero(index):
    """A wrong index at rung *index* means that decoding cannot confirm the rung before it,
    so the marker starts at that rung.  If the wrong index is at rung 0, no rung comes
    before it, and the marker starts at rung 0."""
    data = bytearray(_synthetic_scr(["a", "b", "c"]))
    header = _parse_header(data)
    records = _walk_rung_records(data, header)
    prefix = header.rungs_start if index == 0 else records[index - 1].topology.end + 2
    struct.pack_into("<H", data, prefix, 42)
    rung = max(index - 1, 0)
    decoded = _framing_marker(
        data, rung, f"rung index mismatch at 0x{prefix:X}: expected {index}, got 42"
    )
    assert [r.comment for r in decoded] == ["a", "b", "c"][:rung]


@pytest.mark.parametrize(
    ("count", "rung", "error"),
    [
        (0, 0, "rung walk ended"),
        (1, 0, "rung walk ended"),
        (2, 1, "rung walk ended"),
        (4, 2, "truncated rung prefix"),
        (256, 2, "truncated rung prefix"),
    ],
)
def test_declared_rung_count_is_enforced(count, rung, error):
    """When the declared rung count does not match the records, decoding cannot confirm the
    last record that it read, and the marker starts at that record."""
    data = bytearray(_synthetic_scr(["a", "b", "c"]))
    header = _parse_header(data)
    struct.pack_into("<H", data, header.rungs_start - 2, count)
    decoded = _framing_marker(data, rung, error)
    assert [r.comment for r in decoded] == ["a", "b", "c"][:rung]


@pytest.mark.parametrize("comments", [["a", "b", None], ["a", None, None, None]])
def test_a_framing_error_drops_trailing_placeholders(comments):
    """When decoding drops the unconfirmed record, it also drops the placeholders before
    it, the empty rungs without a comment.

    The marker then stands for the first of those rungs, and never for a rung after the
    file's last rung.
    """
    data = _synthetic_scr(comments) + b"\x00\x00"
    decoded = _framing_marker(data, 2 if comments[1] else 1, "rung walk ended")
    assert [r.comment for r in decoded] == ["a", "b"][: len(decoded)]


def test_a_section_count_too_low_puts_the_marker_on_its_record(monkeypatch):
    """A section count that is one too low makes its record end early.

    The test lowers the section count of one record at a time.  The prefix of the next
    record then fails to parse, and the marker starts at the record whose count is wrong.
    No rung decodes to a wrong rung.
    """
    data = (_SCR_FIXTURE_DIR / "coverage.scr").read_bytes()
    want = decode_program(data)
    sections: list[tuple[int, int]] = []
    real = decode_program_module._parse_section_entries

    def spy(data, pos, count, limit):
        sections.append((pos, count))
        return real(data, pos, count, limit)

    monkeypatch.setattr(decode_program_module, "_parse_section_entries", spy)
    records = _walk_rung_records(data, _parse_header(data))
    monkeypatch.setattr(decode_program_module, "_parse_section_entries", real)
    with_section = [i for i, r in enumerate(records) if r.instructions]
    assert len(with_section) == len(sections) > 50
    checked = 0
    for (pos, count), index in zip(sections, with_section, strict=True):
        if (
            count < 2
            or index >= len(want.rungs) - 1
            or (index and not records[index - 1].instructions)
        ):
            continue
        damaged = bytearray(data)
        struct.pack_into("<H", damaged, pos - 6, count - 1)
        with pytest.warns(UndecodedRungWarning):
            got = decode_program(bytes(damaged))
        (marker,) = got.undecoded
        assert marker.rung == index
        assert marker.error.startswith("rung index mismatch")
        assert got.rungs[:index] == want.rungs[:index]
        assert len(got.rungs) == index + 1
        checked += 1
    assert checked > 20


def test_truncated_headers_raise_decode_error():
    data = _synthetic_scr([None])
    header = _parse_header(data)
    for end in range(header.rungs_start):
        with pytest.raises(DecodeError):
            decode_program(data[:end])


def test_a_name_that_is_not_utf16_raises_decode_error():
    data = bytearray(_synthetic_scr([None]))
    data[0x43:0x45] = b"\x00\xd8"  # a lone high surrogate
    with pytest.raises(DecodeError, match="SCR name is not UTF-16LE text") as caught:
        decode_program(bytes(data))
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)


def test_truncated_rung_prefixes_stop_decoding_at_a_marker():
    data = _synthetic_scr([None])
    header = _parse_header(data)
    for end in range(header.rungs_start, header.rungs_start + 6):
        assert _framing_marker(data[:end], 0, "truncated rung prefix") == []


def test_down_lists_use_u16_counts_and_validate_row_indices():
    # A high count byte must not be mistaken for fixed padding.
    data = struct.pack("<H", 256) + bytes([1]) * 256
    assert _parse_wiredown_table(data, 0, len(data), 1, 2) == ({0: (0,)}, len(data))
    assert _parse_wiredown_table(data[:-1], 0, len(data) - 1, 1, 2) is None
    for index in (0, 2):
        bad = struct.pack("<H", 1) + bytes([index])
        assert _parse_wiredown_table(bad, 0, len(bad), 1, 2) is None


def test_topology_column_count_is_a_count_not_an_end_marker():
    data = bytes.fromhex("02 00 03 00 00 01 01 00 01 00 01 00 00 00")
    block = _parse_row_topology_block(data, 0)
    assert block is not None
    assert block.column_count == 1
    assert block.end == len(data)
    assert block.rows_right_cols == (frozenset({0}),)
    assert _parse_row_topology_block(data[:-1], 0) is None


@pytest.mark.parametrize(
    "name",
    [
        "coverage",
        "counter_scr",
        "or_topology",
        "shift_scr",
        "time_drum_insert_rows",
        "time_drum_b_column",
    ],
)
def test_native_row_and_entry_flags_map_to_clipboard(name):
    path = _SCR_FIXTURE_DIR / f"{name}.scr"
    data = path.read_bytes()
    binary = path.with_suffix(".bin").read_bytes()
    records = _walk_rung_records(data, _parse_header(data))
    rungs = decode(binary)
    requests = [
        (i, row, col)
        for i, rung in enumerate(rungs)
        for row in range(rung.logical_rows)
        for col in ("A", "B", "AF")
    ]
    for cell in inspect_cells(binary, requests):
        block = records[cell.rung].topology
        stored = block.stored_rows[cell.row + 1]
        col = _COL_IDX_BY_NAME[cell.col]
        entries = {c: seg for seg, c in stored.entries}
        assert cell.raw[0x15] == (stored.flags & 1 if col == 0 else 0)
        assert cell.flags == (
            entries.get(col, 0),
            int(col in entries),
            int(cell.row in block.wiredown.get(col, ())),
        )


def test_native_drum_inserted_rows_keep_the_original_nop_wire(tmp_path):
    """The original row keeps its wire after a drum is placed over it.

    The SCR file and the clipboard capture are native and hold the same program.  Rung 1
    is a plain drum.  Rungs 2 and 3 insert one and two rows above a NOP and then place the
    drum on top.  CLICK shows the horizontal wire at the original row's new position.  The
    SCR file has no separate NOP instruction.  The NOP is the unused AF right wire under
    the drum's span.
    """
    from laddercodec import write_csv
    from laddercodec.instructions import Drum

    base = _SCR_FIXTURE_DIR / "time_drum_insert_rows"
    data = base.with_suffix(".scr").read_bytes()
    binary = base.with_suffix(".bin").read_bytes()
    records = _walk_rung_records(data, _parse_header(data))
    clipboard, scr = _load_fixture_pair(base.name)
    assert scr == clipboard
    assert len(scr) == 3
    assert len(records) == 4  # includes CLICK's trailing empty editor rung

    for wire_row, rung in enumerate(scr):
        record = records[wire_row]
        assert len(record.instructions) == 1
        assert record.instructions[0][:3] == (0, 31, "Drum")
        assert isinstance(rung.instructions[0], Drum)
        assert rung.logical_rows == 4
        assert rung.conditions == tuple(
            ("-",) * 31 if row == wire_row else ("",) * 31 for row in range(4)
        )
        assert "NOP" not in rung.instructions  # dropped because it is under the drum's span
        assert record.topology.wiredown == {}
        for row, stored in enumerate(record.topology.stored_rows[1:]):
            assert stored.flags == int(row == wire_row)
            assert stored.entries == (
                tuple((1, col) for col in range(32)) if row == wire_row else ()
            )

        # A CellDump shows the cell as decoded before the NOP under the drum is dropped.
        drum_cell, wire_af, wire_a = inspect_cells(
            binary,
            [(wire_row, 0, "AF"), (wire_row, wire_row, "AF"), (wire_row, wire_row, "A")],
        )
        assert isinstance(drum_cell.token, Drum)
        assert drum_cell.flags == ((1, 1, 0) if wire_row == 0 else (0, 0, 0))
        assert wire_af.flags == (1, 1, 0)
        assert wire_a.raw[0x15] == 1
        if wire_row:
            assert wire_af.token == "NOP"

    expected_csv = base.with_suffix(".csv").read_text(encoding="utf-8")
    for label, rungs in (("scr", scr), ("clipboard", clipboard)):
        output = tmp_path / f"{label}.csv"
        write_csv(output, rungs, index=True)
        assert output.read_text(encoding="utf-8") == expected_csv


def test_native_drum_branch_above_original_nop_row_is_preserved(tmp_path):
    """Decoding keeps the wires on the rows above a later rail-connected row whose entries
    all have segment 1.  It does not treat them as debris."""
    from laddercodec import write_csv
    from laddercodec.instructions import Drum

    base = _SCR_FIXTURE_DIR / "time_drum_b_column"
    data = base.with_suffix(".scr").read_bytes()
    binary = base.with_suffix(".bin").read_bytes()
    clipboard, scr = _load_fixture_pair(base.name)
    assert scr == clipboard
    assert len(scr) == 1
    rung = scr[0]
    assert rung.logical_rows == 4
    assert rung.conditions == (
        ("", "T", *(["-"] * 29)),
        ("-",) * 31,
        ("",) * 31,
        ("",) * 31,
    )
    assert isinstance(rung.instructions[0], Drum)
    assert rung.instructions[1:] == ("", "", "")

    block = _walk_rung_records(data, _parse_header(data))[0].topology
    upper, original = block.stored_rows[1:3]
    # A rule that deletes rows would match this shape: a nonempty row before a
    # rail-connected row with every segment bit set.  Decoding must keep both rows.
    assert upper.flags == 0
    assert upper.entries == ((0, 1), *tuple((1, col) for col in range(2, 31)))
    assert original.flags == 1
    assert original.entries == tuple((1, col) for col in range(32))
    assert block.wiredown == {1: (0,)}

    upper_b, original_af = inspect_cells(binary, [(0, 0, "B"), (0, 1, "AF")])
    assert upper_b.flags == (0, 1, 1)
    assert original_af.flags == (1, 1, 0)
    assert original_af.token == "NOP"  # the drum covers it in the decoded rung

    for label, rungs in (("scr", scr), ("clipboard", clipboard)):
        output = tmp_path / f"{label}.csv"
        write_csv(output, rungs, index=True)
        assert output.read_text(encoding="utf-8") == base.with_suffix(".csv").read_text(
            encoding="utf-8"
        )


def test_down_wire_in_the_output_column_is_refused(monkeypatch):
    """A down list on column 31 turns the rung into a marker, as the AF down flag does on
    the clipboard.

    Blobs hold absolute offsets, so the test adds the list to the parsed block, not to the
    bytes.
    """
    scr_data = (_SCR_FIXTURE_DIR / "time_drums.scr").read_bytes()
    real = _parse_row_topology_block
    seen = []

    def with_af_down(data, pos, data_len=0):
        block = real(data, pos, data_len)
        seen.append(block)
        if block is None or len(seen) != 2:  # the second rung's block
            return block
        return dataclasses.replace(block, wiredown={**block.wiredown, 31: (0,)})

    want = decode_program(scr_data).rungs
    monkeypatch.setattr(decode_program_module, "_parse_row_topology_block", with_af_down)
    with pytest.warns(UndecodedRungWarning, match="rung 2, row 1 is not decoded"):
        program = decode_program(scr_data)
    assert program.prog_idx == 1  # the main program: the marker acts as end()
    assert program.undecoded == [Undecoded(AF_DOWN_WIRE, 1, 0, 31, "end")]
    marker = program.rungs[1]
    assert marker.comment is not None
    assert marker.comment.splitlines()[0] == f"UNDECODED: CLICK rung 2, row 1: {AF_DOWN_WIRE}"
    assert marker.conditions == (("-",) * 31,)
    # The rungs around it decode as they do without the down list.
    assert program.rungs[:1] + program.rungs[2:] == want[:1] + want[2:]
