"""Read the circuit of a laid-out rung as a public :class:`~laddercodec.Circuit`.

The tests use this to check that ``lay_out`` draws each rung that CLICK's syntax check left,
byte for byte.  It walks the same series-parallel trees as ``laddercodec._layout.circuit()``,
and builds the public types in place of tuples.  :func:`fixture_circuits` returns the circuit
of every rung in the fixtures that it can read.
"""

from __future__ import annotations

import warnings
from pathlib import Path

from laddercodec import (
    Box,
    Branch,
    Circuit,
    CompareContact,
    Contact,
    LaddercodecError,
    Parallel,
    Rung,
    Series,
    decode,
    read_csv,
)
from laddercodec._layout import network_of_rung
from laddercodec._layout.network import Network
from laddercodec._layout.tree import (
    Leaf,
    Node,
    Out,
    OutputBranch,
    ParallelNode,
    RungTree,
    SeriesNode,
    trees,
)
from laddercodec.model import PinnedInstruction


class NoCircuit(Exception):
    """Raised when a rung holds a part that a public circuit can't express."""


def circuits_of(rung: Rung) -> list[Circuit]:
    """Return the circuit of each CLICK rung in *rung*.  The comment goes on the first.

    Raise :class:`NoCircuit` for a rung that the public types can't express, such as one with
    an ``UnknownCondition`` or a pin wired straight from the rail.  Raise ``LayoutError`` for
    a rung with no series-parallel circuit.
    """
    net = network_of_rung(rung)
    found = trees(net)
    if not found:
        raise NoCircuit("the rung has no circuit")
    return [
        Circuit(_Reader(net, tree).branch(tree.branch), rung.comment if index == 0 else None)
        for index, tree in enumerate(found)
    ]


def fixture_circuits(every: int = 1) -> list[tuple[str, Circuit]]:
    """Return the circuit of each CLICK rung in the fixtures, each with the file and the
    number of the rung that it comes from.

    The rungs are those of every ``.csv`` and ``.bin`` under ``tests/fixtures``, in path
    order.  With *every* above 1, only the first file and every *every*-th file after it are
    read.  A CSV that ``read_csv`` refuses is read with ``unchecked=True``.  A file that
    neither reads nor decodes gives no circuit, and neither does a rung that
    :func:`circuits_of` refuses.
    """
    fixtures = Path(__file__).parent / "fixtures"
    paths = [p for p in sorted(fixtures.rglob("*")) if p.suffix in (".csv", ".bin")]
    out: list[tuple[str, Circuit]] = []
    for path in paths[::every]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                if path.suffix == ".bin":
                    rungs = decode(path.read_bytes())
                else:
                    try:
                        rungs = read_csv(path)
                    except LaddercodecError:
                        rungs = read_csv(path, unchecked=True)
            except LaddercodecError:
                continue
        name = path.relative_to(fixtures).as_posix()
        for index, rung in enumerate(rungs, 1):
            try:
                found = circuits_of(rung)
            except (NoCircuit, LaddercodecError):
                continue
            out.extend((f"{name} rung {index}", circuit) for circuit in found)
    return out


class _Reader:
    def __init__(self, net: Network, tree: RungTree) -> None:
        self.net = net
        self.pins: dict[int, dict[str, object]] = {}
        for index, pin in tree.pins.items():
            sink = net.sinks[index]
            box = net.boxes[sink.box]
            token = box.token
            assert isinstance(token, PinnedInstruction)
            name = token.pin_names()[sink.slot - box.main - 1]
            if not pin.series:
                raise NoCircuit("a pin is wired straight from the rail")
            terms = [self.node(n) for n in pin.series]
            self.pins.setdefault(sink.box, {})[name] = (
                terms[0] if len(terms) == 1 else Series(terms)
            )

    def branch(self, branch: OutputBranch) -> Branch:
        outputs = [
            self.branch(item) if isinstance(item, OutputBranch) else self.box(item.sink)
            for item in branch.items
        ]
        return Branch(tuple(self.node(n) for n in branch.series), tuple(outputs))

    def box(self, sink: int) -> Box:
        index = self.net.sinks[sink].box
        return Box(self.net.boxes[index].token, self.pins.get(index, {}))  # type: ignore[arg-type]

    def node(self, node: Node) -> object:
        if isinstance(node, Leaf):
            contact = node.edge.contact
            if not isinstance(contact, (Contact, CompareContact)):
                raise NoCircuit(f"{contact!r} is not a contact")
            return contact
        if isinstance(node, Out):
            raise NoCircuit("a box inside the conditions")
        kind = Series if isinstance(node, SeriesNode) else Parallel
        assert isinstance(node, (SeriesNode, ParallelNode))
        return kind(tuple(self.node(c) for c in node.children))
