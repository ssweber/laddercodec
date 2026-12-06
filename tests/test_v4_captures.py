"""Test the CLICK v4 captures against the comments of their labelled rungs.

Each ``fixtures/v4_captures/<group>.bin`` holds several rungs copied back from CLICK v4.
``scratchpad/click-v4/captures/v4_capture.py`` uses pyrung to build the stubs, the CSV
files that are pasted into CLICK. A labelled rung's comment has this form:

    line 1      the rung id
    line 2..n   every non-empty AF cell, in row order, as laddercodec should decode it

A rung whose AF still decodes to ``raw(...)`` is an expected failure, because laddercodec
does not support it yet. Any other difference fails.

The rungs in these captures have no such comment, and only the blob and layout tests use
them:

- formulas typed straight into CLICK: ``math_typed.bin``, ``math_hex_upper_h.bin``,
  ``math_hex_signed.bin``, ``math_nickname_display.bin``, ``math_unary_plus_pi.bin``,
  ``math_unary_plus_real.bin``, ``math_ranges_x_t.bin``, ``math_ranges_xy_slots.bin``,
  ``math_ranges_xy_slots2.bin``, ``math_ranges_x25_x101.bin``, ``math_real_exponent.bin``,
  ``math_real_point_zero.bin`` and ``math_real_trailing_zero.bin``
- text constants typed in CLICK v4: ``text_blank.bin``, ``text_q.bin``, ``text_tt.bin``,
  ``text_abc.bin``, ``text_dollar_quoted.bin``, ``text_128.bin``, ``text_pointer.bin``,
  ``text_compare.bin`` and ``text_fill_euro.bin``
- debounces with one phase, saved in CLICK v4: ``debounce_one_phase.bin``
- Send and Receive hex addresses typed in CLICK v4: ``comm_hex_address.bin``
- a Call pasted from laddercodec and then saved by its dialog: ``call_index_pasted.bin``
  and ``call_index_dialog_ok.bin``
- fourteen coverage goldens pasted from laddercodec and then saved by their dialogs:
  ``box_height_pasted.bin`` and ``box_height_dialog_ok.bin``
- OR legs under a tall box, pasted from laddercodec's padded layout and then rewritten by
  CLICK's syntax check: ``or_compact_pasted.bin`` and ``or_compact_checked.bin`` (from
  ``or_compact_stub.csv``), and ``r30_tallbox_pasted.bin`` and ``r30_tallbox_checked.bin``
  (from pyrung's ``r30_tallbox.csv``)
- a path drawn down the output column in CLICK v4, copied back before and after its syntax
  check: ``windy_road_pasted.bin`` and ``windy_road_checked.bin``
- a 24-rung layout stub pasted from laddercodec, copied back before and after CLICK's
  syntax check: ``layoutthy_pasted.bin`` and ``layoutthy_checked.bin``. The check refused
  rung 23 and deleted it from the checked copy.
- the 21-rung stub ``layoutq_stub.csv``, pasted and copied back before and after CLICK's
  syntax check: ``layoutq_pasted.bin`` and ``layoutq_checked.bin``. The check refused 9
  rungs and deleted them from the checked copy, and ``tests/test_layout_check.py`` holds
  the errors. Each copy ends with the subroutine's own ``return()`` rung.
- a 20-rung stub of pinned boxes drawn off CLICK's layout, copied back before and after a
  syntax check that accepted every rung: ``layoutq2_pasted.bin`` and
  ``layoutq2_checked.bin``
- ``unpowered_nop_checked.bin``: the ladder golden ``mr-cmt-3rung-multirow``, copied back
  after a syntax check that reported nothing. Its middle rung (``~X002`` to
  ``latch(Y002)``, stubs at A and C, an unwired NOP, a blank row) came back as one row.

``tests/test_layout_check.py`` also uses the layoutthy and layoutq captures.
"""

from __future__ import annotations

import re
import struct
import warnings
from dataclasses import replace
from pathlib import Path

import pytest

import laddercodec
from laddercodec import FieldError, encode, read_csv
from laddercodec._layout import circuit
from laddercodec.binary_helpers import _parse_tagged_fields_verbose
from laddercodec.csv.converter import convert_literal
from laddercodec.csv.parser import parse_csv_file
from laddercodec.csv.writer import decoded_rung_to_rows, write_csv
from laddercodec.decode import Rung, decode, inspect_cells
from laddercodec.instructions import Undecoded, from_tags_af
from laddercodec.instructions.comparison import CompareContact
from laddercodec.instructions.copy import Copy, Fill
from laddercodec.instructions.counter import Counter
from laddercodec.instructions.drum import Drum
from laddercodec.instructions.forloop import Break, Continue
from laddercodec.instructions.math import Math, range_interiors
from laddercodec.instructions.math import from_tags as from_tags_math
from laddercodec.instructions.out_variant import OutVariant
from laddercodec.instructions.raw import RawInstruction, _decompose_blob
from laddercodec.instructions.send_receive import ModbusAddress, Receive, Send
from laddercodec.instructions.shift import Shift
from laddercodec.model import XY_SLOTS
from laddercodec.operands.unchecked import refusals, stored_blob
from laddercodec.undecoded import UndecodedRungWarning
from tests.undecoded_captures import without_marker
from tests.v4_added_tags import V4_ADDED_TAGS

CAPTURE_DIR = Path(__file__).parent / "fixtures" / "v4_captures"
_DECODABLE = without_marker(sorted(CAPTURE_DIR.glob("*.bin")))
COVERAGE_GOLDEN = Path(__file__).parent / "fixtures" / "coverage" / "golden"


def _decode_file(path: Path | bytes) -> list[Rung]:
    """Decode and return the rungs of a capture file, or of bytes already read."""
    return decode(path if isinstance(path, bytes) else path.read_bytes())


def _load_labelled() -> list[tuple[str, Rung]]:
    cases: list[tuple[str, Rung]] = []
    for bin_path in _DECODABLE:
        for rung in _decode_file(bin_path):
            lines = (rung.comment or "").split("\n")
            if len(lines) > 1:
                cases.append((f"{bin_path.stem}:{lines[0]}", rung))
    return cases


_LABELLED = _load_labelled()


@pytest.mark.parametrize("rung", [r for _, r in _LABELLED], ids=[cid for cid, _ in _LABELLED])
def test_rung_decodes_to_its_comment(rung: Rung) -> None:
    expected = (rung.comment or "").split("\n")[1:]
    rows = decoded_rung_to_rows(rung)
    af_tokens = [row[-1] for row in rows if row[0] != "#" and row[-1]]
    if any(token.startswith("raw(") for token in af_tokens):
        pytest.xfail(f"not decoded yet: {af_tokens}")
    slip = _BUILT_DIFFERENTLY.get((rung.comment or "").split("\n")[0])
    if slip:
        expected = [token.replace(*slip) for token in expected]
    assert af_tokens == [_current_spelling(token) for token in expected]


#: Rungs that were built in CLICK with other settings than their comment names. Each rung id
#: maps to (text in the comment, text as built).
_BUILT_DIFFERENTLY: dict[str, tuple[str, str]] = {
    "send__slave_id_ds": ('com_port="cpu2"', 'com_port="cpu3"'),  # built on CPU Port 3
}


def _current_spelling(token: str) -> str:
    """Return the comment token *token* as write_csv spells it.

    The comments are part of the captures, so they keep an older spelling. In it, a
    ``to_text`` Copy names both ``suppress_zero`` and ``exponential``. write_csv writes only
    the option that the source has, and a DF source refuses ``suppress_zero``.
    """
    if token.startswith("copy(") and "to_text(" in token:
        try:
            return Copy.from_csv_token(token).to_csv()
        except FieldError:
            return Copy.from_csv_token(re.sub(r"suppress_zero=[01],", "", token)).to_csv()
    return token


@pytest.mark.parametrize("bin_path", _DECODABLE, ids=lambda p: p.stem)
def test_capture_writes_csv(bin_path: Path, tmp_path: Path) -> None:
    """write_csv's round-trip check passes on every capture without an undecoded marker.

    That includes rungs with ``raw(...)`` boxes of several parts.
    """
    write_csv(tmp_path / f"{bin_path.stem}.csv", _decode_file(bin_path))


def test_drum_pins_below_blank_rows_write_as_checked(tmp_path: Path) -> None:
    """A drum with pins on rows 1, 5 and 6, and with Jump and Jog unused, writes as CLICK's
    syntax check draws it, with pins on rows 1, 2 and 3."""
    rung = _decode_file(CAPTURE_DIR / "layoutq2_pasted.bin")[13]
    checked = _decode_file(CAPTURE_DIR / "layoutq2_checked.bin")[13]
    assert isinstance(rung.instructions[0], Drum)
    assert rung.instructions[0].pin_rows == (1, 5, 6)
    write_csv(tmp_path / "p14.csv", [rung])
    (back,) = read_csv(tmp_path / "p14.csv")
    assert back.instructions[0].pin_rows == (1, 2, 3)
    assert (back.conditions, back.instructions) == (checked.conditions, checked.instructions)


