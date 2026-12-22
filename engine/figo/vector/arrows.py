"""Arrows: how the figure draws an edge of the layout.

The blueprint decides an arrow's course (straight, diagonal, bent, curved),
its color, width, and dashes, which are measured from the pixels
(:meth:`~figo.canvas.measure.Pixels.line`); the layout adds what the
pixels cannot say reliably: the kind of head, a head at both ends, and a
*block* arrow (a broad filled shape, traced from the blueprint as is).

Everything here is in canvas units.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from figo.canvas.geometry import BBox
from figo.canvas.svg import local_name, sub_element, svg_number

Point = tuple[float, float]

#: Arrow color when the source gives none.
DEFAULT_LINE = "#4a5568"

#: Arrowhead paths in the marker's 10 x 10 box, tip at (10, 5).
HEADS = {
    "filled": {"d": "M 0 0 L 10 5 L 0 10 z"},
    "open": {"d": "M 1 1 L 10 5 L 1 9", "fill": "none", "stroke_width": "1.5"},
}


@dataclass(frozen=True)
class Arrow:
    """One arrow, resolved: its course and its look."""

    points: list[Point]
    color: str
    width: float
    #: Dash and gap length; ``None`` when solid.
    dash: tuple[float, float] | None = None
    #: ``filled``, ``open``, or ``none``.
    head: str = "filled"
    both: bool = False
    curve: bool = False
    #: The traced shape of a block arrow, drawn filled instead of a line.
    outline: list[Point] | None = None
    #: The head's length and width in canvas units, as measured; ``None``
    #: sizes it from the line's width.
    head_size: tuple[float, float] | None = None


class Markers:
    """Arrowheads in ``<defs>``, one per color, size, and kind, defined once."""

    def __init__(self, defs: ET.Element) -> None:
        self._defs = defs
        self._made: dict[tuple[str, tuple[float, float, float], str], str] = {}
        # A figure may already carry markers (the compiler's, or one the
        # template defines); a new name must not shadow any of them.
        self._names = {
            marker.get("id")
            for marker in defs
            if isinstance(marker.tag, str)
            and local_name(marker.tag) == "marker"
            and marker.get("id")
        }

    def _free_name(self) -> str:
        """A marker id no element in ``defs`` uses, numbered after ``ph-arrow``."""
        if "ph-arrow" not in self._names:
            name = "ph-arrow"
        else:
            # The compiler numbers its later heads from 2; keep that shape.
            index = 2
            while f"ph-arrow-{index}" in self._names:
                index += 1
            name = f"ph-arrow-{index}"
        self._names.add(name)
        return name

    def ref(
        self, color: str, size: tuple[float, float], head: str, inset: float = 0.0
    ) -> str:
        """``url(#...)`` of the head of this color, length, and width (canvas
        units), its tip ``inset`` units beyond the path's end (where a line
        stopped short of the tip leaves it)."""
        length, width = (round(v, 1) for v in size)
        inset = round(min(max(inset, 0.0), length), 1)
        key = (color, (length, width, inset), head)
        if key not in self._made:
            name = self._free_name()
            self._made[key] = name
            # Sized in canvas units (userSpaceOnUse) rather than stroke widths,
            # which make a thick line's head huge; the 10 x 10 box stretches
            # to the head's length and width.
            marker = sub_element(
                self._defs, "marker", id=name, viewBox="0 0 10 10",
                refX=svg_number(10 * (1 - inset / length)), refY=5,
                markerUnits="userSpaceOnUse", markerWidth=svg_number(length),
                markerHeight=svg_number(width), orient="auto-start-reverse",
                preserveAspectRatio="none",
            )  # fmt: skip
            paint = {"fill": color, **HEADS[head]}
            if paint["fill"] == "none":
                paint["stroke"] = color
            sub_element(marker, "path", **paint)
        return f"url(#{self._made[key]})"

    @property
    def empty(self) -> bool:
        return not self._made


def draw(parent: ET.Element, arrow: Arrow, markers: Markers) -> ET.Element:
    """The arrow's shape, appended to ``parent``."""
    if arrow.outline:
        corners = arrow.outline
        return sub_element(
            parent, "path", d=path_data(corners) + " Z", fill=arrow.color, stroke="none"
        )
    paint: dict[str, str] = {
        "d": path_data(arrow.points, curve=arrow.curve),
        "fill": "none",
        "stroke": arrow.color,
        "stroke_width": svg_number(arrow.width),
    }
    if arrow.dash:
        paint["stroke_dasharray"] = (
            f"{svg_number(arrow.dash[0])} {svg_number(arrow.dash[1])}"
        )
    if arrow.head != "none":
        size = head_size(arrow)
        # A filled head covers the line's end only where it is wider than the
        # line: a line run on to the tip shows its square end beside the
        # narrowing triangle. So the line stops a little inside the head's
        # base, and the marker puts its tip that far beyond, where the arrow
        # ends; at each end that has a head.
        back = 0.0
        if arrow.head == "filled":
            back = _trim_room(arrow.points, max(0.0, size[0] - max(1.0, arrow.width)))
            points = _trimmed(arrow.points, back, end=True)
            if arrow.both:
                points = _trimmed(points, back, end=False)
            paint["d"] = path_data(points, curve=arrow.curve)
        head = markers.ref(arrow.color, size, arrow.head, inset=back)
        paint["marker_end"] = head
        if arrow.both:
            paint["marker_start"] = head
    return sub_element(parent, "path", **paint)


