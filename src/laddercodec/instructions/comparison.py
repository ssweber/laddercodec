"""The ``CompareContact`` instruction, a contact that compares two values.

Its binary class name is ``"Compare"`` and its type marker is 0x2714. It uses one of six
operators: EQ, NE, GT, LT, GE and LE.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from ..binary_helpers import tag_int, tag_value
from ..codes import Code
from ..errors import CsvReadError
from ..model import (
    Condition,
    FieldError,
    InstructionType,
    Reason,
)
from ..operands.address import ADDRESS_BANKS, read_typed_address
from ..operands.checks import ALL_KINDS, Constants, Refusals, check_kept_text, check_operand
from ..operands.constants import HEX16_MAX, Kind
from ..operands.message import Op, operand, says
from ..operands.unchecked import AllowsRefusals, read_in_another_form
from .contact import refuse_down_prefix
from .family import ConditionInstructionFamilySpec

# ---------------------------------------------------------------------------
# Func code tables
# ---------------------------------------------------------------------------

CompareOp = Literal["==", "!=", ">", "<", ">=", "<="]
"""The operator of a compare contact or a Search."""

#: The operator of each compare func code.
COMPARE_FUNC_CODES: dict[str, CompareOp] = {
    "4103": "==",
    "4104": "!=",
    "4105": ">",
    "4106": "<",
    "4108": ">=",
    "4109": "<=",
}

#: The compare func code of each operator.
COMPARE_OP_TO_FUNC: dict[str, str] = {v: k for k, v in COMPARE_FUNC_CODES.items()}

#: The compare type index of each operator. The blob stores it in field 3, counting from 0.
COMPARE_OP_TO_TYPE_IDX: dict[str, str] = {
    "==": "0",
    "!=": "1",
    ">": "2",
    "<": "3",
    ">=": "4",
    "<=": "5",
}

#: The operator of each compare type index, for ``from_tags``.
_TYPE_IDX_TO_OP: dict[str, CompareOp] = {
    "0": "==",
    "1": "!=",
    "2": ">",
    "3": "<",
    "4": ">=",
    "5": "<=",
}


#: The operators of a compare token, longest first, so that ``>=`` is read before ``>``.
_OPS = ("==", "!=", ">=", "<=", ">", "<")


def split_comparison(token: str) -> tuple[str, str, str] | None:
    """Split ``left<op>right`` at its operator, outside quoted text.

    A side that is quoted text runs as typed from its first quote to its last, and each
    quote between them is a character of the text.

    - If the token starts with a quote and does not end with one, the left side is text.
      The operator is the first one after the last quote: ``"A==B"==TXT1``.
    - If the token ends with a quote and does not start with one, the right side is text.
      The operator is the first one before the first quote: ``TXT1!="x<y"``.
    - If the token starts and ends with a quote, both sides are text. The operator is the
      one that leaves a text of at least one character on each side: ``"A"=="B"``. Such a
      side starts and ends with a quote, spaces aside. If two operators do that, as in
      ``"A"=="B"=="C"``, the token reads two ways, and :class:`~laddercodec.CsvReadError`
      is raised. If no operator does, the token is read as any other token is.

    In any other token, a quote starts a text that ends at the next quote, and an operator
    inside that text does not count. A quote with no closing quote is an ordinary
    character.

    Return ``(left, op, right)``, or None when there is no operator or one side is empty.
    """
    first, last = token.find('"'), token.rfind('"')
    if first < last:
        left_text = token[:first].strip() == ""
        right_text = token[last + 1 :].strip() == ""
        if left_text and not right_text:
            return _split_at(token, range(last + 1, len(token)))
        if right_text and not left_text:
            return _split_at(token, range(first))
        if left_text and right_text:
            found = _split_texts(token, range(first + 1, last))
            if found is not None:
                return found
    return _split_outside_pairs(token)


def _split_at(token: str, at: range) -> tuple[str, str, str] | None:
    """Split *token* at the first operator that starts at an index in *at*."""
    for i in at:
        for op in _OPS:
            if token.startswith(op, i):
                left, right = token[:i].strip(), token[i + len(op) :].strip()
                return (left, op, right) if left and right else None
    return None


def _split_texts(token: str, at: range) -> tuple[str, str, str] | None:
    """Split *token* at the operator that starts at an index in *at* and leaves a text of at
    least one character on each side.  Return None if no operator does.  Raise
    :class:`~laddercodec.CsvReadError` if two operators do."""
    found: list[tuple[str, str, str]] = []
    for i in at:
        for op in _OPS:
            if not token.startswith(op, i):
                continue
            left, right = token[:i].strip(), token[i + len(op) :].strip()
            # Each side starts with a quote, so a side that ends with a quote and has at
            # least 3 characters is a text of at least one character.
            if len(left) >= 3 and left[-1] == '"' and len(right) >= 3 and right[0] == '"':
                found.append((left, op, right))
    if len(found) > 1:
        (a, a_op, b), (c, c_op, d) = found[:2]
        raise CsvReadError(
            f"{token!r} reads as a compare two ways: {a} {a_op} {b}, and {c} {c_op} {d}. "
            f"Put a TXT register on one side, such as TXT1{c_op}{d}."
        )
    return found[0] if found else None


def _split_outside_pairs(token: str) -> tuple[str, str, str] | None:
    """Split *token* at the first operator outside a pair of quotes."""
    i = 0
    while i < len(token):
        if token[i] == '"':
            close = token.find('"', i + 1)
            if close > i:
                i = close + 1
                continue
        for op in _OPS:
            if token.startswith(op, i):
                left, right = token[:i].strip(), token[i + len(op) :].strip()
                return (left, op, right) if left and right else None
        i += 1
    return None


# ---------------------------------------------------------------------------
# Operand rules
# ---------------------------------------------------------------------------

#: The data banks that a compare accepts, in three groups. Both operands of a compare must be
#: in the same group. A Search value address and its table are in one group too.
GROUP_BANKS: dict[str, frozenset[str]] = {
    "hex": frozenset({"XD", "YD", "DH"}),
    "numeric": frozenset({"TD", "CTD", "DS", "DD", "DF", "SD"}),
    "text": frozenset({"TXT"}),
}
_DATA_BANKS = frozenset().union(*GROUP_BANKS.values())


def bank_group(bank: str) -> str | None:
    """Return the group of ``bank`` in :data:`GROUP_BANKS`, or None for a bank in no group."""
    return next((group for group, banks in GROUP_BANKS.items() if bank in banks), None)


#: The constants Data A takes. A compare accepts every kind of constant. A hex constant must
#: fit in 16 bits. A real constant must fit float32, and CLICK refuses a larger one with
#: OBJ-005. Text holds printable ASCII only. It may hold a quote, and each quote between the
#: outer quotes is one character that the compare matches.
_DATA_A = Constants(ALL_KINDS, hex_high=HEX16_MAX, real_id="OBJ-005", quote=True)
#: The constants that Data B accepts. They are Data A's, with two differences. ``$`` and
#: one hex digit (``$1``) is a character code, kept as typed. Text may hold any character
#: that CLICK keeps, and :func:`_operand_group` checks it. The contact also refuses a hex
#: constant that spells a bank name (``DH``) in Data B, opposite a hex Data A.
_DATA_B = replace(_DATA_A, one_digit_char=True, printable=False)

_CONSTANT_GROUPS = {Kind.HEX: "hex", Kind.INTEGER: "numeric", Kind.FLOAT: "numeric"}

#: The operators that CLICK offers when Data A is text. If you type TXT1 into Data A, the
#: dialog hides >, <, >= and <=, and leaves only = and != to choose from.
_TEXT_OPS = ("==", "!=")


def _operand_group(
    value: str, name: str, constants: Constants, other: tuple[str, Constants] | None = None
) -> str:
    """Return the group of a compare operand: ``"hex"``, ``"numeric"`` or ``"text"``.

    Raise :class:`FieldError` if the operand is neither an address in a data bank that a
    compare accepts nor one of the ``constants`` that its side of the dialog accepts.
    ``other`` is the other operand and its constants. The address that a refusal suggests
    is in the other operand's group. Opposite an operand that is not text, the refusal of
    text names no ``$hh`` code."""
    to_word: tuple[str, Constants] | None = None  # the other operand, once this one is refused
    try:
        operand = check_operand(value, name, _DATA_BANKS, constants)
    except FieldError:
        if other is None:
            raise
        to_word = other
    if to_word is not None:
        # The other operand changes only the text of a refusal.  Working out its group takes
        # a full check of it, so this is done only when this operand is refused.  It is done
        # outside the except clause, so that the refusal raised here does not chain to the
        # first one.
        group = _group_or_none(*to_word)
        example = None if group is None else GROUP_BANKS[group]
        if group is not None and group != "text":
            constants = replace(constants, char_code=False)
        operand = check_operand(value, name, _DATA_BANKS, constants, example=example)
    const = operand.constant
    if const is not None:
        if const.kind is Kind.TEXT and not constants.printable:
            check_kept_text(value, str(const.value), name)
        return _CONSTANT_GROUPS.get(const.kind, "text")
    return next(group for group, banks in GROUP_BANKS.items() if operand.bank in banks)


def _group_or_none(value: object, constants: Constants) -> str | None:
    """Return the group of the compare operand ``value`` (:func:`_operand_group`), or None
    if ``value`` is not text or its side of the dialog refuses it."""
    if not isinstance(value, str):
        return None
    try:
        return _operand_group(value, "CompareContact.operand", constants)
    except FieldError:
        return None


# ---------------------------------------------------------------------------
# Tag constants
# ---------------------------------------------------------------------------

_COMPARE_TAGS = (0x3218, 0x6066, 0x6067, 0x21F7, 0x0000)

_COMPARE_FORM = (
    "Could not read {!r} as a compare contact. Write two operands joined by ==, !=, <, >, <= "
    "or >=, such as DS1==1."
)

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CompareContact(Condition, AllowsRefusals):
    """A comparison contact (EQ, NE, GT, LT, GE, LE).

    It sits in a condition column, like any contact. Its binary class name is ``Compare``
    and its type marker is 0x2714.
    """

    op: CompareOp
    left: str  # left operand, e.g. "DS1"
    right: str  # right operand or literal, e.g. "1", "DS2", "1.1", "FFFFh", '"A"', "$41"

    def __post_init__(self) -> None:  # ty: ignore[invalid-dataclass]
        with Refusals(self) as check:
            if not isinstance(self.op, str) or self.op not in COMPARE_OP_TO_FUNC:
                check.refuse(
                    "op",
                    says(
                        "{op} is not allowed",
                        "it is one of {ops}",
                        op=operand(self.op),
                        ops=", ".join(COMPARE_OP_TO_FUNC),
                    ),  # fmt: skip
                    Reason.CHOICE,
                    code=Code.INVALID_CHOICE,
                )
            # normalize_address returns a constant as it was written, so an operand that is a
            # constant is safe to normalize.
            check.normalize("left", "right", values=("left", "right"))
            left = check("left", _operand_group, _DATA_A, (self.right, _DATA_B))
            right = check("right", _operand_group, _DATA_B, (self.left, _DATA_A))
            if left is not None and right is not None and left != right:
                check.refuse(
                    ("left", "right"),
                    says(
                        "{left} ({left_group}) and {right} ({right_group}) "
                        "are not in one compare group",
                        "hex, numeric and text operands do not mix",
                        left=Op(self.left),
                        left_group=left,
                        right=Op(self.right),
                        right_group=right,
                    ),  # fmt: skip
                    Reason.CONFLICT,
                    "OBJ-007",
                    code=Code.COMPARE_MIXED_TYPES,
                )
            elif right == "hex" and self.right.upper() in ADDRESS_BANKS:
                # CLICK saves Data B empty for a hex constant that spells a bank name (DH).
                check.refuse(
                    "right",
                    says(
                        "{right} is the bank name {bank}, not a hex constant",
                        right=Op(self.right),
                        bank=self.right.upper(),
                    ),  # fmt: skip
                    Reason.FORM,
                    code=Code.INVALID_CONSTANT,
                    then=f"Write the hex constant with a leading 0, such as 0{self.right.upper()}.",
                )
            if left == "text" and self.op not in _TEXT_OPS:
                check.refuse(
                    ("op", "left"),
                    says(
                        "{op} is not offered when Data A is text ({left})",
                        "a text compare takes == or !=",
                        op=operand(self.op),
                        left=Op(self.left),
                    ),  # fmt: skip
                    Reason.CONFLICT,
                    code=Code.TEXT_ORDER_COMPARE,
                )

    @classmethod
    def from_csv_token(cls, token: str) -> CompareContact:
        """Parse the CSV token of a compare contact, such as ``DS1==1`` or ``DS2>=DS3``.

        A token with the wire-down prefix ``T:`` or ``|:``, such as ``T:DS1==1``, raises
        :class:`~laddercodec.CsvReadError`. A contact holds no wire. Wrap the contact in a
        :class:`~laddercodec.Tee` instead. Otherwise the method reads the token as
        ``read_csv`` reads a condition cell, and raises the error that ``read_csv`` raises
        for it. A token that ``read_csv`` reads as something other than a compare contact,
        such as a contact or a wire, raises :class:`~laddercodec.CsvReadError`.
        """
        from ..csv.converter import read_condition_token  # the csv package imports this module

        refuse_down_prefix(token.strip(), cls.__name__)
        return read_condition_token(token, cls, _COMPARE_FORM.format)

    @property
    def func_code(self) -> str:
        return COMPARE_OP_TO_FUNC[self.op]

    @property
    def compare_type_idx(self) -> str:
        return COMPARE_OP_TO_TYPE_IDX[self.op]

    def to_csv(self) -> str:
        return f"{self.left}{self.op}{self.right}"

    def cell_params(self) -> dict:
        """Return the ``ClickCell`` keyword arguments that depend on this instruction alone."""
        return {"is_contact": True}

    def build_blob(self) -> bytes:
        """Build the instruction data blob for this compare contact cell."""
        from ..binary_helpers import _build_blob

        return _build_blob(
            "Compare",
            0x2700 | InstructionType.COMPARE,
            _COMPARE_TAGS,
            [self.func_code, self.left, self.right, self.compare_type_idx, ""],
        )


# ---------------------------------------------------------------------------
# Shared from_tags factory
# ---------------------------------------------------------------------------

_COMPARE_TYPE_CODE = 0x2714


def from_tags(
    class_name: str,
    type_code: int,
    tags: dict[int, str],
    variant_u16_tags: dict[int, dict[int, int]] | None = None,
    variant_string_tags: dict[int, dict[int, str]] | None = None,
) -> CompareContact | None:
    """Build a ``CompareContact`` from the tags of an instruction blob, or return None.

    Return None if the blob is not a compare contact, or if it lacks an operand or a known
    operator. The clipboard decoder and the program-file decoder both call this.
    """
    if class_name != "Compare" or type_code != _COMPARE_TYPE_CODE:
        return None
    left = tag_value(tags, 0x6066)
    stored_right = tag_value(tags, 0x6067)
    # CLICK saves an address in Data B as typed, with any space at its ends (" DS1",
    # "ds1", "DS001", "XD0U"). It saves Data A in display form.
    right = read_typed_address(stored_right, trim=True)
    type_idx = str(tag_int(tags, 0x21F7))
    op = _TYPE_IDX_TO_OP.get(type_idx)
    if not left or not right or op is None:
        return None
    built = CompareContact(op=op, left=left, right=right)
    if right != stored_right:
        # While the contact is unchanged, it encodes as the bytes CLICK stored.
        read_in_another_form(built)
    return built


SPEC = ConditionInstructionFamilySpec(
    family_name="comparison",
    instruction_types=(CompareContact,),
    binary_class_names=("Compare",),
    from_tags=from_tags,
)
