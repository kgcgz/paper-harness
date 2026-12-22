"""Fit a compiled figure's node text to its frames, as the browser measures it.

The compiler sizes text from the blueprint (cap height, ``compile._font``) but
sets it in Termes, whose widths differ from the blueprint's sans-serif, and
it has no font metrics to tell. So a label can come out a few units wider
than its box. This pass reads the browser's measurement of the compiled
figure and, for each ``<text>`` a node, extra, or legend owns that sticks out
of its frame, shrinks the text until it fits and moves it back inside. The
agent then starts from a figure whose text already fits, instead of spending
turns nudging font sizes.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from figo.canvas.geometry import BBox
from figo.canvas.scene import FRAMED_ROLES, Scene
from figo.canvas.svg import iter_elements, local_name, parse_tree, serialize, svg_number

#: Space kept between fitted text and its frame, in em of the fitted size.
PAD_EM = 0.25
#: The smallest factor a font is shrunk by; text needing more is left for the
#: agent (wrapping or a larger frame reads better than tiny text).
MIN_FACTOR = 0.6
_NUMBER = re.compile(r"^[-+]?\d*\.?\d+")


def fit_text(svg: str, scene: Scene) -> str:
    """``svg`` with each overflowing node text shrunk and moved into its frame.

    ``scene`` is the browser's measurement of ``svg`` itself: text runs are
    matched to elements by their index.
    """
    root = parse_tree(svg)
    elements = list(iter_elements(root))
    changed = False
    for run in scene.texts:
        owner = scene.objects.get(run.owner) if run.owner else None
        if owner is None or owner.role not in (*FRAMED_ROLES, "legend"):
            continue
        frame, ink = owner.frame, run.bbox
        if frame is None or ink is None or frame.contains(ink) or not run.font_size:
            continue
        element = elements[run.element_index]
        if local_name(element.tag) != "text":
            continue
        changed |= _fit(element, ink, frame, run.font_size)
    return serialize(root) if changed else svg


def _fit(element: ET.Element, ink: BBox, frame: BBox, size: float) -> bool:
    """Shrink ``element`` (measured ``ink``) to fit ``frame``, keeping its center,
    then shift it inside; ``False`` if it would have to shrink too much."""
    pad = PAD_EM * size
    room_w, room_h = frame.w - 2 * pad, frame.h - 2 * pad
    if room_w <= 0 or room_h <= 0:
        return False
    factor = min(1.0, room_w / ink.w, room_h / ink.h)
    if factor < MIN_FACTOR:
        return False
    # Font sizes, and so the line spacing in em, scale about the block's
    # middle (the compiler centers blocks with dominant-baseline middle).
    cx, cy = ink.cx, ink.cy
    for node in element.iter():
        if (value := _number(node.get("font-size"))) is not None:
            node.set("font-size", svg_number(value * factor))
    if (y := _number(element.get("y"))) is not None:
        element.set("y", svg_number(cy + (y - cy) * factor))
    w, h = ink.w * factor, ink.h * factor
    # Move the shrunk block inside the frame, padding kept.
    dx = _shift(cx - w / 2, cx + w / 2, frame.x + pad, frame.x2 - pad)
    dy = _shift(cy - h / 2, cy + h / 2, frame.y + pad, frame.y2 - pad)
    for node in element.iter():
        if dx and (x := _number(node.get("x"))) is not None:
            node.set("x", svg_number(x + dx))
    if dy and (y := _number(element.get("y"))) is not None:
        element.set("y", svg_number(y + dy))
    return True


def _shift(low: float, high: float, lower: float, upper: float) -> float:
    """How far to move ``[low, high]`` to lie within ``[lower, upper]``."""
    if low < lower:
        return lower - low
    if high > upper:
        return upper - high
    return 0.0


def _number(value: str | None) -> float | None:
    """A plain number attribute; ``None`` for lists, units other than none, or em."""
    if value is None or not (match := _NUMBER.match(value.strip())):
        return None
    return float(match.group(0)) if match.group(0) == value.strip() else None
