"""A grid: rows and columns of boxes (token rows, matrices, heatmaps, color
bars, legend swatches), redrawn as one ``<rect>`` per cell.

The agent counts the rows and columns; the pixels say the rest:

- **where each cell sits** (:func:`cell_spans`): image models space cells
  unevenly, so the boundaries are found, not assumed even;
- **fill**: the median color of the cell's middle;
- **outline**: walking inward from the cell's edge, the rings of pixels unlike
  the fill; its color the ring farthest from fill and background, its width
  the rings at least half as far (the line's width at half strength, which
  antialiasing does not widen). Touching cells share their lines, read
  across the boundaries instead;
- **corner radius**: how far the background reaches along each corner's
  diagonal (a circle of radius r leaves r(1 - 1/sqrt 2) of it).

A grid's cells share one style: one outline, the median of theirs, or none.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from figo.canvas.colors import hex_color, rgb_color
from figo.canvas.geometry import BBox
from figo.canvas.svg import svg_number
from figo.vector.parts.common import DIFFERENT, Region, stroke_attrs

#: The outline is looked for this deep into a cell, at most, in pixels.
MAX_DEPTH = 8
#: Share of a side the outline is sampled on, around its middle (the corners
#: are rounded or shared).
SIDE = 0.6
#: Narrowest cell measured, in pixels.
MIN_CELL = 4
#: A line between cells is a gap when its median color is this close to the
#: background's: a gap a pixel wide is half blended into the cells beside it,
#: while cells are far from it (100 or more on a white page).
PLAIN = 36.0
#: A line along the region's edge is margin when its median color is this
#: close to the background's: the background itself, so that a pale cell at
#: the edge is kept.
MARGIN = 12.0

Span = tuple[int, int]


@dataclass(frozen=True)
class Cell:
    """One measured cell, in blueprint pixels."""

    #: The cell's outer edge (the outline's outer side, else the fill's).
    box: BBox
    fill: str
    stroke: str | None
    stroke_width: float
    radius: float


def measure_grid(image: Any, box: BBox, rows: int, cols: int) -> list[list[Cell]]:
    """The cells of the ``rows`` x ``cols`` grid in ``box`` of ``image`` (a
    Pillow image), row by row.

    Raises:
        ValueError: If a cell comes out narrower than :data:`MIN_CELL` pixels.
    """
    region = _tightened(Region.read(image, box))
    xs, ys, gapped = cell_spans(region, rows, cols)
    if (narrow := min(b - a for a, b in xs + ys)) < MIN_CELL:
        raise ValueError(f"a cell {narrow} px across: check the region, rows, and cols")
    cells = [
        [_cell(region, BBox(x0, y0, x1 - x0, y1 - y0), gapped) for x0, x1 in xs]
        for y0, y1 in ys
    ]
    color, width = (
        _shared_outline(cells) if gapped else _shared_lines(region, cells)
    ) or (None, 0.0)
    return [
        [
            replace(
                c,
                box=BBox(region.x + c.box.x, region.y + c.box.y, c.box.w, c.box.h),
                stroke=color,
                stroke_width=width,
            )
            for c in row
        ]
        for row in cells
    ]


def cell_spans(
    region: Region, rows: int, cols: int
) -> tuple[list[Span], list[Span], bool]:
    """Where the cells start and end across and down ``region`` (in its
    pixels), and whether gaps part them.

    Along an axis with several cells: if plain lines (:data:`PLAIN`) form at
    least ``count - 1`` runs inside the region, the widest are the gaps,
    however narrow; otherwise the cells touch, and the boundaries are where
    the color jumps along most lines.
    """
    import numpy as np

    distance = region.distance()

    def jumps(axis: int) -> Any:
        # Share of lines whose color jumps at each position (0 at the first).
        jump = np.zeros(region.pixels.shape[1 - axis])
        jump[1:] = (
            np.linalg.norm(np.diff(region.pixels, axis=1 - axis), axis=2) > DIFFERENT
        ).mean(axis=axis)
        return jump

    xs, gapped_x = _axis(np.median(distance, axis=0), jumps(0), cols)
    ys, gapped_y = _axis(np.median(distance, axis=1), jumps(1), rows)
    return xs, ys, gapped_x or gapped_y


def _axis(distance: Any, jump: Any, count: int) -> tuple[list[Span], bool]:
    """The cells' spans along one axis, from each line's median distance to
    the background and the share of lines whose color jumps there."""
    length = len(distance)
    if count == 1:
        return [(0, length)], False
    if len(gaps := _plain_runs(distance)) >= count - 1:
        widest = sorted(sorted(gaps, key=lambda g: g[0] - g[1])[: count - 1])
        edges = [0, *(v for gap in widest for v in gap), length]
        return [(edges[k], edges[k + 1]) for k in range(0, len(edges), 2)], True
    edges = [0, *_boundaries(jump, count), length]
    return [(edges[k], edges[k + 1]) for k in range(count)], False


def _plain_runs(distance: Any) -> list[Span]:
    """Runs of plain lines inside an axis; runs at its ends are margin."""
    runs, start = [], None
    for i, plain in enumerate([*(distance <= PLAIN), False]):
        if plain and start is None:
            start = i
        elif not plain and start is not None:
            if start > 0 and i < len(distance):
                runs.append((start, i))
            start = None
    return runs


def _boundaries(jump: Any, count: int) -> list[int]:
    """The ``count - 1`` positions where the color jumps along most lines, at
    least half a cell apart, each moved to the middle of its line (a line
    shows a jump on either side)."""
    import numpy as np

    length, apart = len(jump), len(jump) / count / 2
    picked: list[int] = []
    for i in np.argsort(-jump):
        if len(picked) == count - 1:
            break
        if apart <= i <= length - apart and all(abs(i - j) >= apart for j in picked):
            picked.append(int(i))
    middles = []
    for i in picked:
        near = [j for j in range(max(1, i - MAX_DEPTH), min(length, i + MAX_DEPTH + 1))
                if jump[j] >= jump[i] / 2]  # fmt: skip
        middles.append(round((min(near) + max(near)) / 2))
    return sorted(middles)


def _tightened(region: Region) -> Region:
    """``region`` without margin lines (:data:`MARGIN`) along its edges: the
    grid's own extent, however loosely the agent boxed it."""
    import numpy as np

    distance = region.distance()
    cols = np.nonzero(np.median(distance, axis=0) > MARGIN)[0]
    rows = np.nonzero(np.median(distance, axis=1) > MARGIN)[0]
    if not len(cols) or not len(rows):
        return region
    return region.crop(int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1)


