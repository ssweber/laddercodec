"""Tests of the checks that the bit instructions run on their fields.

The bit instructions are Contact, CompareContact, Coil and OutVariant.
"""

from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path

import pytest

from laddercodec import (
    AddressError,
    CsvReadError,
    FieldError,
    Rung,
    Undecoded,
    UndecodedRungWarning,
    decode,
    read_csv,
    write_csv,
)
from laddercodec.codes import Code
from laddercodec.csv import CSV_HEADER
from laddercodec.csv.ast import ComparisonCondition
from laddercodec.csv.token_parser import parse_condition_token
from laddercodec.encode import encode_rung
from laddercodec.instructions import from_tags_af, from_tags_condition, parse_condition_blob
from laddercodec.instructions.coil import Coil
from laddercodec.instructions.comparison import (
    COMPARE_OP_TO_FUNC,
    COMPARE_OP_TO_TYPE_IDX,
    CompareContact,
    CompareOp,
)
from laddercodec.instructions.contact import Contact
from laddercodec.instructions.out_variant import OutVariant
from laddercodec.instructions.raw import RawInstruction
from laddercodec.instructions.timer import TIMER_UNIT_TO_INDEX
from laddercodec.operands.checks import WRITABLE_SC
from laddercodec.operands.unchecked import refusals
from tests.kept_refusals import kept

#: Compare texts with a quote between the outer quotes. The compare matches each character
#: between the outer quotes as typed, and each quote is one character.
_QUOTED = ['"A"B"', '"A""B"', '""""', '"""', '"A==B"', '"x<y"', '"A"=="B"', '"!="']

#: CLICK's save of a rung with a contact in column A.
_RUNG = (
    Path(__file__).resolve().parents[1] / "fixtures" / "v4_captures" / "copy_forms" / "case21.bin"
)


def _rung_with(contact: object) -> Rung:
    """Return the rung in ``_RUNG`` with *contact* in column A."""
    [rung] = decode(_RUNG.read_bytes())
    first, *rest = rung.conditions
    return replace(rung, conditions=((contact, *first[1:]), *rest))


def timed(**kw) -> OutVariant:
    base = {"kind": "timed", "operand": "C1", "on_acc": "TD1", "on_preset": "5", "unit": "Tms"}
    return OutVariant(**{**base, **kw})


def debounce(**kw) -> OutVariant:
    base = {
        "kind": "debounce",
        "operand": "C1",
        "on_acc": "TD1",
        "on_preset": "5",
        "off_acc": "TD2",
        "off_preset": "DS1",
        "unit": "Tms",
    }
    return OutVariant(**{**base, **kw})


class TestContact:
    @pytest.mark.parametrize("op", ["X1", "Y1", "C1", "T1", "CT1", "SC1"])
    def test_banks_accepted(self, op: str) -> None:
        Contact(op)

    @pytest.mark.parametrize("op", ["DS1", "TXT1", "TD1", "XD0"])
    def test_other_banks_refused(self, op: str) -> None:
        with pytest.raises(AddressError, match="^Contact.operand"):
            Contact(op)

    def test_immediate_only_on_x(self) -> None:
        Contact("X1", immediate=True)
        for op in ("Y1", "C1", "T1"):
            with pytest.raises(FieldError, match="^Contact.immediate"):
                Contact(op, immediate=True)
        with pytest.raises(FieldError, match="^Contact.immediate"):
            Contact.from_csv_token("~C1.immediate")

    def test_edge_has_no_immediate(self) -> None:
        with pytest.raises(FieldError, match="^Contact.immediate"):
            Contact("X1", kind="rise", immediate=True)


