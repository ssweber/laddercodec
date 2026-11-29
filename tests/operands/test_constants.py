"""The forms that classify() accepts and refuses for each kind of constant."""

from __future__ import annotations

import pytest

from laddercodec.operands.constants import (
    TEXT_MAX,
    Constant,
    Kind,
    classify,
    in_txt_table,
    printable,
)

N, F, H, T, C = Kind.INTEGER, Kind.FLOAT, Kind.HEX, Kind.TEXT, Kind.CHAR

ACCEPTED: list[tuple[str, Constant]] = [
    # Decimal integers. A value outside int16 is int32, and classify() marks it wide.
    ("0", Constant(N, 0)),
    ("42", Constant(N, 42)),
    ("-0", Constant(N, 0)),
    ("+1", Constant(N, 1)),
    ("-1", Constant(N, -1)),
    ("007", Constant(N, 7)),
    ("32767", Constant(N, 32767)),
    ("-32768", Constant(N, -32768)),
    ("32768", Constant(N, 32768, wide=True)),
    ("-32769", Constant(N, -32769, wide=True)),
    ("2147483647", Constant(N, 2147483647, wide=True)),
    ("-2147483648", Constant(N, -2147483648, wide=True)),
    ("+2147483647", Constant(N, 2147483647, wide=True)),
    ("0000000000002147483647", Constant(N, 2147483647, wide=True)),
    # Floating point. A float has a '.' or an exponent, in either case.
    ("1.5", Constant(F, 1.5)),
    ("-1.5", Constant(F, -1.5)),
    (".5", Constant(F, 0.5)),
    ("1.", Constant(F, 1.0)),
    ("1E5", Constant(F, 1e5)),
    ("1e5", Constant(F, 1e5)),
    ("-1.5e-3", Constant(F, -1.5e-3)),
    ("3.4028235E+38", Constant(F, 3.4028235e38)),
    ("0E0", Constant(F, 0.0)),
    ("3.5E+3", Constant(F, 3500.0)),
    ("-3.4028235E+38", Constant(F, -3.4028235e38)),
    # rounds to float32's largest finite value
    ("3.40282356E+38", Constant(F, 3.40282356e38)),
    ("-3.40282356E+38", Constant(F, -3.40282356e38)),
    # Hex. A value up to FFFFh is 16-bit, however many zeros pad it. A larger value is
    # 32-bit and has at most eight digits. Letters and the h may be in either case.
    ("0h", Constant(H, 0)),
    ("0H", Constant(H, 0)),
    ("0000h", Constant(H, 0)),
    ("FFFFh", Constant(H, 0xFFFF)),
    ("ffffh", Constant(H, 0xFFFF)),
    ("FFFFH", Constant(H, 0xFFFF)),
    ("0FFFFh", Constant(H, 0xFFFF)),
    ("000000000FFFFh", Constant(H, 0xFFFF)),
    ("1E5h", Constant(H, 0x1E5)),
    ("0E0h", Constant(H, 0xE0)),
    ("1EH", Constant(H, 0x1E)),
    # Hex is tried before an address, so letters-only hex is a constant, not a bank name.
    ("DH", Constant(H, 0xD)),
    ("EH", Constant(H, 0xE)),
    ("ABCH", Constant(H, 0xABC)),
    ("10000h", Constant(H, 0x10000, wide=True)),
    ("FFFFFFFFh", Constant(H, 0xFFFFFFFF, wide=True)),
    ("0001FFFFh", Constant(H, 0x1FFFF, wide=True)),
    # Text. Between the outer quotes are 1 to 128 characters of any kind, kept as written.
    ('"A"', Constant(T, "A")),
    ('"ab"', Constant(T, "ab")),
    ('" "', Constant(T, " ")),
    ('"a,b"', Constant(T, "a,b")),
    ('"$41"', Constant(T, "$41")),
    ('"~"', Constant(T, "~")),
    ('"' + "A" * TEXT_MAX + '"', Constant(T, "A" * TEXT_MAX)),
    # A quote inside the text is one character of it. A doubled quote is two.
    ('"""', Constant(T, '"')),
    ('""""', Constant(T, '""')),
    ('"a"b"', Constant(T, 'a"b')),
    ('"A""B"', Constant(T, 'A""B')),
    # classify() accepts non-ASCII and control characters. printable() is a separate check
    # that a field can apply.
    ('"\u00e9"', Constant(T, "\u00e9")),
    ('"\t"', Constant(T, "\t")),
    ('"\x7f"', Constant(T, "\x7f")),
    ('"\u0663"', Constant(T, "\u0663")),
    # Character codes are $ and two hex digits.
    ("$00", Constant(C, 0)),
    ("$41", Constant(C, 0x41)),
    ("$0d", Constant(C, 0x0D)),
    ("$FF", Constant(C, 0xFF)),
    ("$ff", Constant(C, 0xFF)),
]

