"""find_v4_only() and is_v4_only() flag exactly the instructions that need CLICK v4."""

from __future__ import annotations

from pathlib import Path

import pytest

from laddercodec import Break, Continue, Copy, Fill, Math, find_v4_only, is_v4_only
from laddercodec.binary_helpers import _build_blob
from laddercodec.decode import Rung, decode
from laddercodec.encode import encode
from laddercodec.instructions import parse_af_blob
from laddercodec.instructions.copy import _COPY_TAGS
from laddercodec.instructions.raw import RawInstruction
from laddercodec.operands.unchecked import refusals, unchecked

FIXTURES = Path(__file__).parent / "fixtures"
V3_BINS = sorted(
    p for p in (FIXTURES / "coverage" / "golden").glob("*.bin") if not p.stem.endswith("__v4")
) + sorted((FIXTURES / "tumbler").rglob("*.clipboard.bin"))


def _rungs(path: Path) -> list[Rung]:
    decoded = decode(path.read_bytes())
    return decoded


def _flagged_ids(path: Path) -> set[str]:
    rungs = _rungs(path)
    return {(rungs[i].comment or "").split("\n")[0] for i, _ in find_v4_only(rungs)}


@pytest.mark.parametrize("path", V3_BINS, ids=lambda p: p.relative_to(FIXTURES).as_posix())
def test_v3_fixtures_need_nothing_from_v4(path: Path) -> None:
    assert find_v4_only(_rungs(path)) == []


def test_v4_captures_are_flagged() -> None:
    captures = FIXTURES / "v4_captures"
    out_ids = {(r.comment or "").split("\n")[0] for r in _rungs(captures / "out.bin")}
    math_ids = {(r.comment or "").split("\n")[0] for r in _rungs(captures / "math.bin")}
    assert _flagged_ids(captures / "out.bin") == out_ids
    assert _flagged_ids(captures / "math.bin") == math_ids
    assert _flagged_ids(captures / "drum.bin") == {
        "drum__te_mixed",
        "drum__te_ds",
        "drum__te_jog_jump",
        "drum__te_hour",
        "drum__te_day",
        "drum__time_ds",
        "drum__time_ds_mixed",
    }
    assert _flagged_ids(captures / "loop_exits.bin") == {"break", "continue"}


@pytest.mark.parametrize(
    ("expression", "v4_only"),
    [
        ("SUM ( DS1 : DS10 )", False),
        ("SUM ( TD1 : TD5 )", False),
        ("SUM ( CTD1 : CTD5 )", False),
        ("SUM ( C1 : C16 )", True),
        ("SUM ( X001 : X008 ) + 1", True),
        ("SUM ( SC1 : SC4 )", True),  # Math refuses a SUM over CT bits, so this uses SC
        ("MAX ( DS1 : DS3 )", True),
        ("ABS ( DS1 )", True),
        ("RAND ( 1 , 100 )", True),
        ("DS1 + SQRT ( DS2 )", False),
        ("SUM ( DS1 : DS502 )", False),  # the 500 addresses between the ends fit in v3
        ("SUM ( DS1 : DS503 )", True),
    ],
)
def test_math_v4_functions(expression: str, v4_only: bool) -> None:
    assert is_v4_only(Math(expression=expression, dest="DS100")) is v4_only


def test_a_sum_over_ct_bits_is_not_v4_only() -> None:
    """A decimal SUM refuses a CT range in every CLICK version, so a Math that keeps that
    refusal is not reported as v4-only."""
    with unchecked():
        math = Math(expression="SUM ( CT1 : CT2 )", dest="DS100")
    assert refusals(math)
    assert not is_v4_only(math)