class TestCompare:
    # Python's int() refuses a string of more than 4300 digits. The check must still read
    # 5000 zeros and a 1 as the integer 1, and refuse 5000 ones with a FieldError, not crash.
    def test_long_leading_zeros_read_as_their_value(self) -> None:
        long_one = "0" * 5000 + "1"
        for side in ("left", "right"):
            operands = {"left": "DS1", "right": "DS1"} | {side: long_one}
            assert CompareContact(op="==", **operands) is not None
            for other in ("DH1", "TXT1"):
                operands = {"left": other, "right": other} | {side: long_one}
                with pytest.raises(FieldError, match="^CompareContact"):
                    CompareContact(op="==", **operands)
        with pytest.raises(FieldError, match="^CompareContact.right"):
            CompareContact(op="==", left="DS1", right="1" * 5000)

    @pytest.mark.parametrize(
        "token",
        [
            "DS1==5",
            "DS1>=-5",
            "DF1>1.5",
            "TD1<DS2",
            "CTD1!=SD1",
            "DH1==FFFFh",
            "DH1==FFFFH",
            "DH1==XD0u",
            "XD0==YD8",
            'TXT1=="A"',
            "TXT1==$0D",
            "TXT1==TXT2",
            'TXT1==" "',
            'TXT1!="~"',
            # The cases below put a constant on the left, compare two constants, compare a
            # 16-bit register with integer constants inside int32, and write a hex constant
            # with a leading zero.
            "100<DS1",
            "1==1",
            "DS1>40000",
            "DS1==2147483647",
            "DS1==-2147483648",
            "DH1==0FFFFh",
        ],
    )
    def test_pairs_accepted(self, token: str) -> None:
        assert CompareContact.from_csv_token(token).to_csv() == token

    @pytest.mark.parametrize("token", ["X1==1", "C1==DS1", "DS1==Y1", "T1>5", "SC1==1"])
    def test_bit_banks_refused(self, token: str) -> None:
        with pytest.raises(AddressError, match="^CompareContact"):
            CompareContact.from_csv_token(token)

    @pytest.mark.parametrize(
        "token",
        ["DS1==DH1", "DS1==0000h", 'DS1=="A"', "DH1==5", "TXT1==5", "TXT1==DS1", "DH1==1.5"],
    )
    def test_cross_group_refused(self, token: str) -> None:
        with pytest.raises(FieldError, match="not in one compare group"):
            CompareContact.from_csv_token(token)

    def test_pointer_refused(self) -> None:
        with pytest.raises(AddressError):
            CompareContact(op="==", left="DS[DS1]", right="1")

    # An integer constant outside the int32 range is refused with OBJ-005.
    @pytest.mark.parametrize(
        ("token", "field"),
        [
            ("DS1==3000000000", "right"),
            ("DS1==2147483648", "right"),
            ("DS1==-2147483649", "right"),
            ("3000000000>DS1", "left"),
            ("DS1==" + "9" * 5000, "right"),
        ],
    )
    def test_integer_outside_int32_refused(self, token: str, field: str) -> None:
        with pytest.raises(
            FieldError,
            match=rf"^CompareContact.{field}: .* is outside -2147483648 to 2147483647",
        ):
            CompareContact.from_csv_token(token)

    # A hex constant above FFFFh is refused with OBJ-005 on either side.
    @pytest.mark.parametrize(
        ("token", "field"),
        [("DH1==10000h", "right"), ("10000H==DH1", "left"), ("XD0==FFFFFFFFh", "right")],
    )
    def test_hex_above_ffff_refused(self, token: str, field: str) -> None:
        with pytest.raises(FieldError, match=rf"^CompareContact.{field}: .* is above FFFFh"):
            CompareContact.from_csv_token(token)

    # CLICK's compare dialog accepts a quoted text of 1 to 128 characters. Data A holds
    # printable ASCII only. Each case breaks that rule.
    @pytest.mark.parametrize(
        "token",
        [
            'TXT1==""',
            '""!=TXT1',
            'TXT1=="' + "A" * 129 + '"',
            '"é"==TXT1',
            '"	"==TXT1',
            '"Aé"!=TXT1',
        ],
    )
    def test_text_is_one_to_128_printable_characters(self, token: str) -> None:
        with pytest.raises(
            FieldError, match="a text constant is 1 to 128 characters|printable ASCII only"
        ):
            CompareContact.from_csv_token(token)

    # Data B holds any character that CLICK keeps: U+0001 to U+FFFF except a surrogate.
    @pytest.mark.parametrize("text", ["é", "\t", "Aé", "€", "a\nb", "\x01"])
    def test_data_b_text_holds_the_characters_click_keeps(self, tmp_path: Path, text: str) -> None:
        compare = CompareContact("==", "TXT1", f'"{text}"')
        assert compare.to_csv() == f'TXT1=="{text}"'
        assert CompareContact.from_csv_token(compare.to_csv()) == compare
        [rung] = decode(encode_rung(1, [[compare] + ["-"] * 30], [""]))
        assert rung.conditions[0][0] == compare
        assert _read_condition(tmp_path, compare.to_csv()) == compare

    @pytest.mark.parametrize("text", ["\x00", "A\x00", "\U0001f600", "\ud800"])
    def test_data_b_text_refuses_what_click_does_not_keep(self, text: str) -> None:
        with pytest.raises(FieldError, match=r"^CompareContact.right: "):
            CompareContact("==", "TXT1", f'"{text}"')

    def test_quoted_character_code_is_text(self) -> None:
        quoted = CompareContact.from_csv_token('TXT1=="$41"')
        bare = CompareContact.from_csv_token("TXT1==$41")
        assert quoted.right == '"$41"' and bare.right == "$41"
        assert quoted.build_blob() != bare.build_blob()
        assert quoted.to_csv() == 'TXT1=="$41"'

    @pytest.mark.parametrize("text", ["AB", "A", "hello world", "a$41", "x" * 128, "=>"])
    def test_multi_character_text_round_trips(self, text: str) -> None:
        compare = CompareContact("==", "TXT771", f'"{text}"')
        again = CompareContact.from_csv_token(compare.to_csv())
        assert (again.op, again.left, again.right) == ("==", "TXT771", f'"{text}"')
        assert again.build_blob() == compare.build_blob()

    def test_multi_character_text_through_read_csv(self, tmp_path: Path) -> None:
        compare = _read_condition(tmp_path, 'TXT771=="AB"')
        assert isinstance(compare, CompareContact) and compare.right == '"AB"'

    def test_multi_character_text_encodes_and_decodes(self) -> None:
        compare = CompareContact.from_csv_token('TXT771=="AB"')
        [rung] = decode(encode_rung(1, [[compare] + ["-"] * 30], [""]))
        assert rung.conditions[0][0] == compare

    def test_multi_character_blob_differs_in_the_text_field_only(self) -> None:
        one = CompareContact("==", "TXT1", '"A"').build_blob()
        two = CompareContact("==", "TXT1", '"AB"').build_blob()
        text_one = '"A"'.encode("utf-16-le") + bytes(2)
        text_two = '"AB"'.encode("utf-16-le") + bytes(2)
        assert two == one.replace(text_one, text_two)
        # No length field elsewhere in the blob changes with the text. The blob grows by
        # exactly the bytes that the text grows by.
        assert len(two) - len(one) == len(text_two) - len(text_one)

    # When Data A is text, CLICK's compare dialog hides >, <, >= and <=.
    @pytest.mark.parametrize(
        "token", ['TXT1>"A"', "TXT1<TXT2", "TXT1>=$41", '"B"<=TXT1', "$41>TXT1"]
    )
    def test_text_takes_equal_and_not_equal_only(self, token: str) -> None:
        with pytest.raises(FieldError, match="^CompareContact.op: .* takes == or !="):
            CompareContact.from_csv_token(token)

    @pytest.mark.parametrize(
        "cell",
        ['TXT1>"A"', 'TXT1==""', "DS1==3000000000", "DH1==10000h", 'T:TXT1<"A"'],
    )
    def test_refusals_through_read_csv(self, tmp_path: Path, cell: str) -> None:
        with pytest.raises(FieldError, match="^CompareContact"):
            _read_condition(tmp_path, cell)

    # Either side takes a quote inside its text, and each quote between the outer quotes is
    # one character that the compare matches. $22 is a lone quote character.
    @pytest.mark.parametrize("text", _QUOTED)
    @pytest.mark.parametrize("op", ["==", "!="])
    @pytest.mark.parametrize("side", ["left", "right"])
    def test_a_quote_inside_text_is_kept_as_typed(self, side: str, op: str, text: str) -> None:
        left, right = (text, "TXT1") if side == "left" else ("TXT1", text)
        compare = CompareContact(op, left, right)
        assert (compare.left, compare.right) == (left, right)
        assert not refusals(compare)
        assert compare.to_csv() == f"{left}{op}{right}"
        assert CompareContact.from_csv_token(compare.to_csv()) == compare
        assert parse_condition_blob(compare.build_blob()) == compare

    def test_22_is_a_lone_quote(self) -> None:
        compare = CompareContact("==", "TXT1", "$22")
        assert compare.to_csv() == "TXT1==$22"
        assert parse_condition_blob(compare.build_blob()) == compare

    @pytest.mark.parametrize(
        ("left", "right", "field", "says"),
        [
            ('"' + "x" * 128 + '""', "TXT1", "left", "1 to 128 characters in quotes"),
            ("TXT1", '"' + "x" * 128 + '""', "right", "1 to 128 characters in quotes"),
            ('"A"\t"', "TXT1", "left", "printable ASCII"),
            ("TXT1", '"A"\x00"', "right", "no NUL"),
        ],
    )
    def test_a_text_with_a_quote_keeps_the_text_rules(
        self, left: str, right: str, field: str, says: str
    ) -> None:
        """A text with a quote inside it still holds 1 to 128 characters. Data A holds
        printable ASCII, and Data B the characters that CLICK keeps."""
        with pytest.raises(FieldError, match=f"^CompareContact.{field}: ") as info:
            CompareContact("==", left, right)
        assert says in str(info.value)

    # In Data A, a character code is $ and two hex digits, $00 to $FF. Each case has another
    # form.
    @pytest.mark.parametrize("code", ["$1", "$D", "$100", "$4142", "$G1"])
    def test_other_dollar_forms_refused_in_data_a(self, code: str) -> None:
        with pytest.raises(
            FieldError, match=r"^CompareContact.left: .* \$ and two hex digits, \$00 to \$FF"
        ):
            CompareContact(op="==", left=code, right="TXT1")

    # Data B also takes $ and one hex digit.
    @pytest.mark.parametrize("code", ["$", "$100", "$4142", "$G1"])
    def test_other_dollar_forms_refused_in_data_b(self, code: str) -> None:
        with pytest.raises(
            FieldError,
            match=r"^CompareContact.right: .* \$ and one or two hex digits, \$0 to \$FF",
        ):
            CompareContact(op="==", left="TXT1", right=code)

    @pytest.mark.parametrize("code", ["$1", "$D", "$d"])
    def test_one_digit_code_kept_as_typed_in_data_b(self, code: str) -> None:
        compare = CompareContact(op="==", left="TXT1", right=code)
        assert compare.right == code
        assert compare.to_csv() == f"TXT1=={code}"
        assert CompareContact.from_csv_token(f"TXT1=={code}") == compare
        tags = {0x3218: "4103", 0x6066: "TXT1", 0x6067: code, 0x21F7: "0"}
        assert kept(from_tags_condition("Compare", 0x2714, tags)) == compare

    # CLICK saves Data B empty for DH, so Data B refuses a hex constant that spells a
    # bank name. A leading 0 makes it hex.
    @pytest.mark.parametrize("value", ["DH", "dh", "Dh"])
    def test_a_bank_name_as_hex_refused_in_data_b(self, value: str) -> None:
        with pytest.raises(FieldError) as info:
            CompareContact(op="==", left="DH1", right=value)
        assert str(info.value) == (
            f"CompareContact.right: {value!r} is the bank name DH, not a hex constant. "
            "Write the hex constant with a leading 0, such as 0DH."
        )
        assert info.value.code == Code.INVALID_CONSTANT
        assert info.value.click_id is None
        assert CompareContact(op="==", left="DH1", right=f"0{value}").right == f"0{value}"

    def test_a_bank_name_as_hex_opposite_a_numeric_data_a_is_a_group_refusal(self) -> None:
        with pytest.raises(FieldError, match="not in one compare group") as info:
            CompareContact(op="==", left="DS1", right="DH")
        assert info.value.code == Code.COMPARE_MIXED_TYPES

    def test_a_bank_name_as_hex_stays_in_data_a(self) -> None:
        assert CompareContact(op="==", left="DH", right="DH1").left == "DH"

    def test_a_bank_name_as_hex_blob_keeps_its_refusal(self) -> None:
        tags = {0x3218: "4103", 0x6066: "DH1", 0x6067: "DH", 0x21F7: "0"}
        assert kept(from_tags_condition("Compare", 0x2714, tags), "CompareContact.right")

    def test_other_dollar_form_blob_keeps_its_refusal(self) -> None:
        tags = {0x3218: "4103", 0x6066: "TXT1", 0x6067: "$41", 0x21F7: "0"}
        assert isinstance(from_tags_condition("Compare", 0x2714, tags), CompareContact)
        compare = from_tags_condition("Compare", 0x2714, tags | {0x6066: "$4"})
        assert kept(compare, "CompareContact.left").left == "$4"
        compare = from_tags_condition("Compare", 0x2714, tags | {0x6067: "$G1"})
        assert kept(compare, "CompareContact.right").right == "$G1"

    @pytest.mark.parametrize(
        ("cell", "left", "op", "right"),
        [
            ('TXT1=="""', "TXT1", "==", '"""'),
            ('TXT1=="a"b"', "TXT1", "==", '"a"b"'),
            ('"A==B"==TXT1', '"A==B"', "==", "TXT1"),
            ('"A"!="B"!=TXT1', '"A"!="B"', "!=", "TXT1"),
            ('TXT1!="x<y"', "TXT1", "!=", '"x<y"'),
            ('TXT1=="A"=="B"', "TXT1", "==", '"A"=="B"'),
            # A split that leaves "" on one side is not a second reading.
            ('"A"=="B"==""', '"A"', "==", '"B"==""'),
            ('""=="A"!="B"', '""=="A"', "!=", '"B"'),
        ],
    )
    def test_a_quote_inside_text_reads_through_read_csv(
        self, tmp_path: Path, cell: str, left: str, op: str, right: str
    ) -> None:
        """The text runs from its first quote to its last, and the operator is outside it."""
        assert _read_condition(tmp_path, cell) == CompareContact(op, left, right)

    @pytest.mark.parametrize(
        ("left", "op", "right"),
        [
            ("TXT1", "==", '"A""B"'),
            ("TXT1", "==", '"A"B"'),
            ("TXT1", "==", '""""'),
            ("TXT1", "!=", '"""'),
            ('"A""B"', "==", "TXT1"),
            ('"A"B"', "!=", "TXT1"),
            ('""""', "==", "TXT1"),
            ('"""', "==", "TXT1"),
        ],
    )
    def test_clicks_save_of_a_quote_inside_text_decodes_as_the_compare(
        self, tmp_path: Path, left: str, op: CompareOp, right: str
    ) -> None:
        """CLICK saves Data A (0x6066) and Data B (0x6067) as typed. decode() reads the save
        as the compare, and write_csv writes it."""
        tags = {
            0x3218: COMPARE_OP_TO_FUNC[op],
            0x6066: left,
            0x6067: right,
            0x21F7: COMPARE_OP_TO_TYPE_IDX[op],
        }
        compare = from_tags_condition("Compare", 0x2714, tags)
        assert compare == CompareContact(op, left, right)
        assert not refusals(compare)
        assert parse_condition_blob(compare.build_blob()) == compare
        rung = _rung_with(compare)
        write_csv(tmp_path / "written.csv", [rung])
        assert read_csv(tmp_path / "written.csv") == [rung]

    @pytest.mark.parametrize(
        "cell", ['"A"=="B"=="C"', '"a"=="b"!="c"', '"A" == "B" == "C"', '"x"!="y"!="z"']
    )
    def test_a_cell_of_two_texts_that_reads_two_ways_is_refused(
        self, tmp_path: Path, cell: str
    ) -> None:
        """Two operators each have a quote on both sides, so the cell holds two compares."""
        with pytest.raises(CsvReadError, match="reads as a compare two ways"):
            CompareContact.from_csv_token(cell)
        with pytest.raises(CsvReadError, match="Put a TXT register on one side"):
            _read_condition(tmp_path, cell)

    def test_clicks_save_of_a_compare_that_reads_two_ways_writes_a_marker(
        self, tmp_path: Path
    ) -> None:
        """CLICK accepts Data A "A"=="B" with Data B "C". These are the tags of its save. The
        compare decodes, and its cell reads two ways. So write_csv writes that rung as a
        marker, and the rungs around it as they are."""
        tags = {0x3218: "4103", 0x6066: '"A"=="B"', 0x6067: '"C"', 0x21F7: "0"}
        compare = from_tags_condition("Compare", 0x2714, tags)
        assert compare == CompareContact("==", '"A"=="B"', '"C"')
        assert not refusals(compare)
        assert parse_condition_blob(compare.build_blob()) == compare
        plain = _rung_with(CompareContact("==", '"A"', '"C"'))
        path = tmp_path / "written.csv"
        with pytest.warns(UndecodedRungWarning, match="no CSV cell reads back as this compare"):
            write_csv(path, [plain, _rung_with(compare), plain])
        first, marker, last = read_csv(path)
        assert first == plain
        assert last == plain
        [undecoded] = [i for i in marker.instructions if isinstance(i, Undecoded)]
        assert undecoded.error == "no CSV cell reads back as this compare"
        assert (undecoded.rung, undecoded.row, undecoded.column) == (1, 0, 0)

    # In a Python regex, ``\d`` matches any Unicode digit, such as U+0663. CLICK reads only
    # 0 to 9 as digits, so these constants are refused.
    @pytest.mark.parametrize("token", ["DS1==\u0663", "DS1==1\u0663", "DF1==\u0663.5"])
    def test_unicode_digits_refused(self, token: str) -> None:
        with pytest.raises(FieldError, match="^CompareContact.right"):
            CompareContact.from_csv_token(token)

    def test_text_through_read_csv(self, tmp_path: Path) -> None:
        compare = _read_condition(tmp_path, 'TXT1!="="')
        assert isinstance(compare, CompareContact)
        assert (compare.left, compare.op, compare.right) == ("TXT1", "!=", '"="')

    @pytest.mark.parametrize(
        ("token", "op", "right"),
        [
            ('TXT1=="="', "==", '"="'),
            ('TXT1!="="', "!=", '"="'),
            ('TXT1==">"', "==", '">"'),
            ('TXT1!="<"', "!=", '"<"'),
            ('TXT1=="!"', "==", '"!"'),
            ("TXT1==$3D", "==", "$3D"),
        ],
    )
    def test_quoted_operator_characters(self, token: str, op: str, right: str) -> None:
        parsed = CompareContact.from_csv_token(token)
        assert (parsed.left, parsed.op, parsed.right) == ("TXT1", op, right)

    def test_text_blob_keeps_the_text_as_written(self) -> None:
        # The capture text_compare.bin shows that CLICK stores the one-character text "A" as
        # typed, quotes included.
        compare = CompareContact.from_csv_token('TXT1!="a"')
        blob = compare.build_blob()
        assert '"a"'.encode("utf-16-le") + bytes(2) in blob
        [rung] = decode(encode_rung(1, [[compare] + ["-"] * 30], [""]))
        assert rung.conditions[0][0] == compare

    def test_hex_suffix_case_keeps_bytes(self) -> None:
        upper = CompareContact.from_csv_token("DH1==FFFFH")
        assert upper.right == "FFFFH"
        assert b"FFFFH".decode().encode("utf-16-le") in upper.build_blob()

    @pytest.mark.parametrize(
        ("cell", "left", "op", "right"),
        [
            ('TXT1=="="', "TXT1", "==", '"="'),
            ('TXT1!="<"', "TXT1", "!=", '"<"'),
            ('TXT1==">"', "TXT1", "==", '">"'),
            ('"<"==TXT1', '"<"', "==", "TXT1"),
            ('">"!=TXT1', '">"', "!=", "TXT1"),
            # split_comparison skips the operators inside a pair of quotes, so it splits
            # this cell at !=.
            ('"a>=b"!=TXT1', '"a>=b"', "!=", "TXT1"),
        ],
    )
    def test_csv_token_parser_skips_quoted_operators(
        self, cell: str, left: str, op: str, right: str
    ) -> None:
        node = parse_condition_token(cell)
        assert isinstance(node, ComparisonCondition)
        assert (node.left, node.op, node.right) == (left, op, right)

    def test_wire_down_prefix_is_refused(self) -> None:
        with pytest.raises(CsvReadError, match=r"Wrap the contact in a Tee"):
            CompareContact.from_csv_token('T:TXT1!=">"')


