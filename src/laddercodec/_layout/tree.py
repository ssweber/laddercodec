"""Reduce a rung's network to a series-parallel tree, the way CLICK's syntax check reads it.

The reduction looks only at the shape of the circuit.  Two edges between the same two nets
become one parallel block.  A net with one edge in and one edge out joins its two edges in
series.  The reduction does not simplify the logic, so ``Or(C1, C1)`` stays two legs.  It
also leaves alone a run of contacts that is drawn at the start of two legs.

Every main box input gets an edge from its net to one shared sink, ``top``.  The reduction
runs from the rail to ``top``, so the outputs on one net become one parallel block of
items.  Each pin input is reduced on its own, to its pin's net.  The reduction starts at
the rail, or at the net where the pin tees off its box's main input (``pin_starts``).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import cast

from ..codes import Code
from ..errors import LayoutError
from .network import Edge, Network

# ---------------------------------------------------------------------------
# SP nodes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Leaf:
    edge: Edge

    @property
    def key(self) -> tuple[int, int]:
        return (self.edge.row, self.edge.col)


@dataclass(frozen=True)
class Out:
    """A box's main input (index into ``Network.sinks``), at the sink's row."""

    sink: int
    row: int

    @property
    def key(self) -> tuple[int, int]:
        return (self.row, 99)


@dataclass(frozen=True)
class SeriesNode:
    children: tuple[Node, ...]

    @property
    def key(self) -> tuple[int, int]:
        return min(c.key for c in self.children)


@dataclass(frozen=True)
class ParallelNode:
    children: tuple[Node, ...]

    @property
    def key(self) -> tuple[int, int]:
        return min(c.key for c in self.children)


Node = Leaf | Out | SeriesNode | ParallelNode


def _has_out(node: Node) -> bool:
    if isinstance(node, Out):
        return True
    if isinstance(node, Leaf):
        return False
    return any(_has_out(c) for c in node.children)


def _out_key(node: Node) -> tuple[int, int]:
    """Return the sort key of an output item, which is the key of its topmost box."""
    if isinstance(node, Out):
        return node.key
    if isinstance(node, (SeriesNode, ParallelNode)):
        return min(_out_key(c) for c in node.children if _has_out(c))
    raise AssertionError("an output item holds a box")


def _compound(kind: type[SeriesNode] | type[ParallelNode], children: list[Node]) -> Node:
    flat: list[Node] = []
    for child in children:
        flat.extend(child.children if isinstance(child, kind) else (child,))
    if kind is ParallelNode:
        items = [c for c in flat if _has_out(c)]
        legs = [c for c in flat if not _has_out(c)]
        if items and legs:
            raise AssertionError("an Or leg and an output share both ends")
        flat = sorted(flat, key=_out_key if items else (lambda c: c.key))
    return flat[0] if len(flat) == 1 else kind(tuple(flat))


# ---------------------------------------------------------------------------
# Reduction
# ---------------------------------------------------------------------------


@dataclass
class Arc:
    src: object
    dst: object
    node: Node


def reachable(start: object, arcs: list[Arc], *, reverse: bool = False) -> set[object]:
    adj: dict[object, list[object]] = defaultdict(list)
    for a in arcs:
        if reverse:
            adj[a.dst].append(a.src)
        else:
            adj[a.src].append(a.dst)
    seen = {start}
    stack = [start]
    while stack:
        for nxt in adj[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def reduce(source: object, sink: object, arcs: list[Arc]) -> Node:
    """Return the series-parallel tree of ``arcs`` between ``source`` and ``sink``.

    Raise :class:`LayoutError` (C0001) when the arcs do not reduce to one tree.
    """
    arcs = list(arcs)
    while True:
        changed = False
        groups: dict[tuple[object, object], list[Arc]] = defaultdict(list)
        for a in arcs:
            groups[a.src, a.dst].append(a)
        merged: list[Arc] = []
        for (s, d), group in groups.items():
            if len(group) > 1:
                changed = True
                merged.append(Arc(s, d, _compound(ParallelNode, [a.node for a in group])))
            else:
                merged.append(group[0])
        arcs = merged
        ins: dict[object, list[Arc]] = defaultdict(list)
        outs: dict[object, list[Arc]] = defaultdict(list)
        for a in arcs:
            outs[a.src].append(a)
            ins[a.dst].append(a)
        for node in list(ins):
            if node in (source, sink) or len(ins[node]) != 1 or len(outs[node]) != 1:
                continue
            a, b = ins[node][0], outs[node][0]
            arcs = [x for x in arcs if x is not a and x is not b]
            arcs.append(Arc(a.src, b.dst, _compound(SeriesNode, [a.node, b.node])))
            changed = True
            break
        if not changed:
            break
    if len(arcs) == 1 and arcs[0].src == source and arcs[0].dst == sink:
        return arcs[0].node
    raise LayoutError(
        "the rung's circuit is not series-parallel", "C0001", code=Code.NOT_SERIES_PARALLEL
    )


# ---------------------------------------------------------------------------
# Output tree
# ---------------------------------------------------------------------------


@dataclass
class BoxItem:
    """A box hanging off a net (``sink`` indexes ``Network.sinks``).

    ``after_tee`` is ``None`` for a box whose pins start at the rail.  For a box whose pins tee
    off its input wire at the net it hangs off, ``after_tee`` holds the series terms of the
    main input after that net.  It is empty when the main input has no contact of its own.
    """

    sink: int
    after_tee: list[Node] | None = None


@dataclass
class OutputBranch:
    """Contacts in series from a net, then the items hanging off their end net, in order."""

    series: list[Node]
    items: list[BoxItem | OutputBranch] = field(default_factory=list)


@dataclass
class PinCircuit:
    """The circuit feeding one pin input: series terms from the rail.

    When ``teed`` is set, the terms start at the net that the pin's box hangs off instead.
    """

    sink: int
    series: list[Node]
    teed: bool = False


@dataclass
class RungTree:
    """One CLICK rung: its main branch from the rail, and the circuit of every used pin."""

    branch: OutputBranch
    pins: dict[int, PinCircuit]  # sink index -> circuit


def _items(node: Node) -> list[BoxItem | OutputBranch]:
    if isinstance(node, Out):
        return [BoxItem(node.sink)]
    if isinstance(node, ParallelNode):
        out: list[BoxItem | OutputBranch] = []
        for child in node.children:
            out.extend(_items(child))
        return out
    if isinstance(node, SeriesNode):
        *series, last = node.children
        return [OutputBranch(list(series), _items(last))]
    raise AssertionError("a leaf cannot end at an output")


def _series_terms(node: Node | None) -> list[Node]:
    if node is None:
        return []
    return list(node.children) if isinstance(node, SeriesNode) else [node]


@dataclass
class Circuits:
    """A rung's contact arcs, split into the circuit of each box input.

    ``main_arcs`` holds every arc on a path into a main box input, including the arc from
    each main input's net to ``top``.  ``pin_arcs`` holds, for each used pin input, the
    contact arcs on a path into it.  Both include arcs that no rail reaches.  CLICK reports
    C0001 as well as C0202 for some rungs, and such a rung is series-parallel only when
    those arcs are left out.
    """

    arcs: list[Arc]  # one per contact edge
    fwd: set[object]  # nets the rail reaches through contacts
    fed: set[object]  # nets a contact ends on
    main: list[int]  # indexes into Network.sinks
    pins: list[int]
    top: object
    main_arcs: list[Arc]
    pin_arcs: dict[int, list[Arc]]

    def used(self) -> set[int]:
        """Return the ``id`` of every arc in the circuit of any box input."""
        found = {id(a) for a in self.main_arcs}
        for mine in self.pin_arcs.values():
            found.update(id(a) for a in mine)
        return found


def circuits(net: Network) -> Circuits:
    """Split ``net``'s contacts into the circuit feeding each box input."""
    arcs = [Arc(e.src, e.dst, Leaf(e)) for e in net.edges]
    main = [i for i, s in enumerate(net.sinks) if s.slot == net.boxes[s.box].main]
    # Leave out a pin input that no wire or contact reaches.  CLICK saves a box with such a
    # pin, and the pin's row stays blank.  CLICK's syntax check reports C0202 at the AF cell
    # of a pin whose row holds nothing.
    touched = {e.src for e in net.edges} | {e.dst for e in net.edges}
    pins = [
        i
        for i, s in enumerate(net.sinks)
        if s.slot != net.boxes[s.box].main and (s.net == net.rail or s.net in touched)
    ]
    top = object()
    with_outs = arcs + [Arc(net.sinks[i].net, top, Out(i, net.sinks[i].row)) for i in main]
    keep = reachable(top, with_outs, reverse=True)
    pin_arcs: dict[int, list[Arc]] = {}
    for i in pins:
        back = reachable(net.sinks[i].net, arcs, reverse=True)
        pin_arcs[i] = [a for a in arcs if a.src in back and a.dst in back]
    return Circuits(
        arcs=arcs,
        fwd=reachable(net.rail, arcs),
        fed={e.dst for e in net.edges},
        main=main,
        pins=pins,
        top=top,
        main_arcs=[a for a in with_outs if a.src in keep and a.dst in keep],
        pin_arcs=pin_arcs,
    )


