"""Count the program steps of a project as CLICK's Program Size shows them.

CLICK holds at most 8,000 steps in a project.  Local Program Information and Syntax Check
show the box GUI-039 for a project with more.  This module counts the steps from the rungs as
CLICK's syntax check lays them out (``_layout.as_checked``).  A rung of one row lays out as
itself, so it is counted as it is written.

What each part of a program costs, by the rule:

- The main program costs 3 for the End that closes it.  A subroutine costs 4 for the Return
  that closes it.
- CLICK stops counting a program at its first End (in main) or Return (in a subroutine) that
  always runs.  An End or Return always runs when every condition cell of its row is a ``-`` or
  ``T`` wire.  The rungs after it cost nothing.  When that End or Return is alone on its rung,
  the rung costs nothing either.  A program with no such End or Return is counted as if one
  followed its last rung.  CLICK shows 0 steps for a project with such a program.
- A contact (NO, NC, edge, immediate) costs 1, and a compare contact costs 3.  The contacts
  of a pin row, such as a ``.reset()`` row, cost the same.
- A rung with no contact on its first row costs 1 more, for the rail.  A comment costs
  nothing.  A rung with no contact and no output, or only a NOP, costs nothing.
- A rung with two or more outputs costs 1 more, and 1 more for each output with no contact on
  its own row.  The output on the first row counts as one without a contact.
- An OR block costs 1 more for each of its branches after the first that holds two or more
  elements in series.  A block that follows an element in series costs 1 more
  (:func:`_block_steps`).
- Each instruction costs what :data:`INSTRUCTION_COSTS` lists for it.  An Out, a Set or a
  Reset of a range costs 2.  A text constant of L characters in a Copy, a Fill, a compare
  contact or a Search costs ``ceil((L - 1) / 2)`` more.  A Math costs what :func:`math_steps`
  returns, and a drum what :func:`_drum_steps` returns.

A count is exact only for a form that CLICK measured:

- a contact or an instruction whose form (:func:`_form`) is in :data:`MEASURED_FORMS`.  The
  form is the instruction's CSV text with each address, constant and text replaced by its
  shape;
- a Math whose result is in :data:`MEASURED_MATH_RESULTS` and whose every token is in
  :data:`MEASURED_MATH_TOKENS`;
- a rung whose OR blocks have a shape in :data:`MEASURED_OR_SHAPES`, and whose outputs have a
  shape in :data:`MEASURED_OUTPUT_SHAPES`.

Every other form counts high, and :attr:`StepCount.unmeasured` names it.  Each such item adds
its own :data:`SLACK`:

- a contact or an instruction counts the larger of the rule and :data:`LARGEST_COSTS`, and 1
  more.  A drum counts the rule with each address taken as long, 1 for each register preset,
  and 1 more;
- a Math counts 1 more for each token and for a result that were not measured;
- each OR block of a shape that was not measured counts 1 more.  Each output of a rung whose
  outputs have a shape that was not measured counts 1 more;
- an instruction with no measured form at all, such as Email, counts :data:`UNMEASURED_COST`
  and 1 for every 2 characters of each of its fields.  So does a NOP on a rung with a
  contact or another output, a condition that did not decode, and an undecoded marker.  An
  undecoded marker may stand for more steps than it costs here.
"""

from __future__ import annotations

import dataclasses
import re
import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from math import ceil
from typing import TYPE_CHECKING

from ._layout import as_checked, network_of_rung
from ._layout.tree import BoxItem, OutputBranch, ParallelNode, RungTree, SeriesNode, trees
from .errors import LaddercodecError
from .instructions import Tee, UnknownCondition
from .instructions.call import Call
from .instructions.coil import Coil
from .instructions.comparison import CompareContact
from .instructions.copy import BlockCopy, Copy, Fill, Pack, Unpack
from .instructions.counter import Counter
from .instructions.drum import Drum
from .instructions.email import Email
from .instructions.end import End
from .instructions.forloop import Break, Continue, ForLoop, Next
from .instructions.home import Home
from .instructions.math import Math, _reconstruct_expression
from .instructions.math_formula import Formula, Token, address_parts, parse
from .instructions.out_variant import OutVariant
from .instructions.position import PositionMove
from .instructions.raw import _decompose_blob, _fields_to_tag_dicts
from .instructions.return_ import Return
from .instructions.search import Search
from .instructions.shift import Shift
from .instructions.timer import Timer
from .instructions.velocity import VelocityMove
from .model import Condition, PinnedInstruction, Program, Project
from .operands.unchecked import stored_blob

if TYPE_CHECKING:
    from ._layout.tree import Node
    from .decode import Rung

__all__ = ["STEP_LIMIT", "StepCount", "steps"]

#: The most program steps that CLICK holds in a project.
STEP_LIMIT = 8000

#: The steps of the End that closes the main program.
MAIN_BASE = 3
#: The steps of the Return that closes a subroutine.
SUBROUTINE_BASE = 4
RAIL = 1
CONTACT = 1
COMPARE_CONTACT = 3
#: The steps that each item with no measured cost adds to its count, so that the count is
#: high.
SLACK = 1
#: The steps of an instruction with no measured form at all, before its fields.  It is a
#: guess, above the largest cost in :data:`LARGEST_COSTS`.
UNMEASURED_COST = 8

#: The steps of each instruction by the rule, by its CSV name, without its contacts.
INSTRUCTION_COSTS: dict[str, int] = {
    "out": 1,
    "latch": 1,
    "reset": 1,
    "toggle": 1,
    "flasher": 4,
    "on_delay": 2,
    "off_delay": 2,
    "count_up": 2,
    "count_down": 2,
    "copy": 4,
    "blockcopy": 5,
    "fill": 4,
    "pack_bits": 5,
    "unpack_to_bits": 4,
    "pack_words": 5,
    "unpack_to_words": 4,
    "search": 6,
    "shift": 2,
    "call": 1,
    "return": 1,
    "end": 1,
    "for": 2,
    "next": 1,
    "break": 1,
    "continue": 1,
    "send": 7,
    "receive": 7,
}
#: The largest cost that CLICK measured for each instruction or its family, by CSV name.  A
#: form that was not measured counts at least this, and :data:`SLACK` more.  An Out, a Set
#: or a Reset of a range costs 2.  A Copy of a text of 3 characters costs 5.  For, Next,
#: Break and Continue share For's 2.
LARGEST_COSTS: dict[str, int] = {
    **INSTRUCTION_COSTS,
    "contact": CONTACT,
    "compare": COMPARE_CONTACT,
    **dict.fromkeys(("out", "latch", "reset", "toggle"), 2),
    "copy": 5,
    **dict.fromkeys(("for", "next", "break", "continue"), 2),
}
#: The steps of a drum, without its contacts, by its kind: a base, and the steps for each
#: step of its pattern.  A drum with a long address costs 1 more (:func:`_drum_steps`).
DRUM_COSTS: dict[str, tuple[int, int]] = {
    "event_drum": (11, 1),
    "time_drum": (11, 1),
    "time_event_drum": (11, 2),
}

