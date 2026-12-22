"""A stack: layers of one shape, each offset from the one behind it, drawn
as flat sheets or as a block cut into slices.

Each layer is a box in oblique projection: a front face ``w`` x ``h``, and a
depth that shows as the shift ``(ox, oy)`` of its back face, so its top (or
bottom) and one side are parallelograms; a flat layer has no depth. Layer
``i`` sits ``i`` times ``(dx, dy)`` from the first, and later layers are
drawn over earlier ones. The two styles (:data:`STYLES`) fix all but two of
these numbers:

- ``sheets``: flat layers, each shifted from the one behind; the offset
  ``(dx, dy)`` is found;
- ``slices``: a block cut into slices seen at an angle, each slice's offset
  its own width (or height); the depth ``(ox, oy)`` is found.

The agent counts the layers and names the style. The two numbers are fitted
by drawing and comparing (:class:`Fit`): each candidate is drawn into a
label image and scored by how well its edges fall on the region's (F1
within two pixels) times how well the silhouettes overlap. The outline and
each face's fill are then read from the pixels the fitted faces cover.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from figo.canvas.colors import hex_color, rgb_color
from figo.canvas.geometry import BBox
from figo.canvas.svg import svg_number
from figo.vector.parts.common import (
    Region,
    boundaries,
    edges,
    grow,
    luminance,
    shrink,
    stroke_attrs,
)

STYLES = ("sheets", "slices")
FACES = ("front", "top", "side")
#: Drawings the coarse search compares, about.
BUDGET = 2500
#: Edges count as matching within this many pixels.
TOLERANCE = 2
#: Narrowest face, in pixels.
MIN_FACE = 3
#: A pixel this much darker than the faces is outline.
DARKER = 45.0
#: Pixels within this color distance of the outline are not read for a fill.
OUTLINE_NEAR = 60.0

Box = tuple[float, float, float, float]
Polygon = list[tuple[float, float]]


@dataclass(frozen=True)
class Geometry:
    """Where the layers are, in pixels: the first layer's front face at
    ``(x, y)``, ``w`` x ``h``; depth ``(ox, oy)``; layer offset ``(dx, dy)``."""

    n: int
    x: float
    y: float
    w: float
    h: float
    ox: float
    oy: float
    dx: float
    dy: float

    @classmethod
    def filling(
        cls, n: int, ox: float, oy: float, dx: float, dy: float, box: Box
    ) -> Geometry | None:
        """The ``n`` layers with these shifts that fill ``box`` (left, top,
        right, bottom), or ``None`` when the shifts leave no face."""
        left, top, right, bottom = box
        w = right - left - abs(ox) - (n - 1) * abs(dx)
        h = bottom - top - abs(oy) - (n - 1) * abs(dy)
        if w < MIN_FACE or h < MIN_FACE:
            return None
        x = left - min(0.0, ox) - min(0.0, (n - 1) * dx)
        y = top - min(0.0, oy) - min(0.0, (n - 1) * dy)
        return cls(n, x, y, w, h, ox, oy, dx, dy)

    def faces(self, i: int) -> dict[str, Polygon]:
        """Layer ``i``'s visible faces, in drawing order: the top (or bottom)
        and the side the depth shows, then the front."""
        x, y = self.x + i * self.dx, self.y + i * self.dy
        w, h, ox, oy = self.w, self.h, self.ox, self.oy
        faces = {}
        if abs(oy) >= 1:
            ey = y if oy < 0 else y + h
            faces["top"] = [
                (x, ey),
                (x + w, ey),
                (x + w + ox, ey + oy),
                (x + ox, ey + oy),
            ]
        if abs(ox) >= 1:
            ex = x + w if ox > 0 else x
            faces["side"] = [
                (ex, y),
                (ex + ox, y + oy),
                (ex + ox, y + h + oy),
                (ex, y + h),
            ]
        faces["front"] = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        return faces

    def labels(self, shape: tuple[int, ...]) -> Any:
        """Each pixel's face as a label image: ``1 + 3 * layer + face``, 0 outside."""
        import numpy as np
        from PIL import Image, ImageDraw

        image = Image.new("I", (shape[1], shape[0]), 0)
        draw = ImageDraw.Draw(image)
        for i in range(self.n):
            for name, polygon in self.faces(i).items():
                draw.polygon(polygon, fill=1 + 3 * i + FACES.index(name))
        return np.asarray(image)

    def moved(self, x: float, y: float) -> Geometry:
        return replace(self, x=self.x + x, y=self.y + y)


