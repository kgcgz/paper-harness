"""The figure's layers: pictures below arrows, arrows below text.

Every text of the figure (node labels, titles, notes, arrow labels, typeset
formulas) sits in one group drawn last, :data:`TEXT_LAYER`, so no picture or
arrow drawn later can cover it. Each text names the object it belongs to
with ``ph-owner``, which the scene parser reads as nesting
(:mod:`figo.canvas.svg`): the checks see a node's text as the node's,
wherever it is drawn.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterator

from figo.canvas.svg import OWNER_ATTR, find_by_id

#: Id of the top layer that holds the figure's text.
TEXT_LAYER = "layer-text"


def text_layer(root: ET.Element) -> ET.Element:
    """The root's text layer, made if missing and kept last, so it draws on top."""
    layer = next((child for child in root if child.get("id") == TEXT_LAYER), None)
    if layer is None:
        namespace = (
            root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        )
        layer = ET.Element(f"{namespace}g", {"id": TEXT_LAYER})
    else:
        root.remove(layer)
    root.append(layer)
    return layer


def owned(root: ET.Element, owner: str) -> Iterator[ET.Element]:
    """Every element that belongs to ``owner``: inside its element, or drawn
    elsewhere with ``ph-owner`` naming it (with all their descendants)."""
    element = find_by_id(root, owner)
    if element is not None:
        yield from element.iter()
    for item in root.iter():
        if item.get(OWNER_ATTR) == owner:
            yield from item.iter()