def _cell(region: Region, box: BBox, gapped: bool) -> Cell:
    """One cell boxed at ``box`` (in the region's pixels): fill, outline, and,
    for a cell apart from the others, its corner radius."""
    import numpy as np

    pixels, background = region.pixels, region.background
    x0, y0, x1, y1 = _ints(box)
    w, h = x1 - x0, y1 - y0
    middle = pixels[y0 + h * 3 // 10 : y1 - h * 3 // 10 or y0 + 1,
                    x0 + w * 3 // 10 : x1 - w * 3 // 10 or x0 + 1]  # fmt: skip
    fill = np.median(middle.reshape(-1, 3), axis=0)
    rings = [_ring(pixels, box.inset(d)) for d in range(min(MAX_DEPTH, w // 3, h // 3))]
    # A cell boxed a little wide starts with background.
    start = 0
    while (
        gapped and start < len(rings)
        and _near(rings[start], background) and not _near(rings[start], fill)
    ):  # fmt: skip
        start += 1
    outline = []
    for color in rings[start:]:
        if _near(color, fill):
            break
        outline.append(color)
    stroke, width = None, 0.0
    if outline:
        far = [min(_distance(c, fill), _distance(c, background)) for c in outline]
        stroke = hex_color(outline[int(np.argmax(far))])
        width = float(sum(f >= max(far) / 2 for f in far))
    edge = box.inset(start)
    radius = _radius(pixels, edge, background) if gapped else 0.0
    return Cell(edge, hex_color(fill), stroke, width, radius)


def _shared_outline(cells: list[list[Cell]]) -> tuple[str, float] | None:
    """Apart cells' common outline, when most cells show one: the median of
    their colors and widths (each cell reads its own slightly differently)."""
    import numpy as np

    outlined = [(c.stroke, c.stroke_width) for row in cells for c in row if c.stroke]
    if len(outlined) * 2 <= sum(len(row) for row in cells):
        return None
    colors = np.array([rgb_color(stroke) for stroke, _ in outlined])
    return hex_color(np.median(colors, axis=0)), float(
        np.median([width for _, width in outlined])
    )


def _shared_lines(region: Region, cells: list[list[Cell]]) -> tuple[str, float] | None:
    """The lines between touching cells: across each inner boundary, the
    pixel farthest from both neighbors' fills is the line's, and the pixels
    at least half as far its width. ``None`` when a boundary shows none."""
    import numpy as np

    pixels, reach = region.pixels, MAX_DEPTH // 2
    picked, widths, boundaries = [], [], 0

    def across(strip: Any, a: str, b: str) -> None:
        fills = np.array([rgb_color(a), rgb_color(b)], dtype=np.float32)
        far = np.linalg.norm(strip[:, None, :] - fills[None], axis=2).min(axis=1)
        if far.max() > DIFFERENT:
            picked.append(strip[int(far.argmax())])
            widths.append(int((far >= far.max() / 2).sum()))

    for row in cells:
        for left, right in pairwise(row):
            boundaries += 1
            x = round(right.box.x)
            for y in _middle(left.box.y, left.box.h):
                across(pixels[y, x - reach : x + reach + 1], left.fill, right.fill)
    for upper, lower in pairwise(cells):
        for above, below in zip(upper, lower, strict=True):
            boundaries += 1
            y = round(below.box.y)
            for x in _middle(above.box.x, above.box.w):
                across(pixels[y - reach : y + reach + 1, x], above.fill, below.fill)
    if len(picked) < max(1, boundaries):
        return None
    return hex_color(np.median(picked, axis=0)), float(np.median(widths))


def _middle(start: float, size: float) -> range:
    """Every third position across the middle two fifths of a span."""
    return range(round(start + 0.3 * size), round(start + 0.7 * size), 3)


def _ring(pixels: Any, box: BBox) -> Any:
    """The median color of the one-pixel ring on ``box``'s edge, sampled on
    the middle of each side."""
    import numpy as np

    x0, y0, x1, y1 = _ints(box)
    x1, y1 = min(pixels.shape[1], x1) - 1, min(pixels.shape[0], y1) - 1
    cut_x, cut_y = int((x1 - x0) * (1 - SIDE) / 2), int((y1 - y0) * (1 - SIDE) / 2)
    sides = [
        pixels[y0, x0 + cut_x : x1 - cut_x + 1],
        pixels[y1, x0 + cut_x : x1 - cut_x + 1],
        pixels[y0 + cut_y : y1 - cut_y + 1, x0],
        pixels[y0 + cut_y : y1 - cut_y + 1, x1],
    ]
    return np.median(np.concatenate([s.reshape(-1, 3) for s in sides]), axis=0)


def _radius(pixels: Any, box: BBox, background: Any) -> float:
    """The corner radius from the background along each corner's diagonal;
    the median corner, against a stray pixel."""
    x0, y0, x1, y1 = _ints(box)
    limit = min(x1 - x0, y1 - y0) // 2
    steps = []
    for (cx, cy), (dx, dy) in [
        ((x0, y0), (1, 1)), ((x1 - 1, y0), (-1, 1)),
        ((x0, y1 - 1), (1, -1)), ((x1 - 1, y1 - 1), (-1, -1)),
    ]:  # fmt: skip
        k = 0
        while k < limit and _near(pixels[cy + k * dy, cx + k * dx], background):
            k += 1
        steps.append(k)
    steps.sort()
    return round((steps[1] + steps[2]) / 2 / (1 - 1 / math.sqrt(2)), 1)


def _distance(a: Any, b: Any) -> float:
    import numpy as np

    return float(
        np.linalg.norm(np.asarray(a, dtype=float) - np.asarray(b, dtype=float))
    )


def _near(a: Any, b: Any) -> bool:
    return _distance(a, b) <= DIFFERENT


def _ints(box: BBox) -> tuple[int, int, int, int]:
    return round(box.x), round(box.y), round(box.x2), round(box.y2)


def grid_svg(part_id: str, cells: list[list[Cell]], scale: Any) -> str:
    """The grid as one ``<g>`` of ``<rect>``s in canvas units (``scale``:
    ``figure.layout.Scale``). A stroke is centered on its rect's geometry,
    so the geometry sits half a line inside the cell's outer edge."""
    rects = []
    for r, row in enumerate(cells, 1):
        for c, cell in enumerate(row, 1):
            line = cell.stroke_width * scale.mean
            placed = scale.box(cell.box).inset(line / 2)
            radius = cell.radius * scale.mean - line / 2
            corner = f' rx="{svg_number(radius)}"' if radius >= 0.5 else ""
            rects.append(
                f'<rect id="{part_id}-r{r}c{c}" x="{svg_number(placed.x)}" '
                f'y="{svg_number(placed.y)}" width="{svg_number(placed.w)}" '
                f'height="{svg_number(placed.h)}"{corner} fill="{cell.fill}"'
                f"{stroke_attrs(cell.stroke, cell.stroke_width, scale)}/>"
            )
    return f'<g id="{part_id}">{"".join(rects)}</g>'


def draw(image: Any, spec: Any, scale: Any) -> tuple[str, dict[str, Any]]:
    """The grid ``spec`` (:class:`~figo.vector.parts.PartSpec`) asks for, and what was measured."""
    cells = measure_grid(image, spec.region, spec.rows, spec.cols)
    first = cells[0][0]
    return grid_svg(spec.id, cells, scale), {
        "cells": spec.rows * spec.cols,
        "outline": f"{first.stroke} {first.stroke_width:g}px" if first.stroke else None,
        "fills": sorted({c.fill for row in cells for c in row}),
    }