REFUSED: list[str] = [
    # Empty text and whitespace. classify() trims nothing.
    "",
    " ",
    " 5",
    "5 ",
    "1 0",
    '"A" ',
    # Addresses are not constants.
    "DS1",
    "ds1",
    "X001",
    "TXT1",
    "XD0u",
    "DS[DS1]",
    # Integers outside int32, and a sign anywhere but at the start.
    "2147483648",
    "-2147483649",
    "3000000000",
    "99999999999999999999999999999",
    "1-2",
    "--5",
    "+-5",
    "+",
    "-",
    # Hex. A hex constant has no sign and no 0x, and it has at least one digit. Above FFFFh
    # it has at most eight digits.
    "+1h",
    "-1h",
    "0x10",
    "0X10",
    "h",
    "H",
    "FFFF",
    "100000000h",
    "0FFFFFFFFh",
    "1Gh",
    "FF h",
    # Floating point. A float has no comma, an exponent needs digits on both sides of the E,
    # and the value must be finite.
    "1,5",
    "1,000",
    "E5",
    "1E",
    "1E+",
    ".",
    "nan",
    "inf",
    "-inf",
    "1E999",
    "-1E999",
    # Values above the float32 range, which CLICK's dialog refuses. A value that rounds to
    # the largest float32 is accepted.
    "3.5E+38",
    "-3.5E+38",
    "3.4028236E+38",
    "1.5.2",
    # Separators and other spellings.
    "1_000",
    "1'000",
    "'A'",
    # Text that is empty, unterminated, too long, or has no quotes.
    '""',
    '"A',
    'A"',
    '"' + "A" * (TEXT_MAX + 1) + '"',
    '"é' + "A" * TEXT_MAX + '"',
    "A",
    "abc",
    # Character codes other than two hex digits.
    "$",
    "$1",
    "$D",
    "$100",
    "$4142",
    "$GG",
    "$-1",
    # classify() accepts only ASCII digits.
    "٣",
    "1٣",
    "٣h",
    "$٣٣",
    "１",
    "1.٣",
]


@pytest.mark.parametrize(("text", "expected"), ACCEPTED, ids=[t for t, _ in ACCEPTED])
def test_accepted(text: str, expected: Constant) -> None:
    got = classify(text)
    assert got == expected
    assert got is not None
    assert type(got.value) is type(expected.value)


@pytest.mark.parametrize("text", REFUSED, ids=[repr(t) for t in REFUSED])
def test_refused(text: str) -> None:
    assert classify(text) is None


@pytest.mark.parametrize(
    ("text", "wide"),
    [("32767", False), ("32768", True), ("-32768", False), ("-32769", True)]
    + [("FFFFh", False), ("10000h", True), ("1.5", False), ('"A"', False), ("$41", False)],
)
def test_wide(text: str, wide: bool) -> None:
    got = classify(text)
    assert got is not None and got.wide is wide


def test_kinds_are_strings() -> None:
    assert [str(k) for k in Kind] == ["integer", "float", "hex", "text", "char"]


#: More leading zeros than int() converts. int() refuses text of more than 4300 digits.
ZEROS = "0" * 5000


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (ZEROS + "1", Constant(N, 1)),
        ("-" + ZEROS + "1", Constant(N, -1)),
        ("+" + ZEROS + "40000", Constant(N, 40000, wide=True)),
        (ZEROS, Constant(N, 0)),
        (ZEROS + "1h", Constant(H, 1)),
        (ZEROS + "1" + "0" * 10, None),
    ],
    ids=["zeros-1", "minus-zeros-1", "plus-zeros-40000", "zeros", "zeros-1h", "zeros-big"],
)
def test_leading_zeros(text: str, expected: Constant | None) -> None:
    assert classify(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("A", True), (" ~", True), ('"', True), ("", True)]
    + [("é", False), ("\t", False), ("\x7f", False), ("٣", False)],
)
def test_printable(text: str, expected: bool) -> None:
    assert printable(text) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [("A", True), ("\t", True), ("\x01", True), ("\x7f", True), ("é", True), ("ÿ", True)]
    + [("€", True), ("Ÿ", True), ("\x81", True), ("\x8d", True), ("\x9d", True), ("", True)]
    + [("\x00", False), ("\x80", False), ("\x85", False), ("Ā", False), ("٣", False)]
    + [("中", False), ("\U0001f600", False), ("é\x00", False)],
)
def test_in_txt_table(text: str, expected: bool) -> None:
    """The table is code page 1252. Bytes 81h, 8Dh, 8Fh, 90h and 9Dh map to the control
    characters of the same number. U+0080 and U+0085 are not in it, because bytes 80h and
    85h map to € and …. NUL is not in it."""
    assert in_txt_table(text) is expected