def test_drum_leg_on_unused_pin_row_writes_as_checked(tmp_path: Path) -> None:
    """A Reset OR leg on the row of the unused Jump pin writes as CLICK's check draws it.

    The check moves Jump and Jog down one row.
    """
    (rung,) = [r for c, r in _LABELLED if c == "pins:pins__drum_reset_or3"]
    assert rung.instructions[0].pin_rows == (1, 2, 3)
    write_csv(tmp_path / "or3.csv", [rung])
    (back,) = read_csv(tmp_path / "or3.csv")
    assert back.instructions[0].pin_rows == (1, 3, 4)
    column_a = [getattr(row[0], "operand", row[0]) for row in back.conditions]
    assert column_a == ["C1058", "C1059", "C1060", "", "C1062"]


def test_short_box_round_trips_through_csv(tmp_path: Path) -> None:
    """A box stored 1 row tall decodes as raw, writes ``rows=1,sub=1`` to CSV and re-encodes
    as stored.

    An earlier laddercodec pasted Email, Home, Position and Velocity boxes 1 row tall, and
    CLICK copies them back 1 row tall (``box_height_pasted.bin`` rungs 11-14).
    """
    data = (CAPTURE_DIR / "box_height_pasted.bin").read_bytes()
    rungs = _decode_file(data)
    short = rungs[10:14]
    boxes = [r.instructions[0] for r in short]
    assert all(isinstance(box, RawInstruction) for box in boxes)
    assert [getattr(box, "class_name", None) for box in boxes] == [
        "Email",
        "Home",
        "Position",
        "Velocity",
    ]
    write_csv(tmp_path / "pasted.csv", rungs)
    text = (tmp_path / "pasted.csv").read_text(encoding="utf-8")
    assert text.count(",rows=1,sub=1,") == 4
    back = read_csv(tmp_path / "pasted.csv")
    assert [r.logical_rows for r in back[10:14]] == [1, 1, 1, 1]
    assert [r.instructions for r in back[10:14]] == [r.instructions for r in short]
    again = encode(back)
    assert again == encode(rungs)
    for i, box in zip(range(10, 14), boxes, strict=True):
        assert _af_box(again, i) == _af_box(data, i) == (1, 1, 1)
        # Compare only the cell header and the blob. The dump of the last cell runs on into
        # the capture's trailing bytes.
        end = 0x25 + len(box.build_blob())
        (ours,) = inspect_cells(again, [(i, 0, "AF")])
        (native,) = inspect_cells(data, [(i, 0, "AF")])
        assert ours.raw[:end] == native.raw[:end], i + 1


# ---------------------------------------------------------------------------
# Math blobs CLICK wrote itself (typed or re-saved in the editor)
# ---------------------------------------------------------------------------

_SLOT_TAGS = (0x6888, 0x688C)

#: (file, rung index) of each Math whose blob CLICK's editor wrote. The other rungs of
#: math.bin still hold the text that laddercodec pasted.
_NATIVE_MATH = [
    *(("math.bin", i) for i in range(17, 23)),  # math__abs_ds .. math__rand_hex
    ("math_typed.bin", 0),  # RAND ( 1 , 10 ) + DS1
    ("math_typed.bin", 1),  # MAX ( DS1 : DS3 ) + SUM ( DS5 : DS8 )
    # Negative operands, all typed in CLICK. CLICK stores ( -5 ) as H-5 and ( -2.5 ) as
    # F-2.5. Rung 8, DS401 * ( - DS402 ), fails CLICK's check even when typed, but its
    # fields still match. The file is in retyped/, outside the labelled-rung test, because
    # retyping changed some results and comments. Its rung comments do not name the token.
    *(("retyped/math_neg.bin", i) for i in range(12)),
    # Typed XD/YD operands: XD0, XD0u, YD1, then MAX ( XD0 : XD3 ).
    *(("retyped/math_xd.bin", i) for i in range(4)),
    # The copy-back of the math_operands stub. Only these rungs were typed. They have more
    # than 500 range interiors (the addresses between a range's ends), up to the 5496 of
    # SUM ( DS1 : DS4500 ) + SUM ( DD1 : DD1000 ).
    *(("retyped/math_wide.bin", i) for i in range(17, 21)),
    # Typed DS1 + ( +5 ) and PI ( 2 ). The comments of the rungs after them name formulas
    # that the dialog refused.
    ("math_unary_plus_pi.bin", 0),
    ("math_unary_plus_pi.bin", 1),
    ("math_unary_plus_real.bin", 0),  # DS1 + ( +2.5 ), result DF1: stored F+2.5
    # Typed T, TD, X and Y ranges. The X and Y ranges cross the gaps in the point numbers
    # between slots (C2-03CPU, no I/O modules).
    # The other rungs of these files hold ranges laddercodec refuses (REFUSED_XY_RANGES).
    ("math_ranges_x_t.bin", 0),  # SUM ( T1 : T5 )
    ("math_ranges_x_t.bin", 1),  # MAX ( TD1 : TD5 )
    ("math_ranges_x_t.bin", 3),  # SUM ( X001 : X101 )
    ("math_ranges_xy_slots.bin", 0),  # SUM ( X001 : X116 )
    ("math_ranges_xy_slots2.bin", 0),  # SUM ( X001 : X021 )
    ("math_ranges_xy_slots2.bin", 1),  # SUM ( X025 : X026 )
    ("math_ranges_xy_slots2.bin", 3),  # SUM ( X101 : X201 )
    ("math_ranges_xy_slots2.bin", 4),  # SUM ( Y001 : Y116 )
]


def _blob_fields(blob: bytes) -> tuple[list[tuple[int, str]], dict[tuple[int, int], str]]:
    """Return a Math blob's header fields in order, and its filled slots keyed by tag and index."""
    start = blob.index("Math".encode("utf-16-le") + b"\x00\x00") + 10
    count = struct.unpack_from("<I", blob, start + 6)[0]
    fields, _ = _parse_tagged_fields_verbose(blob, start + 10, count)
    header = [(tag, value) for tag, _, value in fields if tag not in _SLOT_TAGS]
    slots = {
        (tag, struct.unpack("<I", sentinel)[0]): value
        for tag, sentinel, value in fields
        if tag in _SLOT_TAGS and value
    }
    return header, slots


def _native_math_blobs(path: Path) -> list[bytes]:
    buf = path.read_bytes()
    needle = "Math".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    return [
        buf[s : (starts[k + 1] if k + 1 < len(starts) else len(buf))] for k, s in enumerate(starts)
    ]


@pytest.mark.parametrize(("file", "index"), _NATIVE_MATH, ids=[f"{f}:{i}" for f, i in _NATIVE_MATH])
def test_math_blob_fields_match_native(file: str, index: int) -> None:
    """Every field that CLICK writes matches, except the number of empty slots.

    CLICK v4 copies back 5000 reserved slots.
    """
    path = CAPTURE_DIR / file
    rung = _decode_file(path)[index]
    math = next(token for token in rung.instructions if isinstance(token, Math))
    native_header, native_slots = _blob_fields(_native_math_blobs(path)[index])
    header, slots = _blob_fields(math.build_blob())
    assert header == native_header
    assert slots == native_slots


def test_math_hex_upper_h_capture() -> None:
    """The hex formula ``DH1 + 7H`` typed in CLICK v4 decodes to ``7h``, as CLICK stores it.

    The capture is ``math_hex_upper_h.bin``. A Math built by hand from ``7H`` equals the
    decoded one and writes CLICK's blob.
    """
    path = CAPTURE_DIR / "math_hex_upper_h.bin"
    (rung,) = _decode_file(path)
    rows = decoded_rung_to_rows(rung)
    assert [row[-1] for row in rows if row[0] != "#" and row[-1]] == ["math(DH1 + 7h,DH1,mode=hex)"]
    typed = Math("DH1 + 7H", "DH1", mode="hex")
    assert rung.instructions[0] == typed
    blob = typed.build_blob()
    assert _native_blob(path.read_bytes(), "Math", len(blob)) == blob


#: Remote address text (0x6085) and its type (0x320F), 1 for hex.
_HEX_ADDRESS_TAGS = (0x6085, 0x320F)