#: The form (:func:`_form`) of each contact and instruction whose cost CLICK measured.  A
#: Break or a Continue in a For/Next loop has the form of its CSV text and `` in a loop``.
#: CLICK measured a Break and a Continue only outside a loop.
MEASURED_FORMS: frozenset[str] = frozenset(
    {
        # Contacts.
        "C####",
        "C###",
        "C##",
        "C#",
        "X###",
        "X###.immediate",
        "fall(X###)",
        "rise(X###)",
        "~C##",
        "~X###",
        "DD#>######",
        "DF#>#.#",
        "DS##==DS###",
        "DS#==#",
        "DS#==DS#",
        "DS#>#",
        # Instructions.
        "blockcopy(DS###..DS###,DS###..DS###)",
        "blockcopy(TXT###..TXT###,DS###..DS###,convert=to_ascii)",
        "blockcopy(TXT###..TXT###,DS###..DS###,convert=to_value)",
        "break()",
        "call(<text 4>)",
        "call(<text 7>)",
        "call(<text 9>)",
        "continue()",
        "copy(#,DS##)",
        "copy(#,DS##,oneshot=#)",
        "copy(#,DS#)",
        "copy(#.#,DF##)",
        "copy(<text 1>,TXT###)",
        "copy(<text 3>,TXT###)",
        "copy(DF###,DD###)",
        "copy(DF###,DD###,convert=to_binary)",
        "copy(DS###,DS###)",
        "copy(DS###,DS##)",
        "copy(DS###,DS[DS###])",
        "copy(DS###,TXT###,convert=to_binary)",
        "copy(DS###,TXT###,convert=to_text(suppress_zero=#,termination_code=none))",
        "copy(DS##,DS##)",
        "copy(DS[DS###],DS###)",
        "copy(TXT###,DS###,convert=to_ascii)",
        "copy(TXT###,DS###,convert=to_value)",
        "count_down(CT#,CTD#,preset=##)",
        "count_up(CT#,CTD#,preset=##)",
        "end()",
        "event_drum(outputs=[C###*2],events=[C###*16],pattern=[[#*2]*16],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###*2],pattern=[[#*2]*2],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###*3],pattern=[[#*2]*3],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###*3],pattern=[[#*2]*3],current_step=DS##,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###*4],pattern=[[#*2]*4],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###*8],pattern=[[#*2]*8],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*2],events=[C###],pattern=[[#*2]],current_step=DS###,completion_flag=C###)",
        "event_drum(outputs=[C###*3],events=[C###*3],pattern=[[#*3]*3],current_step=DS###,completion_flag=C###)",
        "fill(#,DS###..DS###)",
        "flasher(C##,on_acc=TD##,on_preset=###,off_acc=TD##,off_preset=###,unit=Tms)",
        "for(#)",
        "for(#,oneshot=#)",
        "latch(C##)",
        "latch(C#..C#)",
        "next()",
        "off_delay(T#,TD#,preset=####,unit=Tms)",
        "on_delay(T#,TD#,preset=####,unit=Tms)",
        "on_delay(T#,TD#,preset=DS#,unit=Tms)",
        "out(C###)",
        "out(C##)",
        "out(C#)",
        "out(C#,oneshot=#)",
        "out(C#..C#)",
        "out(Y###)",
        "out(immediate(Y###))",
        "pack_bits(C###..C###,DS##)",
        "pack_words(DH#..DH#,DD##)",
        "receive(target=ModbusRtuTarget(name=<text 3>,com_port=<text 4>,device_id=#),remote_start=<text 3>,dest=DS#,receiving=C#,success=C#,error=C#,exception_response=DS###)",
        "receive(target=ModbusRtuTarget(name=<text 3>,com_port=<text 4>,device_id=#),remote_start=<text 3>,dest=DS#..DS#,receiving=C#,success=C#,error=C#,exception_response=DS###)",
        "reset(C####..C####)",
        "reset(C##)",
        "reset(C##..C##)",
        "reset(C#..C#)",
        "return()",
        "search(DS###..DS### == #,result=DS##,found=C##)",
        "search(DS###..DS### == DS###,result=DS###,found=C#)",
        "search(DS###..DS### == DS###,result=DS###,found=C#,continuous=#)",
        "search(TXT###..TXT### == <text 1>,result=DS###,found=C#)",
        "search(TXT###..TXT### == TXT###,result=DS###,found=C#)",
        "send(target=ModbusRtuTarget(name=<text 3>,com_port=<text 4>,device_id=#),remote_start=<text 3>,source=DS#,sending=C#,success=C#,error=C#,exception_response=DS###)",
        "send(target=ModbusRtuTarget(name=<text 3>,com_port=<text 4>,device_id=#),remote_start=<text 3>,source=DS#..DS#,sending=C#,success=C#,error=C#,exception_response=DS###)",
        "send(target=ModbusTcpTarget(name=<text 3>,ip=<text 12>,port=###,device_id=#),remote_start=<text 2>,source=C##,sending=C#,error=C#,exception_response=DS###)",
        "send(target=ModbusTcpTarget(name=<text 3>,ip=<text 12>,port=###,device_id=#),remote_start=<text 2>,source=C##,sending=C#,success=C#,error=C#)",
        "send(target=ModbusTcpTarget(name=<text 3>,ip=<text 12>,port=###,device_id=#),remote_start=<text 2>,source=C##,sending=C#,success=C#,error=C#,exception_response=DS###)",
        "send(target=ModbusTcpTarget(name=<text 3>,ip=<text 12>,port=###,device_id=#),remote_start=<text 2>,source=C##,sending=C#,success=C#,exception_response=DS###)",
        "send(target=ModbusTcpTarget(name=<text 3>,ip=<text 12>,port=###,device_id=#),remote_start=<text 2>,source=C##,success=C#,error=C#,exception_response=DS###)",
        "shift(C###..C###)",
        "time_drum(outputs=[C####*2],presets=[DS####*2],unit=Tms,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_drum(outputs=[C####*2],presets=[DS####,###],unit=Ts,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_drum(outputs=[C###*2],presets=[####*16],unit=Tms,pattern=[[#*2]*16],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[####*2],unit=Tms,pattern=[[#*2]*2],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[####*3],unit=Tms,pattern=[[#*2]*3],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[####*4],unit=Tms,pattern=[[#*2]*4],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[####*8],unit=Tms,pattern=[[#*2]*8],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[####],unit=Tms,pattern=[[#*2]],current_step=DS###,accumulator=TD#,completion_flag=C###)",
        "time_drum(outputs=[C###*2],presets=[###*3],unit=Tms,pattern=[[#*2]*3],current_step=DS##,accumulator=TD##,completion_flag=C###)",
        "time_event_drum(outputs=[C####*2],presets=[####*16],events=[C####*16],unit=Tms,pattern=[[#*2]*16],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[####*2],events=[C####*2],unit=Tms,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[####*3],events=[C####*3],unit=Tms,pattern=[[#*2]*3],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[####*4],events=[C####*4],unit=Tms,pattern=[[#*2]*4],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[####*8],events=[C####*8],unit=Tms,pattern=[[#*2]*8],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[####],events=[C####],unit=Tms,pattern=[[#*2]],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[#*2],events=[C####*2],unit=Td,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[#,None],events=[None,C####],unit=Th,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*2],presets=[DS####,None],events=[C####*2],unit=Ts,pattern=[[#*2]*2],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*3],presets=[####,None,###],events=[None,C####*2],unit=Tms,pattern=[[#*3]*3],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "time_event_drum(outputs=[C####*3],presets=[#*2,None],events=[None,C####*2],unit=Tm,pattern=[[#*3]*3],current_step=DS####,accumulator=TD###,completion_flag=C####)",
        "toggle(C##)",
        "unpack_to_bits(DS##,C###..C###)",
        "unpack_to_words(DD##,DH#..DH#)",
    }
)

#: The mode, One Shot, bank and number of digits of each Math result that CLICK measured.
MEASURED_MATH_RESULTS: frozenset[tuple[str, bool, str, int]] = frozenset(
    {
        ("decimal", False, "DD", 3),
        ("decimal", False, "DF", 1),
        ("decimal", False, "DF", 3),
        ("decimal", False, "DS", 1),
        ("decimal", False, "DS", 2),
        ("decimal", False, "DS", 3),
        ("decimal", True, "DF", 1),
        ("hex", False, "DH", 1),
        ("hex", False, "DH", 3),
    }
)

#: The key (:func:`_token_key`) of each Math token that CLICK measured, after the mode.
MEASURED_MATH_TOKENS: frozenset[tuple[object, ...]] = frozenset(
    {
        *(
            ("decimal", "addr", bank, digits, False)
            for bank, digits in (
                ("CTD", 1),
                ("CTD", 3),
                ("DD", 3),
                ("DF", 1),
                ("DF", 3),
                ("DS", 1),
                ("DS", 2),
                ("DS", 3),
                ("DS", 4),
                ("SD", 1),
                ("SD", 2),
                ("TD", 1),
                ("TD", 3),
                ("X", 3),
                ("Y", 3),
            )
        ),
        *(("decimal", "const", "F", "real", False, length) for length in (3, 4, 5, 8, 9)),
        *(("decimal", "const", "H", "int", False, length) for length in (1, 2, 3, 4, 5)),
        ("decimal", "const", "H", "int", True, 1),
        *(("decimal", "const", "W", "int", False, length) for length in (5, 6, 9)),
        *(
            ("decimal", "func", name)
            for name in (
                "ABS",
                "ACOS",
                "ASIN",
                "ATAN",
                "AVG",
                "COS",
                "DEG",
                "LN",
                "LOG",
                "MAX",
                "MDN",
                "MIN",
                "RAD",
                "RAND",
                "SIN",
                "SQRT",
                "SUM",
                "TAN",
            )
        ),
        *(("decimal", "op", "*", "mid", after) for after in ("(", "addr", "const", "func", "pi")),
        *(("decimal", "op", "+", "mid", after) for after in ("(", "addr", "const", "func")),
        ("decimal", "op", "-", "mid", "addr"),
        ("decimal", "op", "-", "start", "addr"),
        ("decimal", "op", "/", "mid", "addr"),
        ("decimal", "op", "MOD", "mid", "addr"),
        ("decimal", "op", "^", "mid", "addr"),
        *(("decimal", kind) for kind in ("(", ")", ",", ":", "pi")),
        *(("hex", kind) for kind in ("(", ")", ",")),
        ("hex", "addr", "DH", 1, False),
        ("hex", "addr", "DH", 3, False),
        ("hex", "addr", "XD", 1, False),
        ("hex", "addr", "YD", 1, False),
        ("hex", "const", "UH", "int", False, 1),
        ("hex", "const", "UH", "int", False, 5),
        *(("hex", "func", name) for name in ("LRO", "LSH", "RRO", "RSH")),
        ("hex", "op", "+", "mid", "addr"),
        ("hex", "op", "+", "mid", "const"),
        ("hex", "op", "AND", "mid", "addr"),
        ("hex", "op", "OR", "mid", "addr"),
        ("hex", "op", "XOR", "mid", "addr"),
    }
)

#: The shape (:func:`_signature`) of each series from the rail that holds an OR block, and
#: that CLICK measured in a rung of one output.  A run of contacts in series is one ``"c"``
#: whatever its length.  An OR block is ``"or"`` and its branches in order.  A branch of one
#: contact is ``"1"``.
MEASURED_OR_SHAPES: frozenset[tuple[object, ...]] = frozenset(
    {
        # X001 OR X002, and three such legs.
        (("or", "1", "1"),),
        (("or", "1", "1", "1"),),
        # Contacts in series OR contacts in series.
        (("or", ("c",), ("c",)),),
        # A contact, then X001 OR X002.
        ("c", ("or", "1", "1")),
    }
)

#: The shape of the outputs (:func:`_output_shape`) of each rung that CLICK measured, after
#: whether the rung has contacts before its outputs.
MEASURED_OUTPUT_SHAPES: frozenset[tuple[object, ...]] = frozenset(
    {
        (False, ("box",)),
        (True, ("box",)),
        (True, ("box", "box")),
        (True, ("box", "box", "box")),
        (True, ("box", "box", "box", "box")),
        (True, ("box", ("branch", ("c",), ("box",)))),
        (True, (("branch", ("c",), ("box",)),) * 2),
        (True, (("branch", ("c",), ("box",)),) * 3),
    }
)

#: The CSV name of each instruction class that has one name.
_NAMES: dict[type, str] = {
    Copy: "copy",
    BlockCopy: "blockcopy",
    Fill: "fill",
    Search: "search",
    Shift: "shift",
    Call: "call",
    Return: "return",
    End: "end",
    ForLoop: "for",
    Next: "next",
    Break: "break",
    Continue: "continue",
    Math: "math",
}
#: The instruction classes whose ``kind`` is their CSV name.
_KINDS = (Coil, OutVariant, Timer, Counter, Pack, Unpack, Drum)
#: The instructions that CLICK never measured, whose fields count (:func:`_field_steps`).
_FIELD_COUNTED = (Email, Home, PositionMove, VelocityMove)
#: The instructions whose text constants cost steps (:func:`_text_steps`).
_WITH_TEXT = (Copy, Fill, CompareContact, Search)

#: The wire strings of a condition cell.
_WIRES = frozenset({"", "-", "|", "T"})
#: The wires that run right.  An End or a Return on a row of these always runs.
_RUNS_RIGHT = frozenset({"-", "T"})
#: The prefixes of a Math constant as the internal formula stores it.
_CONSTANT_PREFIXES = ("UH", "H", "W", "F")
#: The bit banks whose addresses in a Math cost :data:`BIT_ADDRESS` quarter steps each.
_BIT_BANKS = frozenset({"X", "Y"})
#: The quarter steps of an X or Y address in a Math, whatever its digits.  A weight of 1 or 2
#: gives each measured Math, and the rule takes the larger.
BIT_ADDRESS = 2
#: The tags of a Math blob that hold its formula: the display template with ``@`` for each
#: address, the internal formula, and the display formula.
_TEMPLATE_TAG = 0x61FF
_INTERNAL_TAG = 0x61FD
_DISPLAY_TAG = 0x6228
#: The Math operators, for a formula that does not parse.
_WORD_OPERATORS = frozenset({"+", "-", "*", "/", "^", "MOD", "AND", "OR", "XOR"})
#: A text constant, a hex constant or a digit in the CSV text of an instruction.
_SHAPE_RE = re.compile(r'"(?:[^"]|"")*"|\b[0-9A-F]+h\b|\d')
#: A text constant in the CSV text of an instruction.
_TEXT_RE = re.compile(r'"((?:[^"]|"")*)"')
#: A list in the CSV text of an instruction that holds no list.
_LIST_RE = re.compile(r"\[([^\[\]]*)\]")
#: A list that :func:`_runs` has set aside.
_HELD_RE = re.compile("\x00(\\d+)\x00")


@dataclass(frozen=True)
class StepCount:
    """The program steps of a project, or of one program, as CLICK's Program Size shows them.

    Attributes
    ----------
    total:
        The steps of every program together.  CLICK holds at most :data:`STEP_LIMIT`.
    programs:
        The steps of each program, by ``Program.name``: the main program first, then each
        subroutine in its order.
    unmeasured:
        What has no measured cost, sorted.  An instruction is named by its CSV name, such as
        ``"math"`` or ``"copy"``.  A contact is ``"contact"`` or ``"compare"``, a NOP is
        ``"NOP"``, and a condition that did not decode is ``"unknown condition"``.  A rung
        shape is ``"OR shapes"``, ``"output shapes"`` or ``"pin shapes"``.  When this is not
        empty, ``total`` is an estimate, above CLICK's count.
    """

    total: int
    programs: dict[str, int] = field(default_factory=dict)
    unmeasured: tuple[str, ...] = ()


def steps(project: Project | Program) -> StepCount:
    """Return the program steps of *project*, as CLICK's Program Size shows them.

    *project* can be a :class:`~laddercodec.Project` or one
    :class:`~laddercodec.Program`.  A ``Program`` with ``prog_idx`` 1 is counted as the main
    program, and any other as a subroutine.  Each rung is counted as CLICK's syntax check
    lays it out.  The decoding guide lists what each part of a program costs.
    """
    return _count(project, laid_out=True)


def at_most(project: Project) -> int:
    """Return a count that is never below ``steps(project).total``, without laying a rung out.

    A rung of more than one row is counted as it is written.  Its OR blocks, pins and outputs
    count 2 for each contact, 1 for each output and 2 for each row, and it counts 3 more for
    each output.  CLICK's layout keeps each contact and each output of the rung.  It can split
    the rung into one rung for each output at most.  Each of those rungs costs at most 1 for
    the rail, and at most 1 more than its outputs for two or more outputs.  An output shape
    that was not measured costs 1 for each output.  The OR blocks cost at most 1 less than
    the contacts, and an OR shape that was not measured costs 1 for each block.  A pin with
    no contact costs 2.
    """
    return _count(project, laid_out=False).total


class _Tally:
    """What a count has found so far: the names of unmeasured items, and the loop depth."""

    def __init__(self, *, laid_out: bool) -> None:
        self.unmeasured: set[str] = set()
        self.loops = 0
        self.laid_out = laid_out

    def flag(self, name: str) -> None:
        self.unmeasured.add(name)


def _count(project: Project | Program, *, laid_out: bool) -> StepCount:
    if isinstance(project, Project):
        programs = [(project.main, True), *((sub, False) for sub in project.subroutines)]
    else:
        programs = [(project, project.prog_idx == 1)]
    tally = _Tally(laid_out=laid_out)
    counts: dict[str, int] = {}
    total = 0
    for program, is_main in programs:
        tally.loops = 0
        count = _program_steps(program.rungs, is_main, tally)
        counts[program.name] = count
        total += count
    return StepCount(total, counts, tuple(sorted(tally.unmeasured)))


def math_steps(
    formula: Formula, source: str | None = None, mode: str = "decimal"
) -> tuple[int, bool]:
    """Return the steps of a Math with *formula* in *mode*, and whether that count is exact.

    The count is ``3 + ceil(Q / 4) + constants``.  Q adds up quarter steps:

    - each digit of a register address: 1.  ``DS1`` has 1, ``DS101`` 3 and ``DS1000`` 4.
      The bank letters cost nothing, and both ends of a range count;
    - an X or Y address: :data:`BIT_ADDRESS`, whatever its digits;
    - an operator (``+ - * / ^ MOD AND OR XOR``) before a constant or ``PI``: 2;
    - a sign at the start, before an address, such as the ``-`` of ``- DS101``: 0;
    - any other operator: 3;
    - an integer constant: D - 1.  D is the length of the constant as CLICK stores it,
      without its ``H``, ``W`` or ``UH`` prefix and its sign.  ``5`` and ``-2`` have 0,
      ``100`` has 2, ``10000`` has 4, and the hex ``FFFFh`` is stored as ``UH65535`` and
      has 4;
    - a real constant, one with ``.`` or ``E``: 2;
    - each parenthesis: 1;
    - a range colon: 4;
    - a function name or ``PI``: 2 for 2 or 3 letters, and 4 for 4 letters;
    - a comma: 0.

    constants adds ``ceil(D / 4) - 1`` for each real constant.  D is the length of the
    constant as CLICK stores it, without its ``F`` prefix.

    For a colon and an X or Y address, two weights fit every measured formula, and the
    rule takes the larger.

    The count is exact when the key of each token (:func:`_token_key`) is in
    :data:`MEASURED_MATH_TOKENS`.  Each other token adds :data:`SLACK`, so that the count is
    high.

    *source* is the text that *formula* was parsed from.  When it is given, the digits of
    each address are counted as *source* writes them, such as 3 for ``DS001``.
    """
    quarters = 0
    constants = 0
    slack = 0
    tokens = formula.tokens
    for at, token in enumerate(tokens):
        kind = token.kind
        before = tokens[at - 1].kind if at else None
        after = tokens[at + 1].kind if at + 1 < len(tokens) else None
        if (mode, *_token_key(tokens, at, source)) not in MEASURED_MATH_TOKENS:
            slack += SLACK
        if kind == "addr":
            parts = address_parts(token.text)
            if parts is not None and parts[0] in _BIT_BANKS:
                quarters += BIT_ADDRESS
                continue
            quarters += sum(1 for c in _written(token, source) if c.isdigit())
        elif kind == "const":
            stored = _stored_digits(token.internal or token.text)
            if token.real is None:
                # Each character after the first, without a sign.
                quarters += max(len(stored.lstrip("+-")) - 1, 0)
            else:
                quarters += 2
                constants += ceil(len(stored) / 4) - 1
        elif kind == "op":
            if before is None and after == "addr":
                # A sign at the start, before an address, costs nothing.
                continue
            quarters += 2 if after in ("const", "pi") else 3
        elif kind in ("(", ")"):
            quarters += 1
        elif kind == ":":
            quarters += 4
        elif kind == ",":
            continue
        elif kind in ("func", "pi"):
            quarters += 2 if len(token.text) <= 3 else 4
    count = 3 + ceil(quarters / 4) + constants + slack
    return count, slack == 0


def _token_key(tokens: Sequence[Token], at: int, source: str | None = None) -> tuple[object, ...]:
    """Return what the cost of the Math token at *at* in *tokens* may depend on.

    An address is its bank, its digits as *source* writes them, and whether it ends in
    ``u``.  A constant is its prefix as CLICK stores it, whether it is real, whether it has
    a sign, and its length without the prefix and the sign.  An operator is its text, where
    it stands (at the start, after ``(`` or ``,``, or elsewhere), and the kind of the token
    after it.  A function is its name.  Any other token is its kind.
    """
    token = tokens[at]
    kind = token.kind
    if kind == "addr":
        written = _written(token, source)
        parts = address_parts(token.text)
        bank = parts[0] if parts is not None else ""
        return (kind, bank, sum(c.isdigit() for c in written), written[-1:] in ("u", "U"))
    if kind == "const":
        internal = token.internal or token.text
        prefix = next((p for p in _CONSTANT_PREFIXES if internal.startswith(p)), "")
        stored = _stored_digits(internal)
        signed = stored[:1] in ("+", "-")
        real = "real" if token.real is not None else "int"
        return (kind, prefix, real, signed, len(stored.lstrip("+-")))
    if kind == "op":
        before = tokens[at - 1].kind if at else None
        after = tokens[at + 1].kind if at + 1 < len(tokens) else None
        where = "start" if before is None else ("open" if before in ("(", ",") else "mid")
        return (kind, token.text, where, after)
    if kind == "func":
        return (kind, token.text)
    return (kind,)


def _written(token: Token, source: str | None) -> str:
    """Return *token* as *source* writes it, or its text when *source* is not given."""
    if source is not None and token.span is not None:
        return source[token.span[0] : token.span[1]]
    return token.text


def _stored_digits(text: str) -> str:
    """Return a constant as the internal formula stores it, without its prefix."""
    for prefix in _CONSTANT_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text


def _program_steps(rungs: Iterable[Rung], is_main: bool, tally: _Tally) -> int:
    """Return the steps of a program of *rungs*, with the End or Return that closes it.

    When ``tally.laid_out`` is false, a rung of more than one row is counted as it is
    written, and 3 more for each output (:func:`at_most`).
    """
    closing = End if is_main else Return
    count = MAIN_BASE if is_main else SUBROUTINE_BASE
    for rung in rungs:
        tall = len(rung.instructions) > 1
        for part in _parts(rung) if tally.laid_out else [rung]:
            rows = _rows(part)
            stop = any(
                isinstance(token, closing) and _always_runs(cells) for _, token, cells in rows
            )
            if stop and len(rows) == 1:
                # The base already counts a closing End or Return that is alone on its rung.
                return count
            count += _part_steps(part, rows, tally)
            if tall and not tally.laid_out:
                count += 3 * sum(1 for _, token, _ in rows if token not in ("", None))
            if stop:
                return count
    return count


def _parts(rung: Rung) -> list[Rung]:
    """Return the rungs that CLICK's syntax check reads in place of *rung*.

    A rung of one row lays out as itself, the same contacts in series before one output.
    """
    if len(rung.instructions) == 1:
        return [rung]
    return [part for part, _ in as_checked(rung)]


def _always_runs(cells: Sequence[object]) -> bool:
    return all(isinstance(c, str) and c in _RUNS_RIGHT for c in cells)


#: A row as the count reads it: its contacts, its AF token and its condition cells.
_Row = tuple[list[object], object, Sequence[object]]


def _rows(part: Rung) -> list[_Row]:
    """Return the rows of *part* as the CSV writes them.

    A box with slots above its main input, such as a count_down, sits on the first of its
    slots, and its main input's row holds a NOP.  The CSV writes the box on its main input's
    row, without the rows of the unused slots above it.  This function does the same.
    """
    conditions = list(part.conditions)
    tokens = list(part.instructions)
    dropped: set[int] = set()
    for at, token in enumerate(tokens):
        if isinstance(token, PinnedInstruction) and token.lead_rows:
            main = at + token.pin_rows[token.lead_rows - 1]
            if main < len(tokens) and tokens[main] == "NOP":
                tokens[main] = token
                tokens[at] = ""
                dropped.update(r for r in range(at, main) if not _contacts(conditions[r]))
    return [
        (_contacts(conditions[r]), tokens[r], conditions[r])
        for r in range(len(tokens))
        if r not in dropped
    ]


def _contacts(cells: Sequence[object]) -> list[object]:
    found: list[object] = []
    for cell in cells:
        if isinstance(cell, str) and cell in _WIRES:
            continue
        found.append(cell.contact if isinstance(cell, Tee) else cell)
    return found


def _part_steps(part: Rung, rows: list[_Row], tally: _Tally) -> int:
    """Return the steps of one rung as CLICK's syntax check lays it out."""
    if all(not contacts and token in ("", None, "NOP") for contacts, token, _ in rows):
        # A rung with no contact and no output but a NOP costs nothing.
        return 0
    count = 0 if rows and rows[0][0] else RAIL
    outputs = 0
    bare = 0
    for index, (contacts, token, _) in enumerate(rows):
        count += sum(_contact_steps(c, tally) for c in contacts)
        if token == "" or token is None:
            continue
        count += _instruction_steps(token, tally)
        outputs += 1
        if index == 0 or not contacts:
            bare += 1
    if outputs >= 2:
        count += 1 + bare
    if len(part.instructions) > 1:
        count += _shape_steps(part, rows, outputs, tally)
    return count


def _shape_steps(part: Rung, rows: list[_Row], outputs: int, tally: _Tally) -> int:
    """Return the steps of the OR blocks, pins and output branches of *part*, a rung of two
    or more rows.

    When the rung is laid out, they are read from its series-parallel tree
    (:func:`_tree_steps`).  Otherwise, or when the rung has no such tree, they count 2 for
    each contact, 1 for each output and 2 for each row.  That is at or above the steps that
    :func:`_tree_steps` returns for any rung with as many contacts, outputs and rows.
    """
    if tally.laid_out:
        try:
            found = trees(network_of_rung(part))
        except LaddercodecError:
            found = []
        if len(found) == 1:
            return _tree_steps(found[0], tally)
        tally.flag("OR shapes")
    contacts = sum(len(c) for c, _, _ in rows)
    return 2 * contacts + outputs + 2 * len(rows)


def _tree_steps(tree: RungTree, tally: _Tally) -> int:
    """Return the steps of the OR blocks, pins and output branches of one laid-out rung.

    The blocks cost what :func:`_block_steps` gives.  A pin with no contact costs
    :data:`RAIL`.  Then each item whose shape was not measured adds :data:`SLACK`: each OR
    block outside :data:`MEASURED_OR_SHAPES`, each pin with no contact, and each output of a
    rung whose outputs are outside :data:`MEASURED_OUTPUT_SHAPES`.
    """
    branch = tree.branch
    outputs = _output_shape(branch)
    count = _block_steps(branch.series, preceded=False)
    blocks = _block_count(branch.series)
    if blocks and (outputs != ("box",) or _signature(branch.series) not in MEASURED_OR_SHAPES):
        tally.flag("OR shapes")
        count += SLACK * blocks
    for sub in _branches(branch):
        count += _block_steps(sub.series, preceded=True)
        blocks = _block_count(sub.series)
        if blocks:
            tally.flag("OR shapes")
            count += SLACK * blocks
    for pin in tree.pins.values():
        if not pin.series:
            tally.flag("pin shapes")
            count += RAIL + SLACK
            continue
        count += _block_steps(pin.series, preceded=False)
        blocks = _block_count(pin.series)
        if blocks:
            tally.flag("OR shapes")
            count += SLACK * blocks
    if (bool(branch.series), outputs) not in MEASURED_OUTPUT_SHAPES:
        tally.flag("output shapes")
        count += SLACK * _box_count(branch)
    return count


def _terms(node: Node) -> list[Node]:
    """Return the elements in series of *node*, a branch of an OR block."""
    return list(node.children) if isinstance(node, SeriesNode) else [node]


def _block_steps(terms: Sequence[Node], *, preceded: bool) -> int:
    """Return the steps of the OR blocks among *terms*, a series, besides their contacts.

    A branch of a block after its first costs 1 when it holds two or more elements in
    series.  A block costs 1 when an element comes before it in series.  Set *preceded*
    when contacts come before *terms*, as for the branch of an output.  The blocks inside a
    branch count the same way.
    """
    count = 0
    for at, term in enumerate(terms):
        if not isinstance(term, ParallelNode):
            continue
        if at or preceded:
            count += 1
        for index, child in enumerate(term.children):
            series = _terms(child)
            if index and len(series) >= 2:
                count += 1
            count += _block_steps(series, preceded=False)
    return count


def _block_count(terms: Sequence[Node]) -> int:
    """Return the number of OR blocks among *terms*, and inside their branches."""
    return sum(
        1 + sum(_block_count(_terms(child)) for child in term.children)
        for term in terms
        if isinstance(term, ParallelNode)
    )


def _signature(terms: Sequence[Node]) -> tuple[object, ...]:
    """Return the shape of *terms*, a series, for :data:`MEASURED_OR_SHAPES`."""
    shape: list[object] = []
    for term in terms:
        if isinstance(term, ParallelNode):
            branches = tuple(
                "1"
                if not isinstance(child, (SeriesNode, ParallelNode))
                else _signature(_terms(child))
                for child in term.children
            )
            shape.append(("or", *branches))
        elif not shape or shape[-1] != "c":
            shape.append("c")
    return tuple(shape)


def _output_shape(branch: OutputBranch) -> tuple[object, ...]:
    """Return the shape of the outputs of *branch*, for :data:`MEASURED_OUTPUT_SHAPES`.

    Each output is ``"box"``.  A branch of contacts before outputs is ``"branch"``, the shape
    of its contacts (:func:`_signature`) and the shape of its outputs.
    """
    return tuple(
        "box"
        if isinstance(item, BoxItem)
        else ("branch", _signature(item.series), _output_shape(item))
        for item in branch.items
    )


def _branches(branch: OutputBranch) -> list[OutputBranch]:
    """Return each branch of contacts inside *branch*, at any depth."""
    found: list[OutputBranch] = []
    for item in branch.items:
        if isinstance(item, OutputBranch):
            found += [item, *_branches(item)]
    return found


def _box_count(branch: OutputBranch) -> int:
    return sum(1 if isinstance(i, BoxItem) else _box_count(i) for i in branch.items)


def _contact_steps(contact: object, tally: _Tally) -> int:
    if isinstance(contact, CompareContact):
        name, rule = "compare", COMPARE_CONTACT + _text_steps(contact)
    elif isinstance(contact, Condition):
        name, rule = "contact", CONTACT
    else:
        tally.flag("unknown condition" if isinstance(contact, UnknownCondition) else "condition")
        return UNMEASURED_COST
    if _form(contact) in MEASURED_FORMS:
        return rule
    tally.flag(name)
    return max(rule, LARGEST_COSTS[name]) + SLACK


def _instruction_steps(token: object, tally: _Tally) -> int:
    name = _name(token)
    if isinstance(token, Math):
        return _math_steps(token, tally)
    in_loop = tally.loops > 0 and isinstance(token, (Break, Continue))
    if isinstance(token, ForLoop):
        tally.loops += 1
    elif isinstance(token, Next):
        tally.loops = max(tally.loops - 1, 0)
    measured = _form(token, in_loop=in_loop) in MEASURED_FORMS
    if isinstance(token, Drum):
        cost = _drum_steps(token, name, measured=measured)
    elif name in INSTRUCTION_COSTS:
        rule = _rule_steps(token, name)
        cost = rule if measured else max(rule, LARGEST_COSTS[name]) + SLACK
        if not measured and _is_code(token):
            # CLICK never measured a $hh code in any form.
            cost = max(cost, UNMEASURED_COST)
    else:
        cost = UNMEASURED_COST + _field_steps(token)
    if not measured:
        tally.flag(name)
    return cost


def _rule_steps(token: object, name: str) -> int:
    """Return the steps of *token*, an instruction other than a Math or a drum, by the rule."""
    if isinstance(token, Coil) and token.range_end is not None:
        return 2
    return INSTRUCTION_COSTS[name] + _text_steps(token)


def _text_steps(token: object) -> int:
    """Return the steps of the text constants of *token*, besides the instruction's own.

    A text of L characters in a Copy, a Fill, a compare contact or a Search costs
    ``ceil((L - 1) / 2)``.  A ``$hh`` code in a Copy or a Fill counts as a text of its
    characters, such as 3 for ``$0D``.
    """
    if not isinstance(token, _WITH_TEXT):
        return 0
    try:
        text = token.to_csv()
    except (LaddercodecError, NotImplementedError):
        text = ""
    lengths = [len(t.replace('""', '"')) for t in _TEXT_RE.findall(text)]
    if _is_code(token):
        lengths.append(len(_source(token).strip()))
    return sum(ceil((length - 1) / 2) for length in lengths if length)


def _source(token: object) -> str:
    """Return the source of *token*, a Copy or a Fill, or ``""`` for any other instruction.

    A source that is not text, such as one that a decoder kept with its refusal, is ``""``.
    """
    source = token.source if isinstance(token, Copy) else getattr(token, "value", "")
    if not isinstance(token, (Copy, Fill)) or not isinstance(source, str):
        return ""
    return source


def _is_code(token: object) -> bool:
    """Return whether *token* is a Copy or a Fill of a ``$hh`` code."""
    return _source(token).strip().startswith("$")


def _field_steps(token: object) -> int:
    """Return 1 step for every 2 characters of each field of *token* that holds a value.

    Only Email, Home, Position and Velocity count their fields.  CLICK never measured them.
    """
    if not isinstance(token, _FIELD_COUNTED) or not dataclasses.is_dataclass(token):
        return 0
    values = (getattr(token, f.name) for f in dataclasses.fields(token))
    return sum(ceil(len(v) / 2) for v in values if isinstance(v, str))


def _drum_steps(drum: Drum, name: str, *, measured: bool) -> int:
    """Return the steps of *drum*, without its contacts.

    A drum costs what :data:`DRUM_COSTS` gives for its kind and the steps of its pattern.
    Its outputs cost nothing.  It costs 1 more when its current step has 4 digits, its
    accumulator 3 or more, or its completion flag 4 or more.  In each drum that was
    measured, the three are long together or short together.

    A drum whose form was not measured costs 1 more for a long address whatever its
    addresses, 1 more for each preset that is a register, and :data:`SLACK` more.
    """
    costs = DRUM_COSTS.get(name)
    if costs is None or not drum.pattern:
        return DRUM_COSTS["time_event_drum"][0] + 1 + 2 * 16 + SLACK
    base, per_step = costs
    rule = base + per_step * len(drum.pattern)
    if not measured:
        registers = sum(1 for p in drum.presets if isinstance(p, str) and p[:1].isalpha())
        return rule + 1 + registers + SLACK
    long_address = (
        _digits(drum.current_step) >= 4
        or _digits(drum.accumulator or "") >= 3
        or _digits(drum.completion_flag) >= 4
    )
    return rule + long_address


def _digits(address: object) -> int:
    """Return the number of digits in *address*, or 0 for a value that is not text."""
    return sum(c.isdigit() for c in address) if isinstance(address, str) else 0


def _form(token: object, *, in_loop: bool = False) -> str | None:
    """Return the form of *token*, a contact or an instruction, for :data:`MEASURED_FORMS`.

    The form is the CSV text of *token* with each text constant replaced by ``<text L>``, each
    hex constant by ``<hex L>`` and each digit by ``#``.  A run of equal items in a list is
    written once, with ``*`` and its length.  So ``copy(1,DS101)`` has the form
    ``copy(#,DS###)``.  Return ``None`` for a decoded instruction that keeps the text CLICK
    saved in another form, and for one that has no CSV text.
    """
    if getattr(token, "_read_in_another_form", False):
        return None
    try:
        text = token.to_csv()  # ty: ignore[missing-attribute]
    except (LaddercodecError, NotImplementedError, AttributeError):
        return None
    if not isinstance(text, str):
        return None
    form = _shape_text(text)
    return f"{form} in a loop" if in_loop else form


@lru_cache(maxsize=4096)
def _shape_text(text: str) -> str:
    """Return *text*, the CSV text of an instruction, with each operand replaced by its shape."""

    def shape(match: re.Match[str]) -> str:
        found = match.group(0)
        if found.startswith('"'):
            return f"<text {len(found[1:-1].replace(chr(34) * 2, chr(34)))}>"
        if found.endswith("h"):
            return f"<hex {len(found) - 1}>"
        return "#"

    return _runs(_SHAPE_RE.sub(shape, text))


def _runs(text: str) -> str:
    """Return *text* with each run of equal items in a list written once, such as ``[#*3]``."""
    held: dict[str, int] = {}

    def hold(match: re.Match[str]) -> str:
        items: list[tuple[str, int]] = []
        for item in match.group(1).split(","):
            if items and items[-1][0] == item:
                items[-1] = (item, items[-1][1] + 1)
            else:
                items.append((item, 1))
        body = ",".join(i if n == 1 else f"{i}*{n}" for i, n in items)
        index = held.setdefault(f"[{body}]", len(held))
        return f"\x00{index}\x00"

    while True:
        text, found = _LIST_RE.subn(hold, text)
        if not found:
            break
    lists = list(held)
    while "\x00" in text:
        text = _HELD_RE.sub(lambda m: lists[int(m.group(1))], text)
    return text


def _math_steps(token: Math, tally: _Tally) -> int:
    """Return the steps of *token*, with :data:`SLACK` for a result that was not measured."""
    count, exact = _math(token)
    parts = address_parts(str(token.dest))
    if (
        parts is None
        or (
            str(token.mode),
            bool(token.oneshot),
            parts[0],
            len(parts[1]),
        )
        not in MEASURED_MATH_RESULTS
    ):
        count += SLACK
        exact = False
    if not exact:
        tally.flag("math")
    return count


def _math(token: Math) -> tuple[int, bool]:
    """Return the steps of the formula of *token* and whether the count is exact.

    A decoded Math that keeps the text CLICK saved, such as ``DS001`` for ``DS1``, counts the
    larger of the rule over that text and the rule over the text it holds, and 1 more.
    """
    count, exact = _formula_steps(str(token.expression), str(token.mode))
    if not getattr(token, "_read_in_another_form", False):
        return count, exact
    stored = _stored_expression(stored_blob(token))
    if stored is None:
        return count + 1, False
    other, _ = _formula_steps(stored, str(token.mode), source=True)
    return max(count, other) + 1, False


def _stored_expression(blob: bytes | None) -> str | None:
    """Return the formula of a Math blob as CLICK saved it, with each address as typed."""
    if blob is None:
        return None
    try:
        _, _, _, _, fields = _decompose_blob(blob)
    except (ValueError, struct.error):
        return None
    tags = _fields_to_tag_dicts(fields)[0]
    return _reconstruct_expression(
        tags.get(_TEMPLATE_TAG, ""), tags.get(_INTERNAL_TAG, "")
    ) or tags.get(_DISPLAY_TAG)


@lru_cache(maxsize=1024)
def _formula_steps(expression: str, mode: str, *, source: bool = False) -> tuple[int, bool]:
    """Return the steps of a Math with *expression* in *mode*, and whether the count is exact.

    Set *source* to count the digits of each address as *expression* writes them.  The parse
    takes most of the time of a count.  The results are cached, so a formula that a project
    repeats is parsed once.
    """
    try:
        formula = parse(expression, mode)
    except LaddercodecError:
        # A Math that keeps a refusal of its formula, such as one that a decoder built.
        words = expression.split()
        operands = [w for w in words if w not in ("(", ")", ",")]
        return max(_word_steps(words, mode), 2 + len(operands)) + 1, False
    return math_steps(formula, expression if source else None, mode)


def _word_steps(words: list[str], mode: str) -> int:
    """Return the rule of :func:`math_steps` over the words of a formula that does not parse.

    Each word is read as the token that it looks like.  A word that looks like no token
    counts as an integer constant.
    """
    quarters = 0
    constants = 0
    for at, word in enumerate(words):
        upper = word.upper()
        after = words[at + 1].upper() if at + 1 < len(words) else ""
        parts = address_parts(upper)
        if parts is not None:
            quarters += sum(1 for c in word if c.isdigit())
        elif upper in _WORD_OPERATORS:
            follows_constant = after == "PI" or (
                after[:1].isdigit() and address_parts(after) is None
            )
            quarters += 2 if follows_constant else 3
        elif word in ("(", ")", ","):
            quarters += 1
        elif word == ":":
            quarters += 4
        elif word.isalpha():
            quarters += 2 if len(word) <= 3 else 5
        else:
            real = mode == "decimal" and ("." in word or "E" in upper)
            digits = (word[:-1] if upper.endswith("H") else word).lstrip("+-")
            if real:
                quarters += 2
                constants += max(ceil(len(digits) / 4) - 1, 0)
            else:
                quarters += max(len(digits) - 1, 0)
    return 3 + ceil(quarters / 4) + constants


def _name(token: object) -> str:
    """Return the CSV name of *token*, such as ``"out"`` or ``"copy"``."""
    if isinstance(token, str):
        return token
    if isinstance(token, _KINDS) and isinstance(token.kind, str):
        return token.kind
    for cls, name in _NAMES.items():
        if isinstance(token, cls):
            return name
    try:
        text = token.to_csv()  # ty: ignore[missing-attribute]
    except (LaddercodecError, NotImplementedError, AttributeError):
        return type(token).__name__
    return text.split("(", 1)[0] if isinstance(text, str) else type(token).__name__
