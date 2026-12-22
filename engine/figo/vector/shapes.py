"""The SVG elements the compiler writes: frames (with their shadows) and texts.

Pure functions of a parent element, a placed box, and the style measured
from the blueprint (:mod:`figo.canvas.measure`), scaled to the canvas
(:class:`~figo.vector.layout.Scale`); :mod:`figo.vector.compile` decides what
goes where.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from figo.canvas.geometry import BBox
from figo.canvas.measure import FrameStyle
from figo.canvas.svg import sub_element, svg_number
from figo.vector import arrows
from figo.vector.layout import Scale

Point = tuple[float, float]


def frame(
    parent: ET.Element, placed: BBox, style: FrameStyle, scale: Scale, *, fill: str
) -> None:
    """The frame shape, first in its object as the contract asks; a shadow,
    when the blueprint shows one, goes behind it, so the frame is marked
    ``ph-frame``. ``fill`` is a color or a gradient's ``url(#...)``."""
    shape = style.shape
    paint: dict[str, Any] = {"fill": "none" if shape == "none" else fill}
    if style.stroke and shape != "none":
        paint["stroke"] = style.stroke
        paint["stroke_width"] = svg_number(max(0.5, style.stroke_width * scale.mean))
        if style.dash:
            dash, gap = (value * scale.mean for value in style.dash)
            paint["stroke_dasharray"] = f"{svg_number(dash)} {svg_number(gap)}"
    else:
        paint["stroke"] = "none"
    if style.shadow and shape != "none":
        dx, dy = style.shadow.dx * scale.x, style.shadow.dy * scale.y
        _shape(
            parent, shape, BBox(placed.x + dx, placed.y + dy, placed.w, placed.h),
            style, scale, (dx, dy), fill=style.shadow.color, stroke="none",
        )  # fmt: skip
        paint["ph_frame"] = "true"
    _shape(parent, shape, placed, style, scale, (0.0, 0.0), **paint)


def _shape(
    parent: ET.Element,
    shape: str,
    placed: BBox,
    style: FrameStyle,
    scale: Scale,
    offset: Point,
    **paint: Any,
) -> None:
    """One frame shape at ``placed``; ``offset`` moves a traced outline along."""
    if shape in ("ellipse", "circle"):
        sub_element(
            parent, "ellipse", cx=svg_number(placed.cx), cy=svg_number(placed.cy),
            rx=svg_number(placed.w / 2), ry=svg_number(placed.h / 2), **paint,
        )  # fmt: skip
    elif shape == "diamond":
        corners = [
            (placed.cx, placed.y), (placed.x2, placed.cy),
            (placed.cx, placed.y2), (placed.x, placed.cy),
        ]  # fmt: skip
        points = " ".join(f"{svg_number(x)},{svg_number(y)}" for x, y in corners)
        sub_element(parent, "polygon", points=points, **paint)
    elif shape == "traced" and style.outline:
        corners = [
            (x + offset[0], y + offset[1])
            for x, y in (scale.point(point) for point in style.outline)
        ]
        sub_element(parent, "path", d=arrows.path_data(corners) + " Z", **paint)
    else:
        radius = style.radius * scale.mean if shape == "rounded" else 0
        rounded = {"rx": svg_number(radius)} if radius else {}
        sub_element(
            parent, "rect", x=svg_number(placed.x), y=svg_number(placed.y), width=svg_number(placed.w),
            height=svg_number(placed.h), **rounded, **paint,
        )  # fmt: skip


def text(
    parent: ET.Element,
    lines: list[str],
    x: float,
    y: float,
    size: float,
    color: str,
    anchor: str,
    *,
    bold: bool = False,
    owner: str | None = None,
) -> None:
    """A ``<text>`` whose lines are centered as a block on ``y``; ``owner``
    names the object it belongs to when it is drawn in the text layer."""
    # Lines are 1.2 em apart; the first baseline sits so the block's middle is y.
    first = y - (len(lines) - 1) * 0.6 * size
    attributes = {
        "x": svg_number(x),
        "y": svg_number(first),
        "font_size": svg_number(size),
        "fill": color,
        "dominant_baseline": "middle",
    }
    if anchor != "start":
        attributes["text_anchor"] = anchor
    if bold:
        attributes["font_weight"] = "bold"
    if owner:
        attributes["ph_owner"] = owner
    element = sub_element(parent, "text", **attributes)
    if len(lines) == 1:
        element.text = lines[0]
        return
    for index, line in enumerate(lines):
        span = sub_element(
            element, "tspan", x=svg_number(x), dy="0" if index == 0 else "1.2em"
        )
        span.text = line