@pytest.mark.parametrize(
    ("index", "typed", "stored"),
    [
        (0, "0H", "0h"),
        (1, "0FFFEh", "FFFEh"),
        (2, "0000Fh", "Fh"),
        (3, "ffeh", "FFEh"),
        (4, "0H", "0h"),
        (5, "0FFFEh", "FFFEh"),
    ],
)
def test_comm_hex_address_capture(index: int, typed: str, stored: str) -> None:
    """Hex remote addresses typed in CLICK v4 for Send and Receive decode as CLICK stores them.

    The capture is ``comm_hex_address.bin``. CLICK stores uppercase digits without leading
    zeros and a lowercase ``h``. The instruction built from the typed text equals the
    decoded one and writes CLICK's address fields. The test does not compare the rest of
    the blob. CLICK keeps an old TCP IP address in an RTU target, and it writes one 0x6889
    field for each pin row. The encoder does neither.
    """
    path = CAPTURE_DIR / "comm_hex_address.bin"
    rung = _decode_file(path)[index]
    native = rung.instructions[0]
    assert isinstance(native, Send if index < 4 else Receive)
    assert native.remote_start.address == stored
    built = replace(native, remote_start=ModbusAddress(typed, "holding"))
    assert built == native
    blob = built.build_blob()
    buf = path.read_bytes()
    starts = [m.start() for m in re.finditer(re.escape(blob[:40]), buf)]
    assert len(starts) == (4 if index < 4 else 2)  # four Sends, two Receives
    at = starts[index % 4]
    got = _decompose_blob(buf[at : at + len(blob)])
    want = _decompose_blob(blob)
    assert got[:3] == want[:3]
    for tag in _HEX_ADDRESS_TAGS:
        assert [f for f in got[4] if f[0] == tag] == [f for f in want[4] if f[0] == tag]


def test_math_unary_plus_and_pi_capture() -> None:
    """``DS1 + ( +5 )`` and ``PI ( 2 )``, typed in CLICK v4, decode as typed.

    The capture is ``math_unary_plus_pi.bin``. CLICK joins the ``+`` to its constant
    (``H+5``) and keeps ``PI ( 2 )`` in call form (``PI#(#H2#)``). The later rungs are NOPs
    whose comments name formulas that the dialog refused. ``tests/ladder/test_math_grammar.py``
    checks that laddercodec refuses each one.
    """
    rungs = _decode_file(CAPTURE_DIR / "math_unary_plus_pi.bin")
    afs = [
        row[-1]
        for rung in rungs[:2]
        for row in decoded_rung_to_rows(rung)
        if row[0] != "#" and row[-1]
    ]
    assert afs == ["math(DS1 + ( +5 ),DS1,mode=decimal)", "math(PI ( 2 ),DS1,mode=decimal)"]
    assert rungs[0].instructions[0] == Math("DS1 + ( + 5 )", "DS1")
    assert rungs[1].instructions[0] == Math("PI ( 2 )", "DS1")


def test_math_nickname_display_capture() -> None:
    """``<Test Nickname> + 1``, typed in CLICK v4 with that nickname on DS3, decodes to
    ``DS3 + 1``.

    The capture is ``math_nickname_display.bin``. CLICK keeps the nickname only in the
    display text. The formula holds ``DS3``, so the capture decodes to the address.
    """
    (rung,) = _decode_file(CAPTURE_DIR / "math_nickname_display.bin")
    rows = decoded_rung_to_rows(rung)
    assert [row[-1] for row in rows if row[0] != "#" and row[-1]] == [
        "math(DS3 + 1,DS1,mode=decimal)"
    ]


def test_math_hex_signed_capture() -> None:
    """``DH1 + ( -Ah )``, typed in a hex Math in CLICK v4, decodes to ``DH1 + ( - Ah )``.

    The capture is ``math_hex_signed.bin``. CLICK shows the formula again as ``( - Ah )``
    and stores ``DH1#+#(#-#UH10#)``, with the sign as its own token. A Math built from the
    typed text equals the decoded one, and its blob fields match CLICK's.
    """
    path = CAPTURE_DIR / "math_hex_signed.bin"
    (rung,) = _decode_file(path)
    rows = decoded_rung_to_rows(rung)
    assert [row[-1] for row in rows if row[0] != "#" and row[-1]] == [
        "math(DH1 + ( - Ah ),DH1,mode=hex)"
    ]
    typed = Math("DH1 + ( -Ah )", "DH1", "hex")
    assert rung.instructions[0] == typed
    # CLICK v4 copies back 5000 reserved slots, so compare the fields and filled slots only.
    native_header, native_slots = _blob_fields(_native_math_blobs(path)[0])
    header, slots = _blob_fields(typed.build_blob())
    assert header == native_header
    assert slots == native_slots


#: The four formula tags of a Math blob: the display template, the display formula, the
#: internal template and the internal formula.
_FORMULA_TAGS = (0x61FF, 0x6228, 0x6229, 0x61FD)

#: Decimal Maths with a real constant, typed in CLICK v4 after a Contact X001, each with
#: result DF1: (file, typed formula, the Math's CSV, and each real whose stored text differs
#: from laddercodec's, as (CLICK's text, laddercodec's text)).
_REAL_TEXT_CAPTURES = [
    (
        "math_real_point_zero.bin",
        "3.0E+38 / DF2",
        "math(3E+38 / DF2,DF1,mode=decimal)",
        [("3.0E+38", "3E+38")],
    ),
    (
        "math_real_trailing_zero.bin",
        "DF2 * ( -2.5 ) + 1.50",
        "math(DF2 * ( -2.5 ) + 1.5,DF1,mode=decimal)",
        [("1.50", "1.5")],
    ),
    # CLICK stores 1.2345E-04 as 0.00012345, which is the text that laddercodec writes.
    ("math_real_exponent.bin", "DF2 + 1.2345E-04", "math(DF2 + 1.2345E-04,DF1,mode=decimal)", []),
]


@pytest.mark.parametrize(
    ("file", "typed", "csv_text", "differs"),
    _REAL_TEXT_CAPTURES,
    ids=[c[0] for c in _REAL_TEXT_CAPTURES],
)
def test_math_real_text_capture_writes_click_blob(
    file: str, typed: str, csv_text: str, differs: list[tuple[str, str]]
) -> None:
    """A decoded Math writes back each real constant in the text that CLICK stored.

    The Math holds laddercodec's form of each real, and it equals the Math built from the
    typed formula. While the Math is unchanged, ``encode()`` writes CLICK's Math blob,
    reserved slots included. When CLICK stores each real in the text that laddercodec
    writes, the Math keeps no blob, and its fields match CLICK's. A changed Math is built
    afresh.
    """
    path = CAPTURE_DIR / file
    data = path.read_bytes()
    rungs = _decode_file(data)
    (math,) = [t for t in rungs[0].instructions if isinstance(t, Math)]
    built = Math(typed, "DF1")
    assert math.to_csv() == csv_text
    assert math == built
    blob = math.build_blob()
    assert _blob_fields(blob) == _blob_fields(_native_math_blobs(path)[0])
    if differs:
        assert stored_blob(math) is not None
        assert _native_blob(encode(rungs), "Math", len(blob)) == _native_blob(
            data, "Math", len(blob)
        )
        # The kept blob is CLICK's, with CLICK v4's 5000 reserved slots.
        assert len(_decompose_blob(blob)[4]) == 9 + 500 + 5000 + 1
        kept = dict(_blob_fields(blob)[0])
        ours = dict(_blob_fields(built.build_blob())[0])
        for click_text, our_text in differs:
            for tag in _FORMULA_TAGS:
                assert click_text in kept[tag]
                assert click_text not in ours[tag] and our_text in ours[tag]
    else:
        assert stored_blob(math) is None
    [back] = decode(encode(rungs))
    assert back.instructions == rungs[0].instructions
    changed = laddercodec.replace(math, dest="DF3")
    assert stored_blob(changed) is None
    assert changed.build_blob() == Math(typed, "DF3").build_blob()


@pytest.mark.parametrize(("typed", "display"), [("0fH", "Fh"), ("EH", "Eh"), ("fh", "Fh")])
def test_math_hex_constant_display_form(typed: str, display: str) -> None:
    assert Math(f"DH1 + {typed}", "DH1", "hex").expression == f"DH1 + {display}"


def test_math_with_nickname_display_text_decodes_as_raw() -> None:
    """A Math blob with an empty template and internal formula decodes as raw.

    Only its display text is left, and that text holds a nickname. Both ``from_tags``
    functions return None for it.
    """
    tags = {0x6065: "DS1", 0x61FF: "", 0x61FD: "", 0x6228: "<Test Nickname> + 1", 0x3218: "8451"}
    assert from_tags_math("Math", 0x271A, tags) is None
    assert from_tags_af("Math", 0x271A, tags) is None


@pytest.mark.parametrize("expression", ["<Test Nickname> + 1", "DS1 + <FOO>", "<my 7H >"])
def test_math_refuses_a_nickname(expression: str) -> None:
    with pytest.raises(FieldError, match="Math.expression.*nickname"):
        Math(expression, "DS1")


def _points(bank: str, *runs: tuple[int, int]) -> list[str]:
    return [f"{bank}{n:03d}" for first, last in runs for n in range(first, last + 1)]