_COILS = ("out", "latch", "reset")


def _read_af(tmp_path: Path, af: str) -> object:
    path = tmp_path / "rung.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        w.writerow(["R", "X1"] + ["-"] * 30 + [af])
    return read_csv(path)[0].instructions[0]


def _read_condition(tmp_path: Path, cell: str) -> object:
    path = tmp_path / "rung.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        w.writerow(["R", cell] + ["-"] * 30 + ["out(Y001)"])
    return read_csv(path)[0].conditions[0][0]


class TestCoil:
    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("op", ["Y001", "C1", "SC50"])
    def test_banks_accepted(self, tmp_path: Path, name: str, op: str) -> None:
        coil = _read_af(tmp_path, f"{name}({op})")
        assert isinstance(coil, Coil) and coil.operand == op

    # Out, Set and Reset refuse a bank they do not take with OBJ-004.
    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("op", ["X001", "T1", "CT1", "DS1"])
    def test_other_banks_refused(self, tmp_path: Path, name: str, op: str) -> None:
        with pytest.raises(AddressError, match=rf"^Coil.operand: '{op}' .*takes Y, C, SC"):
            _read_af(tmp_path, f"{name}({op})")
        with pytest.raises(AddressError, match="^Coil.operand"):
            Coil(op, kind=name)

    # Set and Reset take the same SC list as Out.
    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("op", ["SC50", "SC51", "SC171", "SC303", "SC326"])
    def test_writable_sc_accepted(self, tmp_path: Path, name: str, op: str) -> None:
        Coil(op, kind=name)
        assert isinstance(_read_af(tmp_path, f"{name}({op})"), Coil)

    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("op", ["SC1", "SC52", "SC327", "SC1000"])
    def test_other_sc_refused(self, tmp_path: Path, name: str, op: str) -> None:
        message = rf"^Coil.operand: '{op}' is not a writable SC bit; a coil writes SC50, SC51,"
        with pytest.raises(AddressError, match=message):
            _read_af(tmp_path, f"{name}({op})")
        with pytest.raises(AddressError, match=message):
            Coil(op, kind=name)

    def test_writable_sc_is_the_dialog_list(self) -> None:
        # These are the 25 SC bits that CLICK's address picker lists.
        assert WRITABLE_SC == {
            50, 51, 53, 55, 60, 61, 65, 66, 67, 75, 76, 120, 121,
            162, 165, 168, 171, 303, 304, 305, 306, 323, 324, 325, 326,
        }  # fmt: skip

    @pytest.mark.parametrize("token", ["out", "latch", "reset", "toggle"])
    @pytest.mark.parametrize("op", ["SC1", "SC50"])
    def test_immediate_sc_names_the_immediate_rule(
        self, tmp_path: Path, token: str, op: str
    ) -> None:
        with pytest.raises(FieldError, match=f"'{op}' is not allowed; an immediate coil takes Y"):
            _read_af(tmp_path, f"{token}(immediate({op}))")

    @pytest.mark.parametrize("name", _COILS)
    def test_sc_range_checks_both_ends(self, tmp_path: Path, name: str) -> None:
        # The check tests only the two ends of an SC range. SC50..SC53 is accepted although
        # SC52 is not writable.
        coil = _read_af(tmp_path, f"{name}(SC50..SC53)")
        assert isinstance(coil, Coil) and coil.range_end == "SC53"
        assert isinstance(_read_af(tmp_path, f"{name}(SC50..SC51)"), Coil)
        with pytest.raises(AddressError, match="^Coil.range_end: 'SC52' is not a writable"):
            _read_af(tmp_path, f"{name}(SC50..SC52)")
        with pytest.raises(AddressError, match="^Coil.operand: 'SC1' is not a writable"):
            _read_af(tmp_path, f"{name}(SC1..SC50)")

    def test_immediate_only_on_y(self) -> None:
        Coil("Y1", immediate=True)
        Coil("Y1", range_end="Y4", immediate=True)
        with pytest.raises(FieldError, match="^Coil.operand"):
            Coil("C1", immediate=True)
        with pytest.raises(FieldError, match="^Coil.operand"):
            Coil("C1", kind="latch", immediate=True)

    def test_immediate_range_ends_both_y(self) -> None:
        with pytest.raises(FieldError, match="^Coil.range_end"):
            Coil("Y1", kind="latch", range_end="C2", immediate=True)

    @pytest.mark.parametrize("name", _COILS)
    def test_immediate_range_crosses_a_module(self, tmp_path: Path, name: str) -> None:
        coil = _read_af(tmp_path, f"{name}(immediate(Y001..Y101))")
        assert isinstance(coil, Coil) and coil.immediate and coil.range_end == "Y101"

    @pytest.mark.parametrize("name", _COILS)
    def test_whole_c_bank_range(self, tmp_path: Path, name: str) -> None:
        coil = _read_af(tmp_path, f"{name}(C1..C2000)")
        assert isinstance(coil, Coil) and coil.range_end == "C2000"

    # Out, Set and Reset refuse a range whose ends are in different banks with OBJ-008.
    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("token", ["C5..Y5", "C1..SC50", "Y1..C2"])
    def test_range_same_bank(self, tmp_path: Path, name: str, token: str) -> None:
        with pytest.raises(FieldError, match="^Coil.range_end: .* must stay in it"):
            _read_af(tmp_path, f"{name}({token})")
        start, end = token.split("..")
        with pytest.raises(FieldError, match="^Coil.range_end"):
            Coil(start, kind=name, range_end=end)

    # Out, Set and Reset refuse a range whose end is below its start, such as C9..C1, with
    # OBJ-009. They refuse a range with the same address at both ends, such as C5..C5, with
    # OBJ-012.
    @pytest.mark.parametrize("name", _COILS)
    @pytest.mark.parametrize("token", ["C9..C1", "C5..C5", "Y101..Y16", "Y001..Y1"])
    def test_range_ascends(self, tmp_path: Path, name: str, token: str) -> None:
        with pytest.raises(FieldError, match="lower to a higher"):
            _read_af(tmp_path, f"{name}({token})")
        start, end = token.split("..")
        with pytest.raises(FieldError, match="^Coil.range_end: .* is not above"):
            Coil(start, kind=name, range_end=end)

    @pytest.mark.parametrize("name", _COILS)
    def test_range_accepted(self, name: str) -> None:
        Coil("C1", kind=name, range_end="C5")
        Coil("Y16", kind=name, range_end="Y101")
        Coil("C1", kind=name, range_end="C2")