def pin_starts(net: Network, c: Circuits) -> dict[int, object | None]:
    """Return the net where the circuit of each pin in ``c.pins`` starts, by sink index.

    A CLICK pin starts at the rail, or it tees off its box's main input wire after contacts
    that it shares with the main input.  The value is ``net.rail`` for a pin that shares no
    contact with any main input.  It is the net of the tee for a pin that tees off.  It is
    ``None`` for a pin that shares contacts with a main input in any other way.
    """
    main_ids = {id(a) for a in c.main_arcs}
    starts: dict[int, object | None] = {}
    for i in c.pins:
        mine = c.pin_arcs[i]
        shared = {id(a) for a in mine if id(a) in main_ids}
        own = [a for a in mine if id(a) not in main_ids]
        starts[i] = _tee_net(net, c, i, shared, own) if shared else net.rail
    return starts


def _tee_net(
    net: Network, c: Circuits, pin: int, shared: set[int], own: list[Arc]
) -> object | None:
    """Return the net where the pin at sink *pin* tees off its box's main input, or None.

    *shared* holds the ``id`` of each of the pin's arcs that a main input uses too, and
    *own* holds the pin's other arcs.  The pin tees off a net N when all of these hold:

    - the pin's own arcs all start from N, and N is not the rail;
    - the shared arcs are exactly the arcs on the paths from the rail to N;
    - every path from the rail to the box's main input runs through N;
    - every box input that N reaches is an input of the pin's box.

    A ``Branch`` whose conditions end at N, and whose only output is the box, draws such a
    circuit.
    """
    sink = net.sinks[pin]
    sources = {a.src for a in own} - {a.dst for a in own}
    if len(sources) != 1:
        return None
    (tee,) = sources
    if tee == net.rail:
        return None
    before = reachable(tee, c.arcs, reverse=True)
    if shared != {id(a) for a in c.arcs if a.src in before and a.dst in before}:
        return None
    main = next(net.sinks[i].net for i in c.main if net.sinks[i].box == sink.box)
    feeds_main = reachable(main, c.arcs, reverse=True)
    if tee not in feeds_main:
        return None
    if tee != main:
        around = [
            a
            for a in c.arcs
            if a.src in feeds_main and a.dst in feeds_main and tee not in (a.src, a.dst)
        ]
        if main in reachable(net.rail, around):
            return None
    ahead = reachable(tee, c.arcs)
    if any(s.net in ahead and s.box != sink.box for s in net.sinks):
        return None
    return tee