def head_size(arrow: Arrow) -> tuple[float, float]:
    """The head's length and width: as measured, else about five line widths
    long and as wide; never longer than half the arrow."""
    if arrow.head_size is not None:
        length, width = arrow.head_size
    else:
        # About five line widths: what figures' heads measure (3-5), never
        # under 6 units (a hairline's head must still read as one).
        length = width = min(max(arrow.width * 5.0, 6.0), 28.0)
    total = sum(
        math.dist(a, b) for a, b in zip(arrow.points, arrow.points[1:], strict=False)
    )
    if length > total / 2:
        width, length = width * (total / 2) / length, total / 2
    # A head narrower than its line would leave the line's sides showing.
    return length, max(width, 2 * arrow.width)


def _trim_room(points: list[Point], by: float) -> float:
    """``by``, at most what the end segments allow (a third of each, so a
    line with heads at both ends keeps its middle)."""
    first, last = math.dist(points[0], points[1]), math.dist(points[-2], points[-1])
    return min(by, first / 3, last / 3)


def _trimmed(points: list[Point], by: float, *, end: bool) -> list[Point]:
    """``points`` shortened by ``by`` units at its end (or start)."""
    pts = points[::-1] if not end else list(points)
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    length = math.hypot(x1 - x0, y1 - y0)
    if length <= 0 or by <= 0:
        return points
    pts[-1] = (x1 - (x1 - x0) / length * by, y1 - (y1 - y0) / length * by)
    return pts if end else pts[::-1]


def path_data(points: list[Point], *, curve: bool = False) -> str:
    """Path data through ``points``: straight segments, or with ``curve`` a
    smooth curve through every point (Catmull-Rom, as cubic Béziers)."""
    start = f"M {svg_number(points[0][0])} {svg_number(points[0][1])}"
    if not curve or len(points) < 3:
        return start + "".join(
            f" L {svg_number(x)} {svg_number(y)}" for x, y in points[1:]
        )
    # Each piece runs from p1 to p2; its handles follow the tangent through
    # the neighbors p0 and p3 (the ends repeat themselves as neighbors).
    padded = [points[0], *points, points[-1]]
    pieces = []
    for p0, p1, p2, p3 in zip(padded, padded[1:], padded[2:], padded[3:], strict=False):
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        pieces.append(
            " C "
            + " ".join(f"{svg_number(x)} {svg_number(y)}" for x, y in (c1, c2, p2))
        )
    return start + "".join(pieces)


def snap(points: list[Point], source: BBox | None, target: BBox | None) -> list[Point]:
    """Move the route's ends onto the frames' outlines.

    The start moves to where the first segment, followed backwards, leaves
    the source frame; the tip to where the last segment enters the target
    frame. A segment that does not meet its frame ends at the nearest point
    of the outline instead. Any direction works: diagonal segments are
    clipped like straight ones.
    """
    points = list(points)
    if source is not None:
        points[0] = _onto(source, points[1], points[0])
    if target is not None:
        points[-1] = _onto(target, points[-2], points[-1])
    return points


def callout_lines(module: BBox, inset: BBox) -> list[tuple[Point, Point]]:
    """Corner-to-corner lines between the facing sides of ``module`` and the
    ``inset`` that opens it up, as zoom-in callouts are drawn."""
    dx, dy = inset.cx - module.cx, inset.cy - module.cy
    if abs(dy) * module.w >= abs(dx) * module.h:  # the inset lies above or below
        my, iy = (module.y2, inset.y) if dy > 0 else (module.y, inset.y2)
        return [((module.x, my), (inset.x, iy)), ((module.x2, my), (inset.x2, iy))]
    mx, ix = (module.x2, inset.x) if dx > 0 else (module.x, inset.x2)
    return [((mx, module.y), (ix, inset.y)), ((mx, module.y2), (ix, inset.y2))]


def _onto(frame: BBox, outside: Point, end: Point) -> Point:
    """Where the segment from ``outside`` toward ``end`` first meets ``frame``."""
    hit = _entry(frame, outside, end)
    if hit is not None:
        return hit
    # No crossing: clamp onto the nearest side of the outline.
    x = min(max(end[0], frame.x), frame.x2)
    y = min(max(end[1], frame.y), frame.y2)
    candidates = [
        (abs(x - frame.x), (frame.x, y)),
        (abs(frame.x2 - x), (frame.x2, y)),
        (abs(y - frame.y), (x, frame.y)),
        (abs(frame.y2 - y), (x, frame.y2)),
    ]
    return min(candidates, key=lambda item: item[0])[1]


def _entry(frame: BBox, start: Point, end: Point) -> Point | None:
    """First point on the box of the line from ``start`` through ``end``, by slab clipping.

    The parameter may run past ``end`` (an arrow drawn short of its frame is
    extended), but not behind ``start``.
    """
    dx, dy = end[0] - start[0], end[1] - start[1]
    if math.hypot(dx, dy) < 1e-9 or frame.covers(*start):
        return None
    low, high = 0.0, math.inf
    for origin, delta, lo, hi in (
        (start[0], dx, frame.x, frame.x2),
        (start[1], dy, frame.y, frame.y2),
    ):
        if abs(delta) < 1e-9:
            if not lo <= origin <= hi:
                return None
            continue
        t0, t1 = (lo - origin) / delta, (hi - origin) / delta
        low, high = max(low, min(t0, t1)), min(high, max(t0, t1))
    if low > high or low == math.inf:
        return None
    return start[0] + dx * low, start[1] + dy * low