@dataclass(frozen=True)
class Stack:
    geometry: Geometry
    #: Per layer, the fill of each visible face.
    fills: list[dict[str, str]]
    stroke: str | None
    stroke_width: float
    #: How well the fitted drawing matches the region, 0 to 1.
    score: float


def measure_stack(image: Any, box: BBox, layers: int, style: str) -> Stack:
    """The stack of ``layers`` layers drawn as ``style`` in ``box`` of
    ``image`` (a Pillow image).

    Raises:
        ValueError: If the style is unknown, the count below 1, or the region
            holds nothing but background.
    """
    if style not in STYLES:
        raise ValueError(f"style is one of {', '.join(STYLES)}, not {style!r}")
    if layers < 1:
        raise ValueError("a stack has at least one layer")
    region = Region.read(image, box)
    fit = Fit(region.pixels, region.silhouette("stack"))
    geometry, score = fit.best(layers, style)
    fills, stroke, width = _paint(region.pixels, geometry)
    return Stack(geometry.moved(region.x, region.y), fills, stroke, width, score)


class Fit:
    """The region a stack is fitted to: its edges and silhouette."""

    def __init__(self, pixels: Any, silhouette: Any) -> None:
        import numpy as np

        self.shape = pixels.shape
        self.silhouette = silhouette
        self.edges = edges(pixels) & grow(silhouette, TOLERANCE)
        self.near_edges = grow(self.edges, TOLERANCE)
        ys, xs = np.nonzero(silhouette)
        self.box: Box = (
            float(xs.min()),
            float(ys.min()),
            float(xs.max() + 1),
            float(ys.max() + 1),
        )

    def score(self, geometry: Geometry) -> float:
        """F1 of the drawn and the region's edges, times the silhouettes' overlap."""
        labels = geometry.labels(self.shape)
        drawn, outline = labels > 0, boundaries(labels)
        if not outline.any() or not self.edges.any():
            return 0.0
        precision = (outline & self.near_edges).sum() / outline.sum()
        recall = (self.edges & grow(outline, TOLERANCE)).sum() / self.edges.sum()
        f1 = (
            2 * precision * recall / (precision + recall) if precision + recall else 0.0
        )
        overlap = (drawn & self.silhouette).sum() / max(
            1, (drawn | self.silhouette).sum()
        )
        return float(f1 * overlap)

    def best(self, n: int, style: str) -> tuple[Geometry, float]:
        """The best geometry of ``n`` layers in ``style``, and its score: the
        two free numbers on a grid over every value the region allows (about
        :data:`BUDGET` drawings), then to the pixel around the best."""
        left, top, right, bottom = self.box
        width, height = right - left, bottom - top
        if style == "sheets":
            spread = max(1, n - 1)
            reach = (width / spread, height / spread) if n > 1 else (0.0, 0.0)
            turns: tuple[bool, ...] = (False,)
        else:
            # Slices side by side, or one above another.
            reach, turns = (width / 2, height / 2), (False, True)

        def drawn(a: float, b: float, turned: bool) -> Geometry | None:
            if style == "sheets":
                return Geometry.filling(n, 0.0, 0.0, a, b, self.box)
            return _slices(n, a, b, self.box, vertical=turned)

        step = max(1.0, (4 * reach[0] * reach[1] * len(turns) / BUDGET) ** 0.5)
        coarse = [
            (self.score(g), a, b, turned, g)
            for turned in turns
            for a in _around(0.0, reach[0], step)
            for b in _around(0.0, reach[1], step)
            if (g := drawn(a, b, turned)) is not None
        ]
        score, a, b, turned, best = max(coarse, key=lambda item: item[0])
        for fine_a in _around(a, step, 1.0):
            for fine_b in _around(b, step, 1.0):
                g = drawn(fine_a, fine_b, turned)
                if g is not None and (s := self.score(g)) > score:
                    score, best = s, g
        return best, round(score, 3)


def _around(center: float, reach: float, step: float) -> list[float]:
    count = int(reach / step)
    return [center + k * step for k in range(-count, count + 1)]


