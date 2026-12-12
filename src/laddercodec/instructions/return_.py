"""Return — the Return instruction (type marker 0x2724).

In the binary, the class name is ``"Return"``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from ..codes import Code
from ..errors import CsvReadError
from ..model import Instruction
from ..operands.unchecked import AllowsRefusals
from .family import AfInstructionFamilySpec

if TYPE_CHECKING:
    from ..csv.ast import AfCall

RETURN_TYPE_MARKER = 0x2724
RETURN_FUNC_CODE = "9223"
_RETURN_TAGS = (0x3218, 0x0000)

_RETURN_FORM = "Could not read {!r} as a Return instruction. Write it as return()."


@dataclass(frozen=True)
class Return(Instruction, AllowsRefusals):
    """Return instruction."""

    @classmethod
    def from_csv_token(cls, token: str) -> Return:
        """Parse the CSV token ``return()``.

        The method reads the token as ``read_csv`` reads an AF cell. If ``read_csv`` refuses
        a call of an instruction, the method raises the same error. Any other token that is
        not this class's call raises ``CsvReadError`` with the form that this class reads.
        """
        from ..csv.converter import read_af_token  # the csv package imports this module

        return cast(Return, read_af_token(token, SPEC.csv_names, _RETURN_FORM.format))

    def to_csv(self) -> str:
        return "return()"

    def cell_params(self) -> dict:
        return {}

    def build_blob(self) -> bytes:
        from ..binary_helpers import _build_blob

        return _build_blob(
            "Return",
            RETURN_TYPE_MARKER,
            _RETURN_TAGS,
            [RETURN_FUNC_CODE, ""],
        )


def from_tags(
    class_name: str,
    type_code: int,
    tags: dict[int, str],
    variant_u16_tags: dict[int, dict[int, int]] | None = None,
    variant_string_tags: dict[int, dict[int, str]] | None = None,
) -> Return | None:
    """Build a Return from tag data, or return None when the class name or type code differ.

    The clipboard decoder and the program-file decoder both call it.
    """
    if class_name != "Return" or type_code != RETURN_TYPE_MARKER:
        return None
    return Return()


def parse_af_call(call: AfCall) -> Return:
    """Parse an AF AST call into a Return."""
    if call.args or call.kwargs:
        raise CsvReadError("return expects no arguments", code=Code.INVALID_TOKEN)
    return Return()


SPEC = AfInstructionFamilySpec(
    family_name="return",
    instruction_types=(Return,),
    binary_class_names=("Return",),
    from_tags=from_tags,
    csv_names=("return",),
    parse_csv_call=parse_af_call,
)
