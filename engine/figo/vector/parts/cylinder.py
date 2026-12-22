"""A cylinder seen from a little above: a database.

Its outline is a box with an ellipse for a top and half an ellipse for a
bottom. The silhouette's box gives the center, the radius across, and the
height; the ellipses' height ``ry`` is the one whose drawn silhouette
overlaps the region's best. The top's fill is read inside the top ellipse,
the body's beside its middle, the outline where its left side crosses the
middle height.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from figo.canvas.colors import hex_color
from figo.canvas.geometry import BBox
from figo.canvas.svg import svg_number
from figo.vector.parts.common import Region, luminance, stroke_attrs

#: A pixel this much darker than the body is outline.
DARKER = 45.0
#: How far into the body the outline is looked for, in pixels.
OUTLINE_DEPTH = 12


@dataclass(frozen=True)
class Cylinder:
    """In blueprint pixels: the center across, the top ellipse's center and
    the bottom's, and the ellipses' radii."""

    cx: float
    top: float
    bottom: float
    rx: float
    ry: float
    top_fill: str
    body_fill: str
    stroke: str | None
    stroke_width: float
    #: How well the drawn silhouette overlaps the region's, 0 to 1.
    score: float


def measure_cylinder(image: Any, box: BBox) -> Cylinder:
    """The cylinder in ``box`` of ``image`` (a Pillow image).

    Raises:
        ValueError: If the region holds nothing but background.
    """
    import numpy as np

    region = Region.read(image, box)
    pixels = region.pixels
    solid = _filled(region.silhouette("cylinder"))
    ys, xs = np.nonzero(solid)
    left, right, upper, lower = (
        int(xs.min()),
        int(xs.max()) + 1,
        int(ys.min()),
        int(ys.max()) + 1,
    )
    cx, rx = (left + right) / 2, (right - left) / 2

    def overlap(ry: float) -> float:
        drawn = _silhouette(solid.shape, left, right, upper, lower, ry)
        return float((drawn & solid).sum() / max(1, (drawn | solid).sum()))

    ry = max(
        (r / 2 for r in range(2, int((lower - upper) * 0.9))), key=overlap, default=1.0
    )
    top = pixels[
        int(upper + 0.6 * ry) : int(upper + 1.4 * ry) + 1,
        int(cx - 0.4 * rx) : int(cx + 0.4 * rx),
    ]
    body = pixels[
        int(upper + 2.2 * ry) : int(lower - 1.2 * ry),
        int(left + 0.15 * rx) : int(left + 0.35 * rx),
    ]
    top_fill = np.median(top.reshape(-1, 3), axis=0)
    body_fill = np.median(body.reshape(-1, 3), axis=0) if body.size else top_fill
    crossing = pixels[(upper + lower) // 2, left : left + OUTLINE_DEPTH]
    dark = luminance(crossing) < luminance(body_fill) - DARKER
    return Cylinder(
        cx + region.x, upper + ry + region.y, lower - ry + region.y, rx, ry,
        hex_color(top_fill), hex_color(body_fill),
        hex_color(np.median(crossing[dark], axis=0)) if dark.any() else None,
        float(dark.sum()), round(overlap(ry), 3),
    )  # fmt: skip


def _filled(silhouette: Any) -> Any:
    """``silhouette`` with each row filled between its outermost pixels: the
    outline closes the body, whose inside may be as pale as the background."""
    import numpy as np

    solid = np.zeros_like(silhouette)
    for y, row in enumerate(silhouette):
        if (xs := np.nonzero(row)[0]).size:
            solid[y, xs.min() : xs.max() + 1] = True
    return solid


def _silhouette(shape: tuple[int, ...], left: int, right: int, upper: int, lower: int,
                ry: float) -> Any:  # fmt: skip
    """A cylinder's silhouette filling the box, with ellipses ``ry`` high."""
    import numpy as np
    from PIL import Image, ImageDraw

    mask = Image.new("1", (shape[1], shape[0]), 0)
    draw = ImageDraw.Draw(mask)
    draw.rectangle((left, upper + ry, right - 1, lower - ry), fill=1)
    draw.ellipse((left, upper, right - 1, upper + 2 * ry), fill=1)
    draw.ellipse((left, lower - 2 * ry, right - 1, lower - 1), fill=1)
    return np.asarray(mask, dtype=bool)


def cylinder_svg(part_id: str, cylinder: Cylinder, scale: Any) -> str:
    """The cylinder as one ``<g>`` in canvas units: its body (the sides and
    the bottom's front half), then its top ellipse."""
    c, n = cylinder, svg_number
    left, right = (c.cx - c.rx) * scale.x, (c.cx + c.rx) * scale.x
    rx, ry = c.rx * scale.x, c.ry * scale.y
    top, bottom = c.top * scale.y, c.bottom * scale.y
    stroke = stroke_attrs(c.stroke, c.stroke_width, scale)
    body = (f"M {n(left)} {n(top)} L {n(left)} {n(bottom)} "
            f"A {n(rx)} {n(ry)} 0 0 0 {n(right)} {n(bottom)} L {n(right)} {n(top)} Z")  # fmt: skip
    return (
        f'<g id="{part_id}">'
        f'<path id="{part_id}-body" d="{body}" fill="{c.body_fill}"{stroke}/>'
        f'<ellipse id="{part_id}-top" cx="{n(c.cx * scale.x)}" cy="{n(top)}" rx="{n(rx)}" '
        f'ry="{n(ry)}" fill="{c.top_fill}"{stroke}/>'
        "</g>"
    )


def draw(image: Any, spec: Any, scale: Any) -> tuple[str, dict[str, Any]]:
    """The cylinder ``spec`` (:class:`~figo.vector.parts.PartSpec`) asks for, and what was measured."""
    cylinder = measure_cylinder(image, spec.region)
    return cylinder_svg(spec.id, cylinder, scale), {
        "top": cylinder.top_fill,
        "body": cylinder.body_fill,
        "outline": f"{cylinder.stroke} {cylinder.stroke_width:g}px"
        if cylinder.stroke
        else None,
        "fit": cylinder.score,
    }
