"""Read the circuit of a rung back from its grid, as public ``Circuit`` objects.

This is the reverse of ``build.py``.  ``network()`` reads the grid, ``trees()`` reduces it
to one series-parallel tree for each CLICK rung, and :func:`circuits` turns each tree into
a ``Circuit``.  The rows and columns of the grid are dropped.  So are the rows of a pinned
box's pins, because ``lay_out()`` sets them.  A pin that tees off its box's main input
reads as a pin from the rail, with its own copy of the contacts before the tee.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import MISSING, fields
from typing import TYPE_CHECKING, Any, cast

from ..circuit import Box, Branch, Circuit, Parallel, Series, Term
from ..codes import Code
from ..csv.contract import CONDITION_COLUMNS
from ..errors import LayoutError
from ..instructions.comparison import CompareContact
from ..instructions.contact import Contact
from ..model import Instruction, PinnedInstruction
from .network import Network
from .tree import BoxItem, Leaf, Node, OutputBranch, ParallelNode, RungTree, SeriesNode, trees

if TYPE_CHECKING:
    from ..decode import Rung


def circuits(rung: Rung) -> list[Circuit]:
    """Return the circuit of each CLICK rung in *rung*.  See :func:`laddercodec.circuits`."""
    from . import network_of_rung

    net = network_of_rung(rung)
    if net.bypassed:
        e = net.bypassed[0]
        raise LayoutError(
            f"row {e.row + 1}, column {CONDITION_COLUMNS[e.col]}: a wire joins the two sides "
            "of the contact, so a circuit can't hold it",
            "C0002",
            code=Code.SHORTED_CONTACT,
        )
    out: list[Circuit] = []
    seen: Counter[int] = Counter()
    copies: Counter[int] = Counter()
    for index, tree in enumerate(trees(net, nop_split=True)):
        reader = _Reader(net, tree, seen, copies)
        comment = rung.comment if index == 0 else None
        out.append(Circuit(reader.branch(tree.branch, ()), comment))
    for e in net.edges:
        if seen[id(e)] != 1 + copies[id(e)]:
            raise LayoutError(
                f"row {e.row + 1}, column {CONDITION_COLUMNS[e.col]}: the circuit would hold "
                f"the contact {seen[id(e)]} times",
                code=Code.LAYOUT_CANNOT_DRAW,
            )
    return out


class _Reader:
    """Turns one tree of a network into public circuit types."""

    def __init__(
        self, net: Network, tree: RungTree, seen: Counter[int], copies: Counter[int]
    ) -> None:
        self.net = net
        #: How many times the circuits hold each contact edge, by ``id``.
        self.seen = seen
        #: How many copies of each contact before a tee the pins hold, by ``id``.
        self.copies = copies
        self.pins: dict[int, dict[str, Term]] = {}
        #: The terms of each pin that tees off its box's main input, by box and pin name.
        self.teed: dict[int, dict[str, list[Node]]] = {}
        for index, pin in tree.pins.items():
            sink = net.sinks[index]
            box = net.boxes[sink.box]
            token = box.token
            assert isinstance(token, PinnedInstruction)
            name = token.pin_names()[sink.slot - box.main - 1]
            if not pin.series:
                raise LayoutError(
                    f"row {sink.row + 1}: a wire from the rail feeds the {name}() input with "
                    "no contact, so the circuit can't hold it",
                    code=Code.INPUT_WITHOUT_CONTACT,
                )
            if pin.teed:
                # The box's branch knows the contacts before the tee.
                self.teed.setdefault(sink.box, {})[name] = pin.series
                continue
            terms = [self.node(n) for n in pin.series]
            self.pins.setdefault(sink.box, {})[name] = (
                terms[0] if len(terms) == 1 else Series(terms)
            )

    def branch(self, branch: OutputBranch, before: tuple[Node, ...]) -> Branch:
        """Return *branch* as a ``Branch``.  *before* holds the terms from the rail to it.

        A tee splits the conditions of its box's branch.  The terms after the tee rejoin
        the conditions, so the main input reads as it runs.
        """
        before = (*before, *branch.series)
        outputs = [
            self.branch(item, before) if isinstance(item, OutputBranch) else self.box(item, before)
            for item in branch.items
        ]
        series = list(branch.series)
        for item in branch.items:
            if isinstance(item, BoxItem) and item.after_tee is not None:
                series += item.after_tee
        return Branch(tuple(self.node(n) for n in series), tuple(outputs))

    def box(self, item: BoxItem, before: tuple[Node, ...]) -> Box:
        index = self.net.sinks[item.sink].box
        node = self.net.boxes[index]
        token = node.token
        if not (isinstance(token, Instruction) or (isinstance(token, str) and token == "NOP")):
            # A Rung built by hand can hold any object in its AF column.
            raise LayoutError(
                f"row {node.row + 1}, column AF: {token!r} is not an Instruction or 'NOP', "
                "and a circuit's Box holds only those",
                code=Code.INVALID_CIRCUIT,
            )
        if isinstance(token, PinnedInstruction):
            token = _unplaced(token)
        pins = self.pins.get(index, {})
        # A pin that tees off the main input reads as a pin from the rail, with its own copy
        # of the contacts before the tee.  A CLICK runs both forms the same way.
        for name, series in self.teed.get(index, {}).items():
            for edge in _edges(before):
                self.copies[id(edge)] += 1
            pins[name] = Series(self.node(n) for n in (*before, *series))
        return Box(cast(Any, token), pins)

    def node(self, node: Node) -> Term:
        if isinstance(node, Leaf):
            edge = node.edge
            self.seen[id(edge)] += 1
            if not isinstance(edge.contact, (Contact, CompareContact)):
                where = f"row {edge.row + 1}, column {CONDITION_COLUMNS[edge.col]}"
                raise LayoutError(
                    f"{where}: laddercodec could not decode the contact, and a circuit holds "
                    "only a Contact or a CompareContact",
                    code=Code.INVALID_CIRCUIT,
                )
            return edge.contact
        if isinstance(node, SeriesNode):
            return Series(self.node(child) for child in node.children)
        assert isinstance(node, ParallelNode), "a box sits only at the end of a branch"
        return Parallel(self.node(child) for child in node.children)


def _edges(nodes: tuple[Node, ...]) -> list[object]:
    """Return the contact edges of *nodes*, at any depth."""
    found: list[object] = []
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if isinstance(node, Leaf):
            found.append(node.edge)
        elif isinstance(node, (SeriesNode, ParallelNode)):
            stack.extend(node.children)
    return found


def _unplaced(token: PinnedInstruction) -> PinnedInstruction:
    """Return *token* with the ``pin_rows`` that its class gives by default.

    ``lay_out()`` sets the rows of the pins, so they are not part of the circuit.
    """
    default: Any = next(f.default for f in fields(cast(Any, token)) if f.name == "pin_rows")
    if default is MISSING or default == token.pin_rows:
        return token
    return token.with_pin_rows(default)
