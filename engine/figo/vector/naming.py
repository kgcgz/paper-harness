"""Where the blueprint writes a node's name: in its box, beside it, or nowhere.

Image models often set a component's name above or below its box ("Projection
layer g" over a small icon box) instead of inside it. Writing the name inside
such a box makes it overflow and puts it in the way of the box's arrows, so the
compiler asks here where the name is, in blueprint pixels, from the OCR lines
and the layout's own labels. Pure functions over the layout and OCR; the
compiler (``compile._Compiler._node``) draws what they decide.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from figo.canvas.geometry import BBox
from figo.ocr import TextBox, words
from figo.vector.layout import Layout, box

#: A text shows a name when more than this share of its words are the name's,
#: so "sampled answers" does not name "Candidate answers".
MATCH = 0.5
#: How far outside its box a name may sit, as a share of the box's larger side.
REACH = 0.75


@dataclass(frozen=True)
class NamePlace:
    """Where a node's name goes."""

    #: The name is in the box: the compiler writes it there.
    inside: bool
    #: OCR lines outside the box that show the name: the node's caption.
    caption: list[TextBox] = field(default_factory=list)


def share(text: str, wanted: set[str]) -> float:
    """The share of ``text``'s words that are in ``wanted``."""
    found = words(text)
    return sum(word in wanted for word in found) / len(found) if found else 0.0


def place_name(
    node_id: str,
    region: BBox,
    name: str,
    *,
    inside: list[TextBox],
    layout: Layout,
    ocr: list[TextBox],
    taken: list[BBox],
) -> NamePlace:
    """Where ``node_id``'s ``name`` goes, its box being ``region``.

    In order: OCR lines ``inside`` the box show it; else a layout label near
    the box writes it (the layout draws it, the box stays without it); else
    OCR lines near the box show it, which become its caption; else nothing
    shows it and it goes in the box, as before blueprints had captions.
    ``taken`` holds the OCR boxes other objects already wrote.
    """
    wanted = set(words(name))
    if any(share(line.text, wanted) > MATCH for line in inside):
        return NamePlace(inside=True)
    around = near(region)
    nodes = [box(n.box) for n in layout.nodes if n.id != node_id]
    for label in layout.labels:
        where = box(label.box)
        if (
            _in(where, around)
            and not any(_in(where, other) for other in nodes)
            and share(label.text, wanted) > MATCH
        ):
            return NamePlace(inside=False)
    # A line in another node's box is that node's; one in a layout label's box
    # is that label's.
    elsewhere = nodes + [box(label.box) for label in layout.labels]
    caption = [
        line
        for line in ocr
        if _in(line.box, around)
        and not _in(line.box, region)
        and line.box not in taken
        and not any(_in(line.box, other) for other in elsewhere)
        and share(line.text, wanted) > MATCH
    ]
    return NamePlace(inside=not caption, caption=caption)


def near(region: BBox) -> BBox:
    """Where a box's name may sit outside it (:data:`REACH`)."""
    reach = REACH * max(region.w, region.h)
    return BBox(
        region.x - reach, region.y - reach, region.w + 2 * reach, region.h + 2 * reach
    )


def _in(item: BBox, region: BBox) -> bool:
    """Whether ``item``'s center lies in ``region``."""
    return region.covers(item.cx, item.cy)