def _slices(
    n: int, ox: float, oy: float, box: Box, *, vertical: bool
) -> Geometry | None:
    """``n`` slices side by side (or one above another) filling ``box``,
    each offset by its own width (or height)."""
    left, top, right, bottom = box
    if vertical:
        h = (bottom - top - abs(oy)) / n
        return Geometry.filling(n, ox, oy, 0.0, h if oy <= 0 else -h, box)
    w = (right - left - abs(ox)) / n
    return Geometry.filling(n, ox, oy, w if ox >= 0 else -w, 0.0, box)


def _paint(
    pixels: Any, geometry: Geometry
) -> tuple[list[dict[str, str]], str | None, float]:
    """Each layer's face fills, and the outline's color and width.

    The outline comes first: a layer of a flat stack shows only a strip as
    wide as the offset, half of it outline, so a fill is read from its face's
    pixels away from the outline's color. A face too thin to read takes the
    same face of the nearest layer that has one.
    """
    import numpy as np

    labels = geometry.labels(pixels.shape)
    stroke, width = _outline(pixels, labels)
    inner = shrink(labels, 1 + int(np.ceil(width)))
    away = np.ones(labels.shape, bool)
    if stroke is not None:
        away = (
            np.linalg.norm(pixels - np.array(rgb_color(stroke)), axis=2) > OUTLINE_NEAR
        )
    read: list[dict[str, str]] = []
    for i in range(geometry.n):
        layer = {}
        for name in geometry.faces(i):
            mask = (inner == 1 + 3 * i + FACES.index(name)) & away
            if mask.sum() >= MIN_FACE * MIN_FACE:
                layer[name] = hex_color(np.median(pixels[mask], axis=0))
        read.append(layer)
    fills = []
    for i in range(geometry.n):
        nearest = sorted(range(geometry.n), key=lambda j: abs(j - i))
        fills.append({
            name: next((read[j][name] for j in nearest if name in read[j]), "#cccccc")
            for name in geometry.faces(i)
        })  # fmt: skip
    return fills, stroke, width


def _outline(pixels: Any, labels: Any) -> tuple[str | None, float]:
    """The pixels near the faces' boundaries darker than the faces: their
    darker half's color, and how many cross a boundary (its width); ``None``
    when most boundaries show no such line."""
    import numpy as np

    lines = boundaries(labels)
    light = luminance(pixels)
    inner = shrink(labels, 2) > 0
    faces = np.median(light[inner]) if inner.any() else 255.0
    dark = grow(lines, 2) & (light < faces - DARKER)
    if dark.sum() < lines.sum() * 0.3:
        return None, 0.0
    core = dark & (light <= np.median(light[dark]))
    width = max(1.0, round(float(dark.sum() / lines.sum()), 1))
    return hex_color(np.median(pixels[core], axis=0)), width


def stack_svg(part_id: str, stack: Stack, scale: Any) -> str:
    """The stack as one ``<g>``: per layer, its faces as polygons, in canvas
    units (``scale``: ``figure.layout.Scale``)."""
    stroke = stroke_attrs(
        stack.stroke, stack.stroke_width, scale, ' stroke-linejoin="round"'
    )
    shapes = []
    for i, fills in enumerate(stack.fills):
        for name, polygon in stack.geometry.faces(i).items():
            points = " ".join(
                f"{svg_number(x * scale.x)},{svg_number(y * scale.y)}"
                for x, y in polygon
            )
            shapes.append(
                f'<polygon id="{part_id}-l{i + 1}-{name}" points="{points}" '
                f'fill="{fills[name]}"{stroke}/>'
            )
    return f'<g id="{part_id}">{"".join(shapes)}</g>'


def draw(image: Any, spec: Any, scale: Any) -> tuple[str, dict[str, Any]]:
    """The stack ``spec`` (:class:`~figo.vector.parts.PartSpec`) asks for, and what was measured."""
    stack = measure_stack(image, spec.region, spec.layers, spec.style)
    g = stack.geometry
    return stack_svg(spec.id, stack, scale), {
        "layers": g.n,
        "face": [round(g.w), round(g.h)],
        "offset": [round(g.dx, 1), round(g.dy, 1)],
        "depth": [round(g.ox), round(g.oy)],
        "outline": f"{stack.stroke} {stack.stroke_width:g}px" if stack.stroke else None,
        "fit": stack.score,
    }
