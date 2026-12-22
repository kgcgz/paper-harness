"""Axis-aligned boxes in canvas units, the geometry every check works with."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise


@dataclass(frozen=True)
class BBox:
    """Axis-aligned box in canvas units; ``(x, y)`` is the top-left corner.

    As in SVG, y grows downward.
    """

    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def area(self) -> float:
        return max(self.w, 0.0) * max(self.h, 0.0)

    @classmethod
    def from_list(cls, values: Iterable[float]) -> BBox:
        """Build a box from ``[x, y, w, h]``."""
        x, y, w, h = (float(v) for v in values)
        return cls(x, y, w, h)

    @classmethod
    def from_points(cls, points: Iterable[tuple[float, float]]) -> BBox:
        """The smallest box around ``points`` (at least one)."""
        xs, ys = zip(*points, strict=True)
        return cls(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def union(self, other: BBox | None) -> BBox:
        """Return the smallest box containing both boxes."""
        if other is None:
            return self
        x, y = min(self.x, other.x), min(self.y, other.y)
        return BBox(x, y, max(self.x2, other.x2) - x, max(self.y2, other.y2) - y)

    def intersection_area(self, other: BBox) -> float:
        """Return the overlapping area."""
        w = min(self.x2, other.x2) - max(self.x, other.x)
        h = min(self.y2, other.y2) - max(self.y, other.y)
        return w * h if w > 0 and h > 0 else 0.0

    def overlap_ratio(self, other: BBox) -> float:
        """Overlap area divided by the smaller box's area (0 for degenerate boxes)."""
        smaller = min(self.area, other.area)
        return self.intersection_area(other) / smaller if smaller > 0 else 0.0

    def contains(self, other: BBox, tolerance: float = 0.0) -> bool:
        """Whether ``other`` lies inside this box, allowing ``tolerance`` slack."""
        return (
            other.x >= self.x - tolerance
            and other.y >= self.y - tolerance
            and other.x2 <= self.x2 + tolerance
            and other.y2 <= self.y2 + tolerance
        )

    def boundary_offset(self, px: float, py: float) -> float:
        """Signed distance from a point to the box boundary: negative inside, positive outside.

        ``edge_anchors`` uses it to tell a floating arrow end (positive) from
        one buried inside its node (negative).
        """
        dx = max(self.x - px, 0.0, px - self.x2)
        dy = max(self.y - py, 0.0, py - self.y2)
        if dx == 0.0 and dy == 0.0:
            return -min(px - self.x, self.x2 - px, py - self.y, self.y2 - py)
        return math.hypot(dx, dy)

    def iou(self, other: BBox) -> float:
        """Intersection over union: 1 for the same box, 0 for disjoint ones."""
        shared = self.intersection_area(other)
        union = self.area + other.area - shared
        return shared / union if union > 0 else 0.0

    def inset(self, amount: float) -> BBox:
        """The box shrunk by ``amount`` on every side (never below zero size)."""
        w, h = max(self.w - 2 * amount, 0.0), max(self.h - 2 * amount, 0.0)
        return BBox(self.cx - w / 2, self.cy - h / 2, w, h)

    def holds(self, x: float, y: float) -> bool:
        """Whether the point lies strictly inside the box."""
        return self.x < x < self.x2 and self.y < y < self.y2

    def covers(self, x: float, y: float) -> bool:
        """Whether the point lies inside the box or on its outline."""
        return self.x <= x <= self.x2 and self.y <= y <= self.y2

    def touches(self, other: BBox) -> bool:
        """Whether the boxes meet, edges included; zero-size boxes count."""
        return (
            self.x <= other.x2
            and other.x <= self.x2
            and self.y <= other.y2
            and other.y <= self.y2
        )

    def to_list(self, digits: int = 1) -> list[float]:
        """Return ``[x, y, w, h]`` rounded to ``digits``."""
        return [
            round(self.x, digits),
            round(self.y, digits),
            round(self.w, digits),
            round(self.h, digits),
        ]


Point = tuple[float, float]


def length_inside(route: Sequence[Point], box: BBox) -> float:
    """How much of a densely sampled route runs strictly inside ``box``.

    Routes come from the browser at about one point every 4 units, so the
    midpoint of each step decides whether the step is inside.
    """
    total = 0.0
    for (x0, y0), (x1, y1) in pairwise(route):
        if box.holds((x0 + x1) / 2, (y0 + y1) / 2):
            total += math.hypot(x1 - x0, y1 - y0)
    return total


def crossings(first: Sequence[Point], second: Sequence[Point]) -> list[Point]:
    """Points where two polylines cross; touching and collinear overlaps do not count."""
    found = []
    for a0, a1 in pairwise(first):
        for b0, b1 in pairwise(second):
            if (point := _segment_crossing(a0, a1, b0, b1)) is not None:
                found.append(point)
    return found


def _segment_crossing(a0: Point, a1: Point, b0: Point, b1: Point) -> Point | None:
    dax, day = a1[0] - a0[0], a1[1] - a0[1]
    dbx, dby = b1[0] - b0[0], b1[1] - b0[1]
    denominator = dax * dby - day * dbx
    if abs(denominator) < 1e-9:
        return None  # parallel or collinear
    t = ((b0[0] - a0[0]) * dby - (b0[1] - a0[1]) * dbx) / denominator
    u = ((b0[0] - a0[0]) * day - (b0[1] - a0[1]) * dax) / denominator
    if 0 < t < 1 and 0 < u < 1:
        return a0[0] + t * dax, a0[1] + t * day
    return None