@pytest.mark.parametrize(
    ("file", "flagged"),
    [
        ("math_ranges_x_t.bin", [0, 1, 2, 3]),
        ("math_ranges_xy_slots.bin", [0, 1, 2, 3, 4]),
        ("math_ranges_xy_slots2.bin", [0, 1, 2, 3, 4]),
        ("math_ranges_x25_x101.bin", [0]),
    ],
)
def test_math_with_a_refused_range_is_still_checked(file: str, flagged: list[int]) -> None:
    """SUM over bits is v4-only even where decode keeps a refusal of the X or Y range.

    Each capture still decodes to Math, not to a raw instruction.
    """
    rungs = _rungs(FIXTURES / "v4_captures" / file)
    assert [index for index, _ in find_v4_only(rungs)] == flagged
    assert not any(isinstance(rung.instructions[0], RawInstruction) for rung in rungs)
    assert any(refusals(rung.instructions[0]) for rung in rungs)


def test_raw_math_past_500_interiors_or_with_rand_is_v4_only() -> None:
    wide = RawInstruction("Math", Math("SUM ( DS1 : DS503 )", "DS100").build_blob())
    rand = RawInstruction("Math", Math("RAND ( 1 , 100 )", "DS100").build_blob())
    plain = RawInstruction("Math", Math("SUM ( DS1 : DS502 )", "DS100").build_blob())
    assert is_v4_only(wide)
    assert is_v4_only(rand)
    assert not is_v4_only(plain)


@pytest.mark.parametrize(
    "blob", [b"\x00", b"", "Math".encode("utf-16-le") + b"\x00\x00"], ids=["00", "empty", "name"]
)
def test_raw_math_whose_fields_do_not_parse_is_not_flagged(blob: bytes) -> None:
    """A raw Math whose blob does not parse is not v4-only, and the check does not raise.

    The blob is too short to encode, so the raw keeps a refusal.
    """
    with unchecked():
        raw = RawInstruction("Math", blob)
    assert refusals(raw)
    assert not is_v4_only(raw)
    rung = Rung(conditions=[["-"] * 31], instructions=[raw], comment=None)
    assert find_v4_only(rung) == []


def test_single_rung_and_loop_exits() -> None:
    rung = Rung(conditions=[["-"] * 31], instructions=[Break()], comment=None)
    assert find_v4_only(rung) == [(0, Break())]
    assert is_v4_only(Continue())


@pytest.mark.parametrize("value", ["0h", "9h", "Ah", "Fh", "fh", "FH"])
def test_a_fill_of_a_hex_digit_into_txt_is_v4_only(value: str) -> None:
    """CLICK 4.00's dialog accepts it, and CLICK 3.92's dialog refuses it with OBJ-024."""
    fill = Fill(value, "TXT1", "TXT4")
    assert is_v4_only(fill)
    assert is_v4_only(parse_af_blob(fill.build_blob()))
    rung = Rung(conditions=[["-"] * 31], instructions=[fill], comment=None)
    assert find_v4_only(rung) == [(0, fill)]


@pytest.mark.parametrize(
    "fill",
    [
        Fill("5", "TXT1", "TXT4"),
        Fill("0.0", "TXT1", "TXT4"),
        Fill('"F"', "TXT1", "TXT4"),
        Fill('"h"', "TXT1", "TXT4"),
        Fill("$46", "TXT1", "TXT4"),
        Fill("TXT9", "TXT1", "TXT4"),
        Fill("Fh", "DS1", "DS4"),
        Fill("Fh", "DH1", "DH4"),
        Fill("FFFFh", "DD1", "DD4"),
        # the constructor refuses these two, so the check says nothing about them
        Fill("Eh", "TXT1", "TXT4", allow=["copy-hex-reads-as-real"]),
        Fill("10h", "TXT1", "TXT4", allow=["constant-out-of-range"]),
    ],
    ids=lambda fill: fill.to_csv(),
)
def test_any_other_fill_is_not_v4_only(fill: Fill) -> None:
    assert not is_v4_only(fill)