#: Each X and Y range in the range captures, as (file, rung, formula, the reserved slots
#: (tag 0x688C) that CLICK wrote). Each was typed in CLICK v4 on a C2-03CPU with no I/O
#: modules, with DS1 as the result. CLICK fills the slots from index 0 with no empty slot
#: between them, and leaves the slots after them empty. No list holds X017..X020 or
#: X037..X100. An end in the option slot (21-36) stops the list early (X001 : X036 ends at
#: X031). A range that starts at X021 lists X021 itself, and X025 : X027 lists X022.
_NATIVE_XY_LISTS = [
    ("math_ranges_x_t.bin", 2, "SUM ( X001 : X036 )", _points("X", (2, 16), (21, 31))),
    ("math_ranges_x_t.bin", 3, "SUM ( X001 : X101 )", _points("X", (2, 16), (21, 36))),
    (
        "math_ranges_xy_slots.bin",
        0,
        "SUM ( X001 : X116 )",
        _points("X", (2, 16), (21, 36), (101, 115)),
    ),
    (
        "math_ranges_xy_slots.bin",
        1,
        "SUM ( X021 : X116 )",
        _points("X", (21, 36), (101, 115)),
    ),
    ("math_ranges_xy_slots.bin", 2, "SUM ( X001 : X032 )", _points("X", (2, 16), (21, 27))),
    ("math_ranges_xy_slots.bin", 3, "SUM ( X005 : X036 )", _points("X", (6, 16), (21, 31))),
    ("math_ranges_xy_slots.bin", 4, "SUM ( Y001 : Y036 )", _points("Y", (2, 16), (21, 31))),
    ("math_ranges_xy_slots2.bin", 0, "SUM ( X001 : X021 )", _points("X", (2, 16))),
    ("math_ranges_xy_slots2.bin", 1, "SUM ( X025 : X026 )", []),
    ("math_ranges_xy_slots2.bin", 2, "SUM ( X025 : X027 )", ["X022"]),
    ("math_ranges_xy_slots2.bin", 3, "SUM ( X101 : X201 )", _points("X", (102, 116))),
    (
        "math_ranges_xy_slots2.bin",
        4,
        "SUM ( Y001 : Y116 )",
        _points("Y", (2, 16), (21, 36), (101, 115)),
    ),
    ("math_ranges_x25_x101.bin", 0, "SUM ( X025 : X101 )", _points("X", (22, 36))),
]
_XY_IDS = [f"{f}:{i}" for f, i, _, _ in _NATIVE_XY_LISTS]

#: The ranges above that laddercodec refuses. A range is refused if an end is in the option
#: slot (21-36), unless it runs from the CPU slot to 21, covers one point, or covers two
#: points numbered one apart. These are the ranges whose stored list is not the points
#: between their ends. tests/ladder/test_math_grammar.py reads this set for the stored
#: formulas that it expects laddercodec to refuse.
REFUSED_XY_RANGES = frozenset(
    {
        "SUM ( X001 : X036 )",
        "SUM ( X021 : X116 )",
        "SUM ( X001 : X032 )",
        "SUM ( X005 : X036 )",
        "SUM ( Y001 : Y036 )",
        "SUM ( X025 : X027 )",
        "SUM ( X025 : X101 )",
    }
)


def xy_range_message(formula: str) -> str:
    """Return the text of a refusal that follows the range.

    The text names the ends in 021-036, then gives a range that the option slot takes.
    """
    function, start, end = formula.split()[0], formula.split()[2], formula.split()[4]
    bank = start[0]
    ends = [e for e in (start, end) if 21 <= int(e[1:]) <= 36]
    named = f"{ends[0]} is" if len(ends) == 1 else f"{ends[0]} and {ends[1]} are"
    return (
        f"is refused: {named} in the option slot ({bank}021-{bank}036). In the option slot, "
        "write a range of one point or of two points next to each other, such as "
        f"{function} ( {bank}025 : {bank}026 )."
    )


def _points_between(formula: str) -> list[str]:
    """Return the X or Y points strictly between the ends of ``SUM ( A : B )``."""
    start, end = formula.split()[2], formula.split()[4]
    low, high = int(start[1:]), int(end[1:])
    return [
        f"{start[0]}{n:03d}"
        for first, last in XY_SLOTS
        for n in range(first, last + 1)
        if low < n < high
    ]


@pytest.mark.parametrize(("file", "index", "formula", "expected"), _NATIVE_XY_LISTS, ids=_XY_IDS)
def test_math_xy_range_lists_in_capture(
    file: str, index: int, formula: str, expected: list[str]
) -> None:
    """CLICK's stored slot list matches the recorded list, and ``range_interiors`` gives it."""
    header, slots = _blob_fields(_native_math_blobs(CAPTURE_DIR / file)[index])
    assert dict(header)[0x6228] == formula
    listed = [value for (tag, _), value in sorted(slots.items()) if tag == 0x688C]
    assert listed == expected
    assert {key for key in slots if key[0] == 0x688C} == {(0x688C, i) for i in range(len(expected))}
    assert range_interiors(formula) == expected


@pytest.mark.parametrize(("file", "index", "formula", "expected"), _NATIVE_XY_LISTS, ids=_XY_IDS)
def test_math_xy_range_refused_for_an_option_slot_end(
    file: str, index: int, formula: str, expected: list[str]
) -> None:
    """laddercodec refuses exactly the captured ranges whose stored list is not the points
    between their ends.

    A rung with a refused range decodes as that Math, and the Math keeps the refusal. It
    writes the blob that CLICK stored. ``laddercodec.replace`` raises the refusal for a copy
    that changes a field. A range that is not refused decodes as a Math with no refusal.
    """
    assert (formula in REFUSED_XY_RANGES) == (expected != _points_between(formula))
    path = CAPTURE_DIR / file
    rung = _decode_file(path)[index]
    af = rung.instructions[0]
    if formula not in REFUSED_XY_RANGES:
        assert af == Math(formula, "DS1")
        assert not refusals(af)
        return
    match = f"^Math.expression: {re.escape(formula)} {re.escape(xy_range_message(formula))}$"
    with pytest.raises(FieldError, match=match):
        Math(formula, "DS1")
    assert isinstance(af, Math)
    assert (af.expression, af.dest) == (formula, "DS1")
    (error,) = refusals(af)
    assert re.search(match, str(error))
    blob = af.build_blob()
    native = _native_math_blobs(path)[index]
    # The whole blob: 5510 fields, terminator included.
    assert blob == native[: len(blob)]
    assert _blob_fields(blob) == _blob_fields(native)
    assert blob in encode(rung)
    with pytest.raises(FieldError, match=match):
        laddercodec.replace(af, oneshot=not af.oneshot)


@pytest.mark.parametrize("index", range(17, 21))
def test_math_wider_than_500_interiors_uses_clicks_capacity(index: int) -> None:
    """A Math with more than 500 range interiors writes CLICK's whole blob, slot count included.

    CLICK's limit is 5000 slots.
    """
    path = CAPTURE_DIR / "retyped" / "math_wide.bin"
    math = next(t for t in _decode_file(path)[index].instructions if isinstance(t, Math))
    blob = math.build_blob()
    assert _native_math_blobs(path)[index].startswith(blob)
    assert struct.unpack_from("<I", blob, 16)[0] == 5510


def test_out_variant_blobs_match_native() -> None:
    """Every toggle/debounce/flasher/timed CLICK wrote re-encodes to the same blob bytes."""
    buf = (CAPTURE_DIR / "out.bin").read_bytes()
    variants = [
        token
        for rung in _decode_file(CAPTURE_DIR / "out.bin")
        for token in rung.instructions
        if isinstance(token, OutVariant)
    ]
    needle = "Out".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    assert len(variants) == len(starts) == 18
    for variant, start in zip(variants, starts, strict=True):
        blob = variant.build_blob()
        assert buf[start : start + len(blob)] == blob, variant.to_csv()


def test_time_event_drum_blobs_match_native() -> None:
    """Every time & event drum CLICK wrote re-encodes field for field.

    0x428A is the constant-preset mask: -1, except -2 for drum__te_ds (step 0 is DS1301).
    """
    buf = (CAPTURE_DIR / "drum.bin").read_bytes()
    drums = [
        token
        for rung in _decode_file(CAPTURE_DIR / "drum.bin")
        for token in rung.instructions
        if isinstance(token, Drum)
    ]
    needle = "Drum".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    checked = 0
    for drum, start in zip(drums, starts, strict=True):
        if drum.kind != "time_event_drum":
            continue
        blob = drum.build_blob()
        *head, native_fields = _decompose_blob(buf[start : start + len(blob)])
        *encoded_head, fields = _decompose_blob(blob)
        assert encoded_head == head
        assert fields == native_fields, drum.to_csv()
        checked += 1
    assert checked == 5