def _end_net(node: Node) -> object:
    """Return the net where a term of a series ends."""
    while not isinstance(node, Leaf):
        if isinstance(node, Out):
            raise AssertionError("a series term holds no box")
        node = node.children[-1]
    return node.edge.dst


def _split_at_tee(items: list[BoxItem | OutputBranch], sink: int, tee: object) -> bool:
    """Split the series in front of the box of main input *sink* at net *tee*.

    The terms after *tee* become the box's ``after_tee``.  Return False when the box is not
    the only item of a branch whose series runs through *tee*.
    """
    for item in items:
        if not isinstance(item, OutputBranch):
            continue
        if item.items == [BoxItem(sink)]:
            box = item.items[0]
            assert isinstance(box, BoxItem)
            for k, term in enumerate(item.series):
                if _end_net(term) == tee:
                    box.after_tee = item.series[k + 1 :]
                    item.series = item.series[: k + 1]
                    return True
            return False
        if _split_at_tee(item.items, sink, tee):
            return True
    return False


def nothing_to_lay_out(net: Network, main: list[int]) -> bool:
    """Return True when the rung has no contacts and every box is a NOP not wired to the rail."""
    return not net.edges and all(
        net.boxes[net.sinks[i].box].token == "NOP" and net.sinks[i].net != net.rail for i in main
    )


