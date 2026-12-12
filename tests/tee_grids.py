"""Draw a rung whose pins tee off its box's main input wire, for the tests.

``lay_out()`` draws every pin from the rail, so no ``Circuit`` draws a tee.  This helper
builds the tee's network with the builder's parts, and draws it as ``read_csv`` lays out a
tee.
"""

from __future__ import annotations

from typing import Any, cast

from laddercodec import Box, Rung, Series, Term
from laddercodec._layout.build import _Builder
from laddercodec._layout.network import BoxNode, Network, Sink
from laddercodec._layout.render import render
from laddercodec._layout.tree import trees
from laddercodec.model import PinnedInstruction


def tee_rung(conditions: tuple[Term, ...], box: Box, after: Term) -> Rung:
    """Return the rung of *conditions*, then a tee, then *after* into *box*'s main input.

    Each pin of *box* starts at the tee.  ``Series(())`` as *after* is a wire.
    """
    token = box.instruction
    assert isinstance(token, PinnedInstruction)
    b = _Builder()
    tee = 0
    for term in conditions:
        tee = b.term(term, tee, None)
    main = b.term(after, tee, None)
    lead = token.lead_rows
    used = (
        *(False for _ in range(lead)),
        True,
        *(label is not None for label in token.pin_labels()),
    )
    b.sinks.append(Sink(main, b.next_row(), 0, lead))
    b.boxes.append(BoxNode(token, 0, tuple(range(len(used))), used, lead))
    pins = dict(box.pins)
    for offset, name in enumerate(token.pin_names()):
        slot = lead + 1 + offset
        if not used[slot]:
            continue
        term = pins.get(name)
        end = b.new_net() if term is None else b.term(term, tee, None)
        b.sinks.append(Sink(end, b.next_row(), 0, slot))
    net = Network(0, b.edges, b.sinks, b.boxes)
    (tree,) = trees(net)
    conditions_rows, instructions = render(net, tree)
    return Rung(cast(Any, conditions_rows), cast(Any, instructions), None)


def terms_of(term: Term) -> tuple[Term, ...]:
    """Return the terms that *term* puts in series: its own terms for a ``Series``."""
    return term.terms if isinstance(term, Series) else (term,)


def flattened(conditions: tuple[Term, ...], box: Box, after: Term) -> Box:
    """Return the box that ``circuits()`` reads from ``tee_rung(conditions, box, after)``.

    Each pin's term starts with its own copy of *conditions*.
    """
    pins = {name: Series((*conditions, *terms_of(term))) for name, term in box.pins}
    return Box(box.instruction, pins)