def test_drum_func_codes_match_native() -> None:
    """A drum numbers the function codes of its enabled pins one after another.

    ``drum_jog.bin`` holds three drums, each reopened and closed with OK in CLICK v4: an
    event drum with Reset and Jog, a time drum (ms) with Reset and Jog, and an event drum
    with Reset and Jump. With Jump off, Jog gets the code that Jump would have had (8496,
    8460). The next code up passes a paste but fails v4's check with C000A.
    """
    buf = (CAPTURE_DIR / "drum_jog.bin").read_bytes()
    drums = [r.instructions[0] for r in _decode_file(CAPTURE_DIR / "drum_jog.bin")]
    needle = "Drum".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    codes = []
    for drum, start in zip(drums, starts, strict=True):
        assert isinstance(drum, Drum)
        *_, native_fields = _decompose_blob(buf[start:])
        *_, fields = _decompose_blob(drum.build_blob())
        native = [f for f in native_fields if f[0] == 0x3A05]
        assert [f for f in fields if f[0] == 0x3A05] == native, drum.to_csv()
        codes.append([f[2] for f in native])
    assert codes == [
        ["8494", "8495", "0", "8496"],
        ["8458", "8459", "0", "8460"],
        ["8491", "8492", "8493", "0"],
    ]


#: The row of each pin in pins.bin, which was built in CLICK from ``stubs/pins.csv``.
#: drum_reset_or3 was built as C1059 OR (C1060 AND C1061). Its one leg row is the row of the
#: unused Jump pin.
_PIN_ROWS = {
    "pins__drum_reset_or": (1, 3, 4),
    "pins__drum_reset_or3": (1, 2, 3),
    "pins__drum_jump_or": (1, 2, 4),
    "pins__drum_all_or": (1, 3, 5),
    "pins__count_up_down_or": (1, 3),
    "pins__shift_clock_or": (1, 3),
}


def _af_cell_shape(data: bytes, rung: int) -> tuple[int, int, bytes]:
    """Return ``(+0x09 rows spanned, +0x0A sub-rows, part bytes)`` of *rung*'s row 0 AF cell."""
    cell = inspect_cells(data, [(rung, 0, "AF")])[0]
    _, _, _, extra, _ = _decompose_blob(cell.raw[0x25:-0x10])
    return cell.raw[0x09], cell.raw[0x0A], extra


def test_pin_rows_reencode_like_native() -> None:
    """OR legs under a pin push the later pins down, and the AF cell encodes as CLICK's.

    The part bytes hold each pin's row, +0x09 grows to the last pin's row + 1, and +0x0A
    keeps the box's base height.
    """
    native = (CAPTURE_DIR / "pins.bin").read_bytes()
    rungs = _decode_file(CAPTURE_DIR / "pins.bin")
    assert len(rungs) == len(_PIN_ROWS)
    encoded = encode(rungs)
    for index, rung in enumerate(rungs):
        rung_id = (rung.comment or "").split("\n")[0]
        af = rung.instructions[0]
        assert isinstance(af, (Counter, Drum, Shift))
        assert af.pin_rows == _PIN_ROWS[rung_id], rung_id
        assert _af_cell_shape(encoded, index) == _af_cell_shape(native, index), rung_id


def test_pin_rows_from_pyrung_csv() -> None:
    """pyrung's export puts each pin under its legs, and it reads back with CLICK's pin rows."""
    rungs = read_csv(COVERAGE_GOLDEN / "pins__v4.csv")
    for rung in rungs:
        rung_id = (rung.comment or "").split("\n")[0]
        if rung_id == "pins__drum_reset_or3":  # two leg rows in pyrung's form
            continue
        af = rung.instructions[0]
        assert isinstance(af, (Counter, Drum, Shift))
        assert af.pin_rows == _PIN_ROWS[rung_id], rung_id


#: ``(rows, pin_rows)`` of each rung in count_down_or.bin, CLICK 4.00's copy-back of
#: ``pinned_or/count_down_or.csv``. Only nop_control_3row has anything on the box's
#: unused top row, and CLICK draws the wire from C21 as stopping at the box.
_COUNT_DOWN_SHAPES = {
    "or2_wired": (4, (1, 3)),
    "or3_wired": (5, (1, 4)),
    "nop_control_3row": (3, (1, 2)),
    "unwired_contact": (4, (1, 3)),
    "empty_row": (4, (1, 3)),
    "counters/count_down_negative": (5, (1, 4)),
    "counters/acc_clamps_at_dint_range": (6, (1, 5)),
    "counters/count_down_done_at_preset": (10, (1, 9)),
}


def test_count_down_or_layouts_survive_click() -> None:
    """CLICK keeps a pasted count_down as drawn, with OR legs under Down pushing Reset down.

    read_csv lays the CSV out as CLICK's syntax check draws it, and that drops the blank row
    of empty_row. The capture was taken before a syntax check, so it keeps that row.
    """
    native = (CAPTURE_DIR / "count_down_or.bin").read_bytes()
    rungs = _decode_file(CAPTURE_DIR / "count_down_or.bin")
    csv_path = Path(__file__).parent / "fixtures" / "pinned_or" / "count_down_or.csv"
    drawn = [convert_literal(ast) for ast in parse_csv_file(csv_path).rungs]
    laid_out = read_csv(csv_path)
    assert [r.comment for r in rungs] == list(_COUNT_DOWN_SHAPES)
    encoded = encode(rungs)
    for index, (rung, ours, read) in enumerate(zip(rungs, drawn, laid_out, strict=True)):
        rung_id = rung.comment or ""
        af = rung.instructions[0]
        assert isinstance(af, Counter)
        assert (rung.logical_rows, af.pin_rows) == _COUNT_DOWN_SHAPES[rung_id], rung_id
        assert rung.conditions == ours.conditions, rung_id
        assert rung.instructions == ours.instructions, rung_id
        assert _af_cell_shape(encoded, index) == _af_cell_shape(native, index), rung_id
        moved = (read.conditions, read.instructions) != (rung.conditions, rung.instructions)
        assert moved == (rung_id == "empty_row"), rung_id
        if moved:
            assert circuit([read]) == circuit([rung]), rung_id


def test_loop_exit_blobs_match_native() -> None:
    """Break and Continue are class ``Next`` with func codes 9233 / 9232 (a v4 Next is 9220).

    ``loop_exits.bin`` was typed in CLICK v4: for(1), C1 Break, C2 Continue, Next.
    """
    path = CAPTURE_DIR / "loop_exits.bin"
    buf = path.read_bytes()
    rows = [row for rung in _decode_file(path) for row in decoded_rung_to_rows(rung)]
    assert [(row[1], row[-1]) for row in rows if row[0] != "#"] == [
        ("-", "for(1)"),
        ("C1", "break()"),
        ("C2", "continue()"),
        ("-", "next()"),
    ]
    needle = "Next".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    for exit_token, start in zip((Break(), Continue()), starts[:2], strict=True):
        blob = exit_token.build_blob()
        assert buf[start : start + len(blob)] == blob, exit_token.to_csv()


def test_out_variant_is_not_a_plain_coil() -> None:
    """A debounce (class ``Out``, func code 8226) must not decode as ``out(C1)``."""
    rung = _decode_file(CAPTURE_DIR / "out_debounce_example.bin")[0]
    af = next(token for token in rung.instructions if token not in ("", "NOP"))
    assert isinstance(af, OutVariant)
    assert (
        af.to_csv() == "debounce(C1,on_acc=TD1,on_preset=100,off_acc=TD2,off_preset=100,unit=Tms)"
    )


#: ``debounce_one_phase.bin``: debounces saved in CLICK v4 with one phase left empty
#: (rung 0 off phase only, rung 1 on phase only).  CLICK writes the empty phase's
#: accumulator and preset as empty strings.
_ONE_PHASE_DEBOUNCES = [
    "debounce(C1,off_acc=TD1,off_preset=100,unit=Tms)",
    "debounce(C1,on_acc=TD1,on_preset=100,unit=Tms)",
]


def test_one_phase_debounce_capture(tmp_path: Path) -> None:
    """Each one-phase debounce decodes, re-encodes to CLICK's blob and survives CSV."""
    path = CAPTURE_DIR / "debounce_one_phase.bin"
    buf = path.read_bytes()
    rungs = _decode_file(path)
    variants = [rung.instructions[0] for rung in rungs]
    assert [v.to_csv() for v in variants if isinstance(v, OutVariant)] == _ONE_PHASE_DEBOUNCES
    needle = "Out".encode("utf-16-le") + b"\x00\x00"
    starts = []
    i = -1
    while (i := buf.find(needle, i + 1)) != -1:
        starts.append(i)
    assert len(starts) == len(variants)
    for variant, start in zip(variants, starts, strict=True):
        assert isinstance(variant, OutVariant)
        blob = variant.build_blob()
        assert buf[start : start + len(blob)] == blob, variant.to_csv()
    write_csv(tmp_path / "rungs.csv", rungs)
    assert [r.instructions[0] for r in read_csv(tmp_path / "rungs.csv")] == variants


