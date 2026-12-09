"""Find the instructions that need CLICK v4.

An older CLICK accepts most of these on paste with no warning, and changes them.  Break
and Continue, which CLICK stores in its ``Next`` class, copy back as a plain Next.  The
loop then closes at the first of them.  Check the rungs before you paste them into a
CLICK older than v4.

A Fill of a hex digit into TXT (``Fh``) is different.  CLICK 4.00's dialog accepts it, and
CLICK 3.92's dialog refuses it with OBJ-024.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterable
from typing import TYPE_CHECKING

from .instructions.copy import Fill
from .instructions.drum import Drum
from .instructions.forloop import Break, Continue
from .instructions.math import (
    RESERVED_SLOTS,
    Math,
    range_interiors,
    raw_formula_fields,
)
from .instructions.out_variant import OutVariant
from .instructions.raw import RawInstruction, _decompose_blob
from .operands.address import bank_prefix

if TYPE_CHECKING:
    from .decode import Rung

#: Math functions added in CLICK v4.  SUM is older, but SUM over a range of bits needs v4.
#: The bit banks are those that a decimal SUM accepts.  It refuses a CT range.
_V4_MATH_RE = re.compile(r"\b(?:MAX|MIN|MDN|AVG|ABS|RAND)\s*\(")
_V4_BIT_SUM_RE = re.compile(r"\bSUM\s*\(\s*(?:X|Y|C|T|SC)[0-9]+\s*:")

#: A hex constant of one digit that a Fill into TXT accepts.  It refuses Eh.
_HEX_DIGIT_RE = re.compile(r"[0-9A-DFa-df][Hh]")


def is_v4_only(instruction: object) -> bool:
    """Return True if *instruction* needs CLICK v4.

    An older CLICK changes such an instruction when you paste it.  A Fill of a hex digit
    into TXT is the exception: the function returns True for it because an older CLICK's
    Fill dialog refuses it.
    """
    if isinstance(instruction, (Break, Continue, OutVariant)):
        return True
    if isinstance(instruction, Drum):
        # Time & Event drums are v4, and so are time drum durations read from a register.
        return instruction.v4_blob
    if isinstance(instruction, Fill):
        # A Fill whose range is refused counts too.  Its value is the same.
        return _fills_txt_with_a_hex_digit(instruction.value, instruction.dest_start)
    if isinstance(instruction, Math):
        expression = instruction.expression
        # A v3 blob has room for 500 addresses listed from ranges.  More than that needs v4.
        return bool(_v4_formula(expression) or len(range_interiors(expression)) > RESERVED_SLOTS)
    if isinstance(instruction, RawInstruction) and instruction.class_name == "Math":
        return _raw_math_is_v4_only(instruction.blob)
    if isinstance(instruction, RawInstruction) and instruction.class_name == "Copy":
        return _raw_copy_is_v4_only(instruction.blob)
    return False


def _fills_txt_with_a_hex_digit(value: object, dest_start: object) -> bool:
    return (
        isinstance(value, str)
        and isinstance(dest_start, str)
        and _HEX_DIGIT_RE.fullmatch(value) is not None
        and bank_prefix(dest_start) == "TXT"
    )


def _raw_copy_is_v4_only(blob: bytes) -> bool:
    """Return True if a Copy blob that laddercodec decodes as raw is a Fill of one hex digit
    into TXT, such as a Fill with a termination code.

    If the fields of the blob do not parse, the function returns False.
    """
    try:
        class_name, _type_code, _part_count, _extra, fields = _decompose_blob(blob)
    except (ValueError, struct.error):
        return False
    tags = {tag: value for tag, _sentinel, value in fields}
    return (
        class_name == "Copy"
        and tags.get(0x2223) == "2"
        and _fills_txt_with_a_hex_digit(tags.get(0x6074), tags.get(0x6076))
    )


def _v4_formula(text: str) -> bool:
    return bool(_V4_MATH_RE.search(text) or _V4_BIT_SUM_RE.search(text))


def _raw_math_is_v4_only(blob: bytes) -> bool:
    """Return True if a Math blob that laddercodec decodes as raw needs CLICK v4.

    The function reads the formulas stored in the blob.  It reads the internal formula
    (``0x61FD``) with each ``#`` replaced by a space.  It reads the display formula
    (``0x6228``) too, because the internal formula writes ``RAND`` between its operands.
    More than 500 filled reserved slots also need v4.  If the fields of the blob do not
    parse, as for ``raw(Math,00)`` from a CSV, the function returns False.
    """
    stored = raw_formula_fields(blob)
    if stored is None:
        return False
    internal, display, listed = stored
    return (
        _v4_formula(internal.replace("#", " ")) or _v4_formula(display) or listed > RESERVED_SLOTS
    )


def find_v4_only(rungs: Rung | Iterable[Rung]) -> list[tuple[int, object]]:
    """Return every v4-only instruction in *rungs* as ``(rung index, instruction)`` pairs.

    An empty list means that laddercodec knows of nothing in the rungs that needs CLICK v4.
    """
    from .decode import Rung  # decode imports csv, which imports decode

    if isinstance(rungs, Rung):
        rungs = [rungs]
    return [
        (index, instruction)
        for index, rung in enumerate(rungs)
        for instruction in rung.instructions
        if is_v4_only(instruction)
    ]