class TestOutVariant:
    @pytest.mark.parametrize("op", ["Y1", "C1", "SC50", "SC326"])
    def test_target_banks(self, op: str) -> None:
        OutVariant(kind="toggle", operand=op)
        timed(operand=op)

    @pytest.mark.parametrize("op", ["X1", "T1", "DS1"])
    def test_target_refused(self, op: str) -> None:
        with pytest.raises(AddressError, match="^OutVariant.operand"):
            OutVariant(kind="toggle", operand=op)

    # The writable SC list applies to the variants too.
    @pytest.mark.parametrize("op", ["SC1", "SC52", "SC327"])
    def test_other_sc_refused(self, tmp_path: Path, op: str) -> None:
        message = rf"^OutVariant.operand: '{op}' is not a writable SC bit"
        with pytest.raises(AddressError, match=message):
            OutVariant(kind="toggle", operand=op)
        with pytest.raises(AddressError, match=message):
            debounce(operand=op)
        with pytest.raises(AddressError, match=message):
            _read_af(tmp_path, f"toggle({op})")

    def test_writable_sc_through_read_csv(self, tmp_path: Path) -> None:
        variant = _read_af(tmp_path, "toggle(SC50)")
        assert isinstance(variant, OutVariant) and variant.operand == "SC50"

    def test_toggle_immediate_only_on_y(self) -> None:
        OutVariant(kind="toggle", operand="Y1", immediate=True)
        with pytest.raises(FieldError, match="^OutVariant.operand"):
            OutVariant(kind="toggle", operand="C1", immediate=True)

    def test_accumulators_are_td(self) -> None:
        for acc in ("DS1", "T1", "TD0", "TD501", "CTD1"):
            with pytest.raises(AddressError, match="^OutVariant.on_acc"):
                timed(on_acc=acc)
        with pytest.raises(AddressError, match="^OutVariant.off_acc"):
            debounce(off_acc="DS2")

    @pytest.mark.parametrize("preset", ["0", "7", "32767", "00032767", "DS1", "DS4500"])
    def test_debounce_presets(self, preset: str) -> None:
        debounce(on_preset=preset, off_preset=preset)

    # Debounce, timed and flasher refuse a preset above 32767 with OBJ-005.
    @pytest.mark.parametrize("preset", ["32768", "99999", "9" * 5000])
    def test_preset_above_32767_refused(self, preset: str) -> None:
        with pytest.raises(
            FieldError,
            match="^OutVariant.on_preset: .* is outside 0 to 32767",
        ):
            debounce(on_preset=preset)
        with pytest.raises(
            FieldError,
            match="^OutVariant.off_preset: .* is outside 0 to 32767",
        ):
            debounce(off_preset=preset)
        with pytest.raises(FieldError, match="is outside [01] to 32767"):
            timed(on_preset=preset)
        with pytest.raises(FieldError, match="is outside [01] to 32767"):
            OutVariant(
                kind="flasher", operand="C1", on_acc="TD1", on_preset="1",
                off_acc="TD2", off_preset=preset, unit="Tms",
            )  # fmt: skip

    def test_preset_cap_through_read_csv(self, tmp_path: Path) -> None:
        good = "timed(C1,on_acc=TD1,on_preset=32767,unit=Tm)"
        assert isinstance(_read_af(tmp_path, good), OutVariant)
        with pytest.raises(FieldError, match="is outside [01] to 32767"):
            _read_af(tmp_path, good.replace("32767", "32768"))

    # Debounce and flasher refuse one TD register for both the on phase and the off phase,
    # with OBJ-012.
    @pytest.mark.parametrize(("on_acc", "off_acc"), [("TD1", "TD1"), ("TD1", "TD001")])
    def test_same_accumulator_refused(self, tmp_path: Path, on_acc: str, off_acc: str) -> None:
        message = "^OutVariant.off_acc: .* needs two different TD registers"
        with pytest.raises(FieldError, match=message):
            debounce(on_acc=on_acc, off_acc=off_acc)
        token = f"flasher(C1,on_acc={on_acc},on_preset=5,off_acc={off_acc},off_preset=5,unit=Ts)"
        with pytest.raises(FieldError, match=message):
            _read_af(tmp_path, token)

    # CLICK saves a debounce that has only an on phase or only an off phase.
    @pytest.mark.parametrize(
        "token",
        [
            "debounce(C1,on_acc=TD1,on_preset=100,unit=Tms)",
            "debounce(C1,off_acc=TD1,off_preset=DS1,unit=Ts)",
        ],
    )
    def test_one_phase_debounce(self, tmp_path: Path, token: str) -> None:
        variant = _read_af(tmp_path, token)
        assert isinstance(variant, OutVariant) and variant.to_csv() == token
        assert OutVariant.from_csv_token(variant.to_csv()) == variant

    def test_one_phase_debounce_fields(self) -> None:
        on_only = debounce(off_acc="", off_preset="")
        assert (on_only.off_acc, on_only.off_preset) == ("", "")
        # The check that the two phases use different TD registers runs only when both
        # phases are filled.
        debounce(on_acc="", on_preset="", off_acc="TD1")

    def test_debounce_needs_a_phase(self, tmp_path: Path) -> None:
        # A debounce with both phases empty is refused with OBJ-006.
        message = "^OutVariant.on_preset: debounce needs an on phase or an off phase"
        with pytest.raises(FieldError, match=message):
            debounce(on_acc="", on_preset="", off_acc="", off_preset="")
        with pytest.raises(FieldError, match=message):
            _read_af(tmp_path, "debounce(C1,unit=Tms)")

    def test_half_filled_phase_refused(self, tmp_path: Path) -> None:
        with pytest.raises(FieldError, match="^OutVariant.off_preset"):
            debounce(off_preset="")
        with pytest.raises(AddressError, match="^OutVariant.on_acc"):
            debounce(on_acc="")
        with pytest.raises(FieldError, match="^OutVariant.off_preset"):
            _read_af(tmp_path, "debounce(C1,on_acc=TD1,on_preset=5,off_acc=TD2,unit=Tms)")

    def test_flasher_needs_both_phases(self, tmp_path: Path) -> None:
        with pytest.raises(FieldError, match="^OutVariant.off_acc"):
            OutVariant(kind="flasher", operand="C1", on_acc="TD1", on_preset="5", unit="Tms")
        with pytest.raises(ValueError, match="missing keyword"):
            _read_af(tmp_path, "flasher(C1,on_acc=TD1,on_preset=5,unit=Tms)")

    @pytest.mark.parametrize("preset", ["", "1.5", "TD1", "DS0", "DD1", "1h"])
    def test_bad_presets(self, preset: str) -> None:
        with pytest.raises(FieldError, match="^OutVariant.on_preset"):
            debounce(on_preset=preset)
        with pytest.raises(FieldError, match="^OutVariant.off_preset"):
            debounce(off_preset=preset)

    @pytest.mark.parametrize("preset", ["-1", "+5", "-2147483649"])
    def test_signed_preset_refused_as_unsigned(self, preset: str) -> None:
        with pytest.raises(FieldError, match="takes no sign"):
            debounce(on_preset=preset)

    # Python's int() refuses a string of more than 4300 digits. The check must still read
    # 5000 zeros and a 1 as the integer 1, and refuse 5000 ones with a FieldError, not crash.
    def test_long_leading_zeros_read_as_their_value(self) -> None:
        long_one = "0" * 5000 + "1"
        for make in (debounce, timed):
            assert make(on_preset=long_one).on_preset == long_one
        debounce(off_preset=long_one)
        OutVariant(
            kind="flasher", operand="C1", on_acc="TD1", on_preset=long_one,
            off_acc="TD2", off_preset=long_one, unit="Tms",
        )  # fmt: skip
        for make in (debounce, timed):
            with pytest.raises(FieldError, match="^OutVariant.on_preset"):
                make(on_preset="1" * 5000)

    def test_preset_floors(self) -> None:
        debounce(on_preset="0")
        for kind_args in (
            {"kind": "flasher", "off_acc": "TD2", "off_preset": "1"},
            {"kind": "timed"},
        ):
            with pytest.raises(FieldError, match="is outside 1 to 32767"):
                OutVariant(
                    **{
                        "operand": "C1",
                        "on_acc": "TD1",
                        "on_preset": "0",
                        "unit": "Tms",
                        **kind_args,
                    }
                )

    def test_maintained_timed_only(self) -> None:
        timed(maintained=True)
        with pytest.raises(FieldError, match="^OutVariant.maintained"):
            debounce(maintained=True)
        with pytest.raises(FieldError, match="^OutVariant.maintained"):
            OutVariant(kind="toggle", operand="C1", maintained=True)

    def test_unused_fields_refused(self) -> None:
        with pytest.raises(FieldError, match="^OutVariant.on_acc: 'Q77' is not used by toggle"):
            OutVariant(kind="toggle", operand="C1", on_acc="Q77")
        with pytest.raises(FieldError, match="^OutVariant.off_acc"):
            timed(off_acc="TD2")
        with pytest.raises(FieldError, match="^OutVariant.off_preset"):
            timed(off_preset="5")
        with pytest.raises(FieldError, match="^OutVariant.unit"):
            OutVariant(kind="toggle", operand="C1", unit="Ts")
        with pytest.raises(FieldError, match="^OutVariant.immediate"):
            timed(operand="Y1", immediate=True)

    @pytest.mark.parametrize(
        ("kwargs", "field"),
        [
            ({"kind": "toggle", "operand": "C1", "on_acc": "TD1"}, "on_acc"),
            ({"kind": "toggle", "operand": "C1", "on_preset": "5"}, "on_preset"),
            ({"kind": "toggle", "operand": "C1", "off_acc": "TD2"}, "off_acc"),
            ({"kind": "toggle", "operand": "C1", "off_preset": "5"}, "off_preset"),
            ({"kind": "toggle", "operand": "C1", "unit": "Ts"}, "unit"),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                    "off_acc": "TD2",
                },
                "off_acc",
            ),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                    "off_preset": "5",
                },
                "off_preset",
            ),
        ],
    )
    def test_every_unused_field_refused(self, kwargs: dict, field: str) -> None:
        with pytest.raises(FieldError, match=f"^OutVariant.{field}: .* is not used by"):
            OutVariant(**kwargs)

    def test_toggle_and_timed_accept_empty_unused_fields(self) -> None:
        OutVariant(kind="toggle", operand="C1")
        timed()

    def test_csv_refuses_unused_field(self) -> None:
        with pytest.raises(ValueError, match="toggle takes only the coil.s address"):
            OutVariant.from_csv_token("toggle(C1,on_acc=TD1)")
        with pytest.raises(ValueError, match=r"timed\(\.\.\.\) does not accept off_acc="):
            OutVariant.from_csv_token("timed(C1,on_acc=TD1,on_preset=5,off_acc=TD2,unit=Tms)")

    @staticmethod
    def _decoded_tags(variant: OutVariant, **extra: str) -> dict[int, str]:
        names = {
            "range_end": 0x6067,
            "on_preset": 0x60B3,
            "on_acc": 0x60B4,
            "off_preset": 0x60B5,
            "off_acc": 0x60B6,
            "immediate": 0x11F5,
            "toggle": 0x1246,
            "maintained": 0x1247,
            "unit": 0x21F9,
        }
        tags = {
            0x6066: variant.operand,
            0x60B3: variant.on_preset,
            0x60B4: variant.on_acc,
            0x60B5: variant.off_preset,
            0x60B6: variant.off_acc,
            0x1246: "1" if variant.kind == "toggle" else "0",
            0x3218: variant.func_code,
            0x21F9: TIMER_UNIT_TO_INDEX[variant.unit] if variant.unit else "0",
        }
        return {**tags, **{names[k]: v for k, v in extra.items()}}

    @pytest.mark.parametrize(
        ("kwargs", "extra"),
        [
            ({"kind": "toggle", "operand": "C1"}, {"on_acc": "Q77"}),
            ({"kind": "toggle", "operand": "C1"}, {"on_preset": "5"}),
            ({"kind": "toggle", "operand": "C1"}, {"off_acc": "TD2"}),
            ({"kind": "toggle", "operand": "C1"}, {"off_preset": "5"}),
            ({"kind": "toggle", "operand": "C1"}, {"unit": "2"}),
            ({"kind": "toggle", "operand": "C1"}, {"maintained": "1"}),
            ({"kind": "toggle", "operand": "C1"}, {"range_end": "C5"}),
            ({"kind": "toggle", "operand": "C1"}, {"toggle": "0"}),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                },
                {"off_acc": "TD2"},
            ),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                },
                {"off_preset": "5"},
            ),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                },
                {"immediate": "1"},
            ),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                },
                {"maintained": "1"},
            ),
            (
                {
                    "kind": "timed",
                    "operand": "C1",
                    "on_acc": "TD1",
                    "on_preset": "5",
                    "unit": "Tms",
                },
                {"toggle": "1"},
            ),
        ],
    )
    def test_decode_leaves_blob_with_unused_value_to_raw(self, kwargs: dict, extra: dict) -> None:
        variant = OutVariant(**kwargs)
        assert from_tags_af("Out", 0x2715, self._decoded_tags(variant)) == variant
        assert from_tags_af("Out", 0x2715, self._decoded_tags(variant, **extra)) is None

    def test_full_decode_of_unused_value_is_raw_and_reencodes_identically(self) -> None:
        good = OutVariant(kind="toggle", operand="C1")
        blob = good.build_blob()
        # Put Q77 into the empty on_acc field by rebuilding the blob with that value.
        from laddercodec.binary_helpers import _build_blob
        from laddercodec.instructions.out_variant import _OUT_VARIANT_TAGS

        values = good._tag_values()
        values[3] = "Q77"
        bad = _build_blob("Out", 0x2715, _OUT_VARIANT_TAGS, values)
        assert bad != blob
        [rung] = decode(encode_rung(1, [["-"] * 31], [RawInstruction("Out", bad)]))
        raw = rung.instructions[0]
        assert isinstance(raw, RawInstruction)
        assert raw.blob == bad
        again = RawInstruction.from_csv_token(raw.to_csv())
        assert again.blob == bad
        assert decode(encode_rung(1, [["-"] * 31], [again]))[0].instructions[0] == raw

    def test_bad_unit_is_a_field_error_on_construction(self) -> None:
        with pytest.raises(FieldError, match="^OutVariant.unit"):
            timed(unit="x")
        with pytest.raises(FieldError, match="^OutVariant.unit"):
            debounce(unit="Tm")
        timed(unit="Tm")

    def test_csv_unit_error_keeps_its_message(self) -> None:
        token = "debounce(C1,on_acc=TD1,on_preset=1,off_acc=TD2,off_preset=1,unit=Tm)"
        with pytest.raises(FieldError, match="does not support unit"):
            OutVariant.from_csv_token(token)