# ---------------------------------------------------------------------------
# Call index
# ---------------------------------------------------------------------------


def _call_blob_fields(buf: bytes, length: int) -> tuple[bytes, dict[int, str]]:
    """Return the one Call blob in *buf* and a map from its tags to their values."""
    needle = "Call".encode("utf-16-le") + bytes(2)
    assert buf.count(needle) == 1
    blob = _native_blob(buf, "Call", length)
    start = buf.index(needle) + 10
    count = struct.unpack_from("<I", buf, start + 6)[0]
    fields, _ = _parse_tagged_fields_verbose(buf, start + 10, count)
    return blob, {tag: value for tag, _, value in fields}


def test_call_index_captures() -> None:
    """Tag 0x3219 holds the drop-down index of the Call dialog.

    A pasted 0 stays 0 until the dialog saves its own index (3). The two blobs differ only
    in that byte.
    """
    from laddercodec.instructions.call import Call

    expected = Call("Conf_RtcSet").build_blob()
    blobs = {}
    for name, index in (("call_index_pasted.bin", "0"), ("call_index_dialog_ok.bin", "3")):
        buf = (CAPTURE_DIR / name).read_bytes()
        calls = [t for r in _decode_file(CAPTURE_DIR / name) for t in r.instructions]
        assert [t for t in calls if isinstance(t, Call)] == [Call("Conf_RtcSet")], name
        blob, fields = _call_blob_fields(buf, len(expected))
        assert fields[0x3219] == index, name
        assert fields[0x6208] == "Conf_RtcSet", name
        blobs[name] = blob
    assert blobs["call_index_pasted.bin"] == expected
    diff = [
        i
        for i, (a, b) in enumerate(zip(expected, blobs["call_index_dialog_ok.bin"], strict=True))
        if a != b
    ]
    assert len(diff) == 1
    assert expected[diff[0]] == ord("0") and blobs["call_index_dialog_ok.bin"][diff[0]] == ord("3")


# ---------------------------------------------------------------------------
# Box height: coverage goldens pasted, then saved by their dialogs
# ---------------------------------------------------------------------------

#: The coverage goldens pasted into ``box_height_pasted.bin`` and
#: ``box_height_dialog_ok.bin``, one rung each, in order.  The dialog capture adds an
#: ``end()`` rung 15, and its Email, Home, Position and Velocity have the status fields
#: filled in so their dialogs save.
_BOX_HEIGHT_GOLDENS = (
    "math__decimal",
    "math__hex",
    "search__eq",
    "search__continuous",
    "on_delay__ton",
    "on_delay__rton",
    "off_delay__tof",
    "shift__basic",
    "event_drum__basic",
    "time_drum__basic",
    "raw_instructions__email",
    "raw_instructions__home",
    "raw_instructions__position",
    "raw_instructions__velocity",
)
_RAW_BOX_GOLDENS = _BOX_HEIGHT_GOLDENS[10:]


def _af_box(data: bytes, rung: int) -> tuple[int, int, int]:
    """Return ``(rung rows, +0x09, +0x0A)`` of the AF box on *rung*'s first row."""
    rows = len(_decode_file(data)[rung].conditions)
    (dump,) = inspect_cells(data, [(rung, 0, "AF")])
    assert dump.size > 0x40, f"rung {rung + 1}: no AF box on its first row"
    return rows, dump.raw[0x09], dump.raw[0x0A]


def test_box_height_captures() -> None:
    """CLICK keeps the height of a typed box through a paste and a dialog OK.

    The four boxes that laddercodec reads raw from CSV are the exception. A pasted 1-row
    Email, Home, Position or Velocity copies back as ``01 01``. Saving its dialog rewrites
    +0x09 to 3 and makes the rung 3 rows tall (``03 01``). CLICK v4 rewrites a pasted Math
    or Drum blob in its own form, so the test compares the other boxes after decoding them.
    """
    pasted = (CAPTURE_DIR / "box_height_pasted.bin").read_bytes()
    dialog = (CAPTURE_DIR / "box_height_dialog_ok.bin").read_bytes()
    pasted_rungs = _decode_file(pasted)
    dialog_rungs = _decode_file(dialog)
    assert len(pasted_rungs) == len(_BOX_HEIGHT_GOLDENS)
    assert len(dialog_rungs) == len(_BOX_HEIGHT_GOLDENS) + 1
    assert [type(t).__name__ for t in dialog_rungs[-1].instructions] == ["End"]
    for i, name in enumerate(_BOX_HEIGHT_GOLDENS):
        for rungs in (pasted_rungs, dialog_rungs):
            assert (rungs[i].comment or "").startswith(f"{i + 1} {name}:"), rungs[i].comment
        (golden,) = read_csv(COVERAGE_GOLDEN / f"{name}.csv")
        ours = _af_box(encode(golden), 0)
        box = golden.instructions[0]
        if name in _RAW_BOX_GOLDENS:
            assert ours == (3, 3, 3), name
            assert pasted_rungs[i].instructions[0].build_blob() == box.build_blob(), name
            assert _af_box(pasted, i) == (1, 1, 1), name
            assert _af_box(dialog, i) == (3, 3, 1), name
        else:
            assert pasted_rungs[i].instructions[0] == box, name
            assert dialog_rungs[i].instructions[0] == box, name
            assert _af_box(pasted, i) == ours, name
            assert _af_box(dialog, i) == ours, name


@pytest.mark.parametrize("name", _RAW_BOX_GOLDENS)
def test_csv_raw_box_is_3_rows(name: str) -> None:
    """A raw Email, Home, Position or Velocity read from CSV is written as a 3-row box."""
    (rung,) = read_csv(COVERAGE_GOLDEN / f"{name}.csv")
    assert isinstance(rung.instructions[0], RawInstruction)
    assert rung.logical_rows == 3
    assert _af_box(encode(rung), 0) == (3, 3, 3)


def test_dialog_saved_box_reencodes_at_3_rows() -> None:
    """The boxes that their dialogs saved decode as typed instructions and re-encode as
    ``03 03`` over 3 rows."""
    rungs = _decode_file(CAPTURE_DIR / "box_height_dialog_ok.bin")[10:14]
    assert [type(r.instructions[0]).__name__ for r in rungs] == [
        "Email",
        "Home",
        "PositionMove",
        "VelocityMove",
    ]
    again = encode(rungs)
    for i, rung in enumerate(rungs):
        assert rung.instructions[0].cell_params() == {"visual_rows": 3}
        assert _af_box(again, i) == (3, 3, 3)


# ---------------------------------------------------------------------------
# Text constants typed in CLICK v4
# ---------------------------------------------------------------------------

_TEXT_128 = "GHIJKLMNOPQRSTUVWXYZ" * 6 + "ghijklmn"

#: ``text_blank.bin``: ``TXT1 == $00`` (ASCII-code constant) -> Copy ``$00`` to TXT1.
#: ``text_q.bin``: Copy ``"Q"`` (typed with its quotes) to TXT2.
#: ``text_tt.bin``: Copy ``"TT"`` to TXT1; the dialog shows the destination as TXT1..2.
#: ``text_abc.bin``: ``"ABC"`` to TXT10.  ``text_dollar_quoted.bin``: ``"$41"`` (quoted, so
#: three characters) to TXT2.  ``text_128.bin``: 128 characters to TXT873.
#: ``text_pointer.bin``: ``"AB"`` to ``TXT[DS1]``, which stores no end.
_TEXT_CAPTURES = {
    "text_blank.bin": ("TXT1==$00", "copy($00,TXT1)"),
    "text_q.bin": ("-", 'copy("Q",TXT2)'),
    "text_tt.bin": ("-", 'copy("TT",TXT1)'),
    "text_abc.bin": ("-", 'copy("ABC",TXT10)'),
    "text_dollar_quoted.bin": ("-", 'copy("$41",TXT2)'),
    "text_128.bin": ("-", f'copy("{_TEXT_128}",TXT873)'),
    "text_pointer.bin": ("-", 'copy("AB",TXT[DS1])'),
}

#: What CLICK stores as the destination end (0x6077) of each capture's Copy. For a text of
#: two or more characters, it is the last TXT that the text fills. For one character, a
#: ``$hh`` code or a pointer destination, it is empty.
_TEXT_DESTINATION_ENDS = {
    "text_blank.bin": (Copy("$00", "TXT1"), ""),
    "text_q.bin": (Copy('"Q"', "TXT2"), ""),
    "text_tt.bin": (Copy('"TT"', "TXT1"), "TXT2"),
    "text_abc.bin": (Copy('"ABC"', "TXT10"), "TXT12"),
    "text_dollar_quoted.bin": (Copy('"$41"', "TXT2"), "TXT4"),
    "text_128.bin": (Copy(f'"{_TEXT_128}"', "TXT873"), "TXT1000"),
    "text_pointer.bin": (Copy('"AB"', "TXT[DS1]"), ""),
}