@pytest.mark.parametrize("value", ["fh", "Fh", "0h"])
@pytest.mark.parametrize(
    ("start", "end"), [("TXT1", "TXT1"), ("TXT4", "TXT1"), ("TXT999", "TXT1001")]
)
def test_a_fill_of_a_hex_digit_counts_when_its_range_is_refused(
    value: str, start: str, end: str
) -> None:
    """The value is not refused, so an older CLICK still refuses it."""
    with unchecked():
        fill = Fill(value, start, end)
    assert refusals(fill)
    assert is_v4_only(fill)


@pytest.mark.parametrize("value", ["Eh", "10h", 5, None])
@pytest.mark.parametrize("start", ["TXT1", "TXT1001"])
def test_a_fill_of_a_refused_value_is_not_v4_only(value: str, start: str) -> None:
    with unchecked():
        fill = Fill(value, start, "TXT1002")
    assert not is_v4_only(fill)


def _raw_fill(value: str, dest: str, kind: str = "2", code: int = 0x2721) -> RawInstruction:
    """Return a raw Fill that stores the termination code $0D, which Fill can't hold."""
    values = {
        0x6074: value, 0x6076: dest, 0x6077: "TXT4", 0x2223: kind, 0x3218: "8976",
        0x1221: "-1", 0x3216: "13",
    }  # fmt: skip
    blob = _build_blob("Copy", code, _COPY_TAGS, [values.get(tag, "") for tag in _COPY_TAGS])
    assert parse_af_blob(blob) is None
    return RawInstruction("Copy", blob)


@pytest.mark.parametrize("value", ["Fh", "fH", "0h"])
def test_a_raw_fill_of_a_hex_digit_into_txt_is_v4_only(value: str) -> None:
    raw = _raw_fill(value, "TXT1")
    assert is_v4_only(raw)
    rung = Rung(conditions=[["-"] * 31], instructions=[raw], comment=None)
    assert find_v4_only(decode(encode(rung)))


@pytest.mark.parametrize(
    "raw",
    [
        _raw_fill("5", "TXT1"),
        _raw_fill('"F"', "TXT1"),
        _raw_fill("Eh", "TXT1"),
        _raw_fill("10h", "TXT1"),
        _raw_fill("Fh", "DS1"),
        _raw_fill("Fh", "TXT1", kind="abc"),
        RawInstruction("Copy", b"\xff" * 11),
        RawInstruction("Copy", "Copy".encode("utf-16-le") + b"\x00\x00\x01"),
    ],
)
def test_any_other_raw_copy_is_not_v4_only(raw: RawInstruction) -> None:
    assert not is_v4_only(raw)


@pytest.mark.parametrize("blob", [b"", b"\x00", "Copy".encode("utf-16-le") + b"\x00\x00"])
def test_a_raw_copy_with_a_short_blob_is_not_v4_only(blob: bytes) -> None:
    """The blob is too short to encode, so the raw keeps a refusal."""
    with unchecked():
        raw = RawInstruction("Copy", blob)
    assert refusals(raw)
    assert not is_v4_only(raw)


def test_a_raw_copy_that_holds_another_class_is_not_v4_only() -> None:
    """The class name differs from the one in the blob, so the raw keeps a refusal."""
    with unchecked():
        raw = RawInstruction("Copy", Math("DS1 + 1", "DS2").build_blob())
    assert refusals(raw)
    assert not is_v4_only(raw)


@pytest.mark.parametrize(
    "copy",
    [
        Copy("Fh", "TXT1", convert="to_text", suppress_zero=True),
        Copy("Fh", "TXT1", convert="to_text", termination_code="$0D"),
        Copy("Fh", "TXT1", convert="to_binary"),
        Copy("15", "TXT1", convert="to_binary", termination_code="$0D"),
    ],
    ids=lambda copy: copy.to_csv(),
)
def test_a_copy_of_a_number_into_txt_is_not_v4_only(copy: Copy) -> None:
    assert not is_v4_only(copy)
