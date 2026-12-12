"""Read the circuits of the rungs in the fixtures with :func:`laddercodec.circuits`.

The tests use this to check that ``lay_out`` draws each rung that CLICK's syntax check left,
byte for byte.  :func:`fixture_circuits` returns the circuit of every rung in the fixtures
that ``circuits()`` can read.
"""

from __future__ import annotations

import warnings
from pathlib import Path

from laddercodec import Circuit, LaddercodecError, Rung, circuits, decode, read_csv


class NoCircuit(Exception):
    """Raised when a rung has no circuit."""


def circuits_of(rung: Rung) -> list[Circuit]:
    """Return the circuit of each CLICK rung in *rung*.  The comment goes on the first.

    Raise :class:`NoCircuit` for a rung with no circuit, such as a rung of wires alone.
    Raise ``LayoutError`` for a rung whose circuit ``circuits()`` can't read.
    """
    found = circuits(rung)
    if not found:
        raise NoCircuit("the rung has no circuit")
    return found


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