@pytest.mark.parametrize("file", list(_TEXT_DESTINATION_ENDS))
def test_text_copy_destination_end_matches_native(file: str) -> None:
    """A Copy built by hand writes CLICK's blob, destination end included."""
    copy, end = _TEXT_DESTINATION_ENDS[file]
    native = _af_blob((CAPTURE_DIR / file).read_bytes(), 0)
    assert {tag: value for tag, _, value in native[4]}[0x6077] == end
    blob = copy.build_blob()
    assert _decompose_blob(blob) == native
    assert _native_blob((CAPTURE_DIR / file).read_bytes(), "Copy", len(blob)) == blob


def _native_blob(buf: bytes, class_name: str, length: int) -> bytes:
    start = buf.index(class_name.encode("utf-16-le") + b"\x00\x00")
    return buf[start : start + length]


@pytest.mark.parametrize("file", list(_TEXT_CAPTURES))
def test_text_constant_capture_decodes(file: str, tmp_path: Path) -> None:
    """Each capture decodes to the rung as typed, with no termination code
    (``termination_code`` is ``"0"``), and the rung survives a CSV round-trip."""
    rung = _decode_file(CAPTURE_DIR / file)[0]
    rows = decoded_rung_to_rows(rung)
    assert [(row[1], row[-1]) for row in rows if row[0] != "#" and row[-1]] == [
        _TEXT_CAPTURES[file]
    ]
    copy = rung.instructions[0]
    assert isinstance(copy, Copy) and copy.termination_code == "0"
    write_csv(tmp_path / "rung.csv", [rung])
    assert read_csv(tmp_path / "rung.csv")[0].instructions[0] == copy


@pytest.mark.parametrize("file", list(_TEXT_CAPTURES))
def test_text_constant_blobs_match_native(file: str) -> None:
    """A Copy with a text-constant source writes 0x1201 as -1, as CLICK does.

    The Copy blob matches CLICK's, and so does the Compare blob where the rung has one.
    """
    path = CAPTURE_DIR / file
    buf = path.read_bytes()
    rung = _decode_file(path)[0]
    copy = rung.instructions[0]
    assert isinstance(copy, Copy)
    blob = copy.build_blob()
    assert _native_blob(buf, "Copy", len(blob)) == blob
    *_, fields = _decompose_blob(blob)
    flags = {tag: value for tag, _, value in fields if tag in (0x1221, 0x3216, 0x1201)}
    assert flags == {0x1221: "0", 0x3216: "0", 0x1201: "-1"}
    compare = rung.conditions[0][0]
    if isinstance(compare, CompareContact):
        blob = compare.build_blob()
        assert _native_blob(buf, "Compare", len(blob)) == blob


#: ``text_compare.bin`` compares TXT1, as typed, with an ASCII-code constant and with a
#: quoted text constant. CLICK stores each operand as its text ($0D with two digits, "A"
#: with its quotes). laddercodec reads and writes that text unchanged.
_TEXT_COMPARES = [("TXT1", "$0D"), ("TXT1", '"A"')]


def test_text_compare_capture_decodes() -> None:
    rung = _decode_file(CAPTURE_DIR / "text_compare.bin")[0]
    operands = []
    for compare in rung.conditions[0][: len(_TEXT_COMPARES)]:
        assert isinstance(compare, CompareContact) and compare.op == "=="
        operands.append((compare.left, compare.right))
    assert operands == _TEXT_COMPARES
    rows = decoded_rung_to_rows(rung)
    assert rows[0][1:3] == ["TXT1==$0D", 'TXT1=="A"']


def test_text_compare_blobs_match_native(tmp_path: Path) -> None:
    """Each Compare re-encodes to CLICK's bytes, and survives a CSV round-trip."""
    path = CAPTURE_DIR / "text_compare.bin"
    buf = path.read_bytes()
    rung = _decode_file(path)[0]
    compares = rung.conditions[0][: len(_TEXT_COMPARES)]
    offsets = []
    for compare in compares:
        assert isinstance(compare, CompareContact)
        offset = buf.find(compare.build_blob())
        assert offset >= 0, f"{compare.to_csv()} blob not in the native buffer"
        offsets.append(offset)
    assert len(set(offsets)) == len(compares)
    write_csv(tmp_path / "rung.csv", [rung])
    assert read_csv(tmp_path / "rung.csv")[0].conditions[0][:2] == compares


def test_text_fill_capture_matches_native(tmp_path: Path) -> None:
    """``text_fill_euro.bin`` is a Fill of ``"€"`` into TXT1..TXT3, typed in CLICK v4 after a
    Contact ``X001``. It decodes with no warning. A Fill built by hand writes CLICK's blob
    with the value as U+20AC, except at the text flag 0x1201: CLICK writes -1 there, and the
    encoder writes 0 in every Fill. The Fill round-trips through encode, decode,
    ``write_csv`` and ``read_csv``."""
    buf = (CAPTURE_DIR / "text_fill_euro.bin").read_bytes()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        [rung] = _decode_file(buf)
    fill = Fill('"€"', "TXT1", "TXT3")
    assert rung.instructions[0] == fill
    assert not refusals(rung.instructions[0])
    *written_head, written = _decompose_blob(fill.build_blob())
    *native_head, native = _decompose_blob(buf[buf.index("Copy".encode("utf-16-le")) :])
    assert native_head == written_head
    flag = {tag: value for tag, _, value in native}[0x1201]
    assert (flag, {tag: value for tag, _, value in written}[0x1201]) == ("-1", "0")
    patched = [(tag, mark, flag if tag == 0x1201 else value) for tag, mark, value in written]
    assert native == patched
    assert dict((tag, value) for tag, _, value in written)[0x6074] == '"€"'
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert decode(encode(rung)) == [rung]
    write_csv(tmp_path / "rung.csv", [rung])
    assert read_csv(tmp_path / "rung.csv") == [rung]


# ---------------------------------------------------------------------------
# Sweep captures: re-encoding gives CLICK's own AF blob
# ---------------------------------------------------------------------------

#: Tags CLICK writes but doesn't read back, per class name.
_SWEEP_IGNORED_TAGS: dict[str, frozenset[int]] = {
    # The drop-down position. The dialog selects the subroutine again by name and saves its
    # own index. call_index_pasted.bin keeps the pasted 0, and call_index_dialog_ok.bin has 3.
    "Call": frozenset({0x3219}),
    # v4's dialog writes -1 on every save and ignores the tag on load. The encoder keeps the
    # pre-v4 rule, which the v3 captures follow.
    "Copy": frozenset({0x1201}),
}

#: For each rung id, the fields where CLICK v4's dialog and the pre-v4 capture that the
#: encoder matches disagree. v4 ignores these fields on load. The encoder keeps the v3 value.
_SWEEP_V3_VALUES: dict[str, frozenset[int]] = {
    "blockcopy__to_ascii_v4": frozenset({0x2206}),  # v4 dialog 1, coverage.bin 0
    # IP of a serial target: v4 '' (saved only for Ethernet/WLAN), coverage.bin '...'
    "receive__cpu3": frozenset({0x622B}),
    "send__slave_id_ds": frozenset({0x622B}),
}


#: Slot tables that v4 pads further than v3. A Math has 5000 range-interior slots, not 500.
#: The test compares only the filled slots.
_PADDED_TAGS: dict[str, frozenset[int]] = {
    "Math": frozenset({0x688C}),
}

#: Array slots whose sentinel CLICK writes as the slot index (0, 1, ...) and the encoder
#: writes as FFFFFFFF. CLICK accepts both: every Send and Receive coverage golden has been
#: checked by pasting it into CLICK. The test compares only the slot values.
_INDEX_SENTINEL_TAGS: dict[str, frozenset[int]] = {
    "SD": frozenset({0x6889, 0x688F}),
    "RD": frozenset({0x688F}),
}

_SWEEP = [
    (path, index, rung)
    for path in sorted(CAPTURE_DIR.glob("sweep_*.bin"))
    for index, rung in enumerate(_decode_file(path))
]


def _af_blob(
    data: bytes, rung_index: int
) -> tuple[str, int, int, bytes, list[tuple[int, bytes, str]]]:
    cell = inspect_cells(data, [(rung_index, 0, "AF")])[0]
    return _decompose_blob(cell.raw[0x25:-0x10])