class TestDecodeRefusal:
    """A blob whose stored values fail the checks decodes as its instruction, and the
    instruction keeps the refusal. A blob that stores a value not in CLICK's display form,
    such as X1 for X001, is left unparsed."""

    @pytest.mark.parametrize(
        ("left", "right", "type_idx", "field"),
        [
            ("TXT1", '""', "0", "CompareContact.right"),  # empty text
            ("TXT1", '"A"', "2", "CompareContact.op"),  # > with text as Data A
            ("DS1", "3000000000", "0", "CompareContact.right"),  # outside int32
            ("DH1", "10000h", "0", "CompareContact.right"),  # above FFFFh
            ("TXT1", '"' + "A" * 129 + '"', "0", "CompareContact.right"),  # over 128 characters
        ],
    )
    def test_refused_compare_blob_keeps_its_refusal(
        self, left: str, right: str, type_idx: str, field: str
    ) -> None:
        tags = {0x3218: "4103", 0x6066: left, 0x6067: right, 0x21F7: type_idx}
        compare = kept(from_tags_condition("Compare", 0x2714, tags), field)
        assert (compare.left, compare.right) == (left, right)
        with pytest.raises(FieldError):
            encode_rung(1, [[compare, *["-"] * 30]], [Coil("Y001")])

    def test_multi_character_compare_blob_decodes(self) -> None:
        tags = {0x3218: "4103", 0x6066: "TXT771", 0x6067: '"AB"', 0x21F7: "0"}
        compare = from_tags_condition("Compare", 0x2714, tags)
        assert isinstance(compare, CompareContact) and compare.right == '"AB"'

    def test_quoted_character_code_compare_blob_decodes(self) -> None:
        tags = {0x3218: "4103", 0x6066: "TXT1", 0x6067: '"$41"', 0x21F7: "0"}
        compare = from_tags_condition("Compare", 0x2714, tags)
        assert isinstance(compare, CompareContact) and compare.right == '"$41"'

    def test_one_character_compare_blob_decodes(self) -> None:
        tags = {0x3218: "4104", 0x6066: "TXT1", 0x6067: '"A"', 0x21F7: "1"}
        compare = from_tags_condition("Compare", 0x2714, tags)
        assert isinstance(compare, CompareContact) and compare.right == '"A"'

    @pytest.mark.parametrize(
        ("on_preset", "off_acc", "field"),
        [("32768", "TD2", "OutVariant.on_preset"), ("5", "TD1", "OutVariant.off_acc")],
    )
    def test_refused_debounce_blob_keeps_its_refusal(
        self, on_preset: str, off_acc: str, field: str
    ) -> None:
        tags = {
            0x6066: "C1", 0x60B3: on_preset, 0x60B4: "TD1", 0x60B5: "5", 0x60B6: off_acc,
            0x21F9: TIMER_UNIT_TO_INDEX["Tms"], 0x2248: "1", 0x3218: "8226",
        }  # fmt: skip
        variant = kept(from_tags_af("Out", 0x2715, tags), field)
        assert (variant.kind, variant.on_preset, variant.off_acc) == (
            "debounce",
            on_preset,
            off_acc,
        )
        tags[0x60B3], tags[0x60B6] = "5", "TD2"
        assert kept(from_tags_af("Out", 0x2715, tags)) == OutVariant(
            kind="debounce", operand="C1", on_acc="TD1", on_preset="5", off_acc="TD2",
            off_preset="5", unit="Tms",
        )  # fmt: skip

    def test_refused_contact_blob_keeps_its_refusal(self) -> None:
        contact = kept(from_tags_condition("ContactNO", 0x2711, {0x6065: "DS1"}), "Contact.operand")
        assert contact.operand == "DS1"

    def test_coil_blob_not_in_display_form_is_left_unparsed(self) -> None:
        tags = {0x6066: "X1", 0x6067: "", 0x3218: "8193"}
        assert from_tags_af("Out", 0x2715, tags) is None

    @pytest.mark.parametrize(
        ("type_code", "operand", "range_end", "func_code", "field"),
        [
            (0x2715, "SC52", "", "8193", "Coil.operand"),  # Out of a read-only SC
            (0x2716, "X001", "", "8195", "Coil.operand"),  # Set of X
            (0x2717, "C9", "C1", "8219", "Coil.range_end"),  # Reset of a reversed range
        ],
    )
    def test_refused_coil_blobs_keep_their_refusal(
        self, type_code: int, operand: str, range_end: str, func_code: str, field: str
    ) -> None:
        tags = {0x6066: operand, 0x6067: range_end, 0x3218: func_code}
        coil = kept(from_tags_af("Out", type_code, tags), field)
        assert (coil.operand, coil.range_end or "") == (operand, range_end)