def trees(net: Network, c: Circuits | None = None, *, nop_split: bool = False) -> list[RungTree]:
    """Return the rung's series-parallel trees, one for each CLICK rung it splits into.

    ``c`` is ``circuits(net)``, if the caller has it already.  Raises LayoutError for a shape
    CLICK refuses (C0001, C0202, and C000A for the pins of one box that start from different
    places).  It also raises it for a shape this layout does not handle, such as a contact
    on the circuits of two box inputs where one of them is a pin, other than the contacts
    before a tee.

    No capture shows how CLICK splits a rung that holds a NOP behind a contact, or whose
    outputs are all NOPs, so the layout raises ``layout-nop-split`` for it.  With
    *nop_split*, the rung is split as any other rung is.  ``laddercodec.circuits()`` reads a
    rung that way, because it returns the circuits and draws nothing.
    """
    rail = net.rail
    if c is None:
        c = circuits(net)
    for e in net.edges:
        if e.src not in c.fwd:
            raise LayoutError(
                f"row {e.row} column {e.col}: the contact's input reaches no rail",
                "C0202",
                code=Code.NO_RAIL,
            )
    main, pins = c.main, c.pins
    if nothing_to_lay_out(net, main):
        return []
    for i in main + pins:
        s = net.sinks[i]
        if s.net != rail and s.net not in c.fwd:
            raise LayoutError(
                f"row {s.row}: the box input reaches no rail", "C0202", code=Code.UNPOWERED_BOX
            )

    # Each pin's circuit is drawn on rows of its own, from the rail or from the net where it
    # tees off its box's main input.  A contact that two box inputs share in any other way
    # would be drawn once for each input, so refuse it.
    main_used = {id(a) for a in c.main_arcs}
    starts = pin_starts(net, c)
    pin_used: set[int] = set()
    pin_trees: dict[int, PinCircuit] = {}
    box_starts: dict[int, set[object]] = {}
    for i in pins:
        s = net.sinks[i]
        start = starts[i]
        own = [a for a in c.pin_arcs[i] if id(a) not in main_used]
        if start is None:
            raise LayoutError(
                f"row {s.row}: a pin input shares contacts with a main input",
                code=Code.INPUT_SHARES_ENABLE,
            )
        if any(id(a) in pin_used for a in own):
            raise LayoutError(
                f"row {s.row}: a pin input shares contacts with another pin input",
                code=Code.INPUTS_SHARE_CONTACTS,
            )
        pin_used.update(id(a) for a in own)
        node = None if s.net == start else reduce(start, s.net, own)
        pin_trees[i] = PinCircuit(i, _series_terms(node), teed=start != rail)
        if own:
            box_starts.setdefault(s.box, set()).add(start)
    for b, found in box_starts.items():
        if len(found) > 1:
            raise LayoutError(
                f"row {net.boxes[b].row}: the pins of a box start from different places",
                "C000A",
                code=Code.INPUTS_FROM_DIFFERENT_BRANCHES,
            )
    tees = {
        b: found.pop() for b, found in box_starts.items() if len(found) == 1 and rail not in found
    }
    used = c.used()
    for a in c.arcs:
        if id(a) not in used:
            e = cast(Leaf, a.node).edge
            raise LayoutError(
                f"row {e.row} column {e.col}: the contact feeds no box", code=Code.FEEDS_NO_BOX
            )
    if not main:
        if net.edges:
            raise LayoutError("the rung has contacts but no box", code=Code.NO_COIL)
        return []
    root = reduce(rail, c.top, c.main_arcs)
    items = _items(root)
    for i in main:
        tee = tees.get(net.sinks[i].box)
        if tee is not None and not _split_at_tee(items, i, tee):
            raise LayoutError(
                f"row {net.sinks[i].row}: a pin input shares contacts with a main input",
                code=Code.INPUT_SHARES_ENABLE,
            )
    if (
        len(items) > 1
        and not nop_split
        and any(net.boxes[net.sinks[i].box].token == "NOP" for i in main)
    ):
        # The callers first drop each NOP on the rail's net when the rung has a box that is
        # not such a NOP (``without_rail_nops``).  So this NOP is behind a contact, or every
        # box is a NOP.  No capture shows how CLICK splits either rung.
        raise LayoutError(
            "laddercodec can't split a rung into CLICK rungs when it holds a NOP behind a "
            "contact, or when all of its outputs are NOPs. Write each output in a rung of its "
            "own, or remove the NOP.",
            code=Code.LAYOUT_NOP_SPLIT,
        )
    out: list[RungTree] = []
    for item in items:
        branch = item if isinstance(item, OutputBranch) else OutputBranch([], [item])
        boxes = _box_ids(branch, net)
        mine_pins = {i: p for i, p in pin_trees.items() if net.sinks[i].box in boxes}
        out.append(RungTree(branch, mine_pins))
    return out


def _box_ids(branch: OutputBranch, net: Network) -> set[int]:
    found: set[int] = set()
    for item in branch.items:
        if isinstance(item, BoxItem):
            found.add(net.sinks[item.sink].box)
        else:
            found |= _box_ids(item, net)
    return found