@pytest.mark.parametrize(
    ("path", "index", "rung"),
    _SWEEP,
    ids=[f"{p.stem}:{(r.comment or '').split(chr(10))[0]}" for p, _, r in _SWEEP],
)
def test_sweep_af_reencodes_like_native(path: Path, index: int, rung: Rung) -> None:
    """Every field CLICK wrote, in order, comes back from encode(decode(...)).

    The decode test above compares CSV text. For most instructions, that text holds no
    function code (tag 0x3218). The encoder works the code out again from the instruction's
    fields.
    """
    if any(isinstance(token, str) and token.startswith("raw(") for token in rung.instructions):
        pytest.xfail("not decoded yet")
    native = _af_blob(path.read_bytes(), index)
    ours = _af_blob(encode(rung), 0)
    rung_id = (rung.comment or "").split("\n")[0]
    ignored = _SWEEP_IGNORED_TAGS.get(native[0], frozenset()) | _SWEEP_V3_VALUES.get(
        rung_id, frozenset()
    )
    v4_added = V4_ADDED_TAGS.get(native[0], frozenset())
    if not any(f[0] in v4_added for f in ours[4]):
        ignored |= v4_added
    padded = _PADDED_TAGS.get(native[0], frozenset())
    indexed = _INDEX_SENTINEL_TAGS.get(native[0], frozenset())

    def compared(fields: list[tuple[int, bytes, str]]) -> list[tuple[int, bytes, str]]:
        return [
            (f[0], b"" if f[0] in indexed else f[1], f[2])
            for f in fields
            if f[0] not in ignored and not (f[0] in padded and not f[2])
        ]

    assert ours[:4] == native[:4]
    assert compared(ours[4]) == compared(native[4])


# ---------------------------------------------------------------------------
# OR legs under a tall box: pasted, then after CLICK's syntax check
# ---------------------------------------------------------------------------

_GRID_COLUMNS = [*(chr(ord("A") + i) for i in range(26)), "AA", "AB", "AC", "AD", "AE", "AF"]

#: ``(csv, checked capture)``.  CLICK's check splits stub rung 2 (two branches from the
#: rail) into checked rungs 2 and 3, and read_csv splits it the same way.
_OR_COMPACT = [
    ("or_compact_stub.csv", "or_compact_checked.bin"),
    ("r30_tallbox.csv", "r30_tallbox_checked.bin"),
]


def _wire_flags(data: bytes, rung: int) -> list[list[tuple[int, int]]]:
    """Return the (right, down) flags of every cell of *rung*.

    Leave out the segment flag, which records editing history.
    """
    rows = len(_decode_file(data)[rung].conditions)
    return [
        [d.flags[1:] for d in inspect_cells(data, [(rung, r, c) for c in _GRID_COLUMNS])]
        for r in range(rows)
    ]


def _assert_same_layout(ours: bytes, ours_rung: int, native: bytes, native_rung: int) -> None:
    mine, theirs = _decode_file(ours)[ours_rung], _decode_file(native)[native_rung]
    assert mine.logical_rows == theirs.logical_rows
    assert mine.conditions == theirs.conditions
    assert mine.instructions == theirs.instructions
    assert _wire_flags(ours, ours_rung) == _wire_flags(native, native_rung)


@pytest.mark.parametrize(("csv_name", "bin_name"), _OR_COMPACT, ids=["stub", "r30"])
def test_or_legs_encode_as_checked(csv_name: str, bin_name: str) -> None:
    """OR legs under a tall box read and encode as CLICK's syntax check leaves them.

    The legs keep their rows, each Copy moves to the first row below the box above it, and
    the vertical wire on the right reaches both. In stub rung 3, C2 hangs off X1's vertical
    wire and is not an OR leg. That rung keeps its padding, as it does in CLICK.
    """
    rungs = read_csv(CAPTURE_DIR / csv_name)
    native = (CAPTURE_DIR / bin_name).read_bytes()
    assert len(rungs) == len(_decode_file(native))
    encoded = encode(rungs)
    for i in range(len(rungs)):
        _assert_same_layout(encoded, i, native, i)


@pytest.mark.parametrize("bin_name", ["or_compact_checked.bin", "r30_tallbox_checked.bin"])
def test_checked_or_legs_round_trip_through_csv(bin_name: str, tmp_path: Path) -> None:
    """CLICK's compact layout writes to CSV, reads back and encodes to the same layout."""
    native = (CAPTURE_DIR / bin_name).read_bytes()
    rungs = _decode_file(native)
    write_csv(tmp_path / "checked.csv", rungs)
    again = encode(read_csv(tmp_path / "checked.csv"))
    for i in range(len(rungs)):
        _assert_same_layout(again, i, native, i)


@pytest.mark.parametrize(
    ("pasted_name", "checked_name"),
    [
        ("or_compact_pasted.bin", "or_compact_checked.bin"),
        ("r30_tallbox_pasted.bin", "r30_tallbox_checked.bin"),
    ],
)
def test_pasted_or_legs_write_as_checked(
    pasted_name: str, checked_name: str, tmp_path: Path
) -> None:
    """The padded layout that CLICK accepted on paste writes to CSV, and reads back, as CLICK's
    syntax check draws it."""
    rungs = _decode_file(CAPTURE_DIR / pasted_name)
    checked = (CAPTURE_DIR / checked_name).read_bytes()
    assert rungs[0].conditions != _decode_file(checked)[0].conditions
    write_csv(tmp_path / "pasted.csv", rungs)
    back = read_csv(tmp_path / "pasted.csv")
    assert len(back) == len(_decode_file(checked))
    again = encode(back)
    for i in range(len(back)):
        _assert_same_layout(again, i, checked, i)


def test_down_wire_in_the_output_column_is_refused() -> None:
    """CLICK keeps a path drawn down the AF column until its syntax check. CSV cannot hold it.

    The rung decodes as an undecoded marker, with a warning.
    """
    with pytest.warns(UndecodedRungWarning) as caught:
        [rung] = decode((CAPTURE_DIR / "windy_road_pasted.bin").read_bytes())
    error = (
        "the output column has a down wire, which isn't supported. CLICK's syntax check removes it."
    )
    assert [str(w.message) for w in caught] == [
        f"rung 1, row 1 is not decoded, and an undecoded marker stands in for it: {error}"
    ]
    assert isinstance(rung, Rung)
    assert rung.instructions == (Undecoded(error, 0, 0, 31, "end"),)
    assert rung.comment == f"UNDECODED: CLICK rung 1, row 1: {error}"


def test_checked_windy_road_is_one_straight_row() -> None:
    """After the syntax check the path runs along one row, with no AF down flag."""
    (rung,) = _decode_file(CAPTURE_DIR / "windy_road_checked.bin")
    rows = [row for row in decoded_rung_to_rows(rung) if row[0] != "#"]
    assert rows == [["R", "X001", "Y001", *["-"] * 29, "out(Y001)"]]


def _with_af_down(data: bytes, rung: int, row: int) -> bytes:
    """Return *data* with the down flag (+0x21) set on the AF cell at *rung* and *row*."""
    (dump,) = inspect_cells(data, [(rung, row, "AF")])
    patched = bytearray(data)
    patched[dump.offset + 0x21] = 1
    return bytes(patched)


def test_down_wire_in_the_output_column_names_the_rung() -> None:
    """In a buffer of several rungs, the marker names the rung that holds the wire.

    Rung 0 still decodes as it did without the wire.
    """
    data = (
        COVERAGE_GOLDEN.parent.parent / "ladder_captures" / "golden" / "mr-2rung-wire.bin"
    ).read_bytes()
    good = decode(data)
    assert isinstance(good, list) and len(good) == 2
    with pytest.warns(UndecodedRungWarning, match=r"^rung 2, row 1 is not decoded"):
        rungs = decode(_with_af_down(data, 1, 0))
    assert isinstance(rungs, list)
    assert rungs[0] == good[0]
    marker = rungs[1].instructions[0]
    assert isinstance(marker, Undecoded)
    assert (marker.rung, marker.row, marker.column) == (1, 0, 31)


def test_down_wire_beside_an_output_box_is_refused() -> None:
    """The flag is read on a cell that holds a box as well as on an empty one."""
    data = (CAPTURE_DIR / "out.bin").read_bytes()
    rungs = _decode_file(CAPTURE_DIR / "out.bin")
    rung, row = next(
        (i, r)
        for i, rg in enumerate(rungs)
        for r, af in enumerate(rg.instructions)
        if af not in ("", "NOP")
    )
    with pytest.warns(
        UndecodedRungWarning, match=rf"^rung {rung + 1}, row {row + 1} is not decoded"
    ):
        decode(_with_af_down(data, rung, row))


def test_inspect_cells_still_dumps_a_refused_capture() -> None:
    """inspect_cells reads cells without decoding the rung, so the flag shows in its dump."""
    data = (CAPTURE_DIR / "windy_road_pasted.bin").read_bytes()
    (dump,) = inspect_cells(data, [(0, 0, "AF")])
    assert dump.flags[2] == 1
