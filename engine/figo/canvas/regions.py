"""Where the rendered figure looks unlike its blueprint, region by region.

The fidelity warnings compare object boxes with the frozen layout, which
misses what the layout never named: a scatter plot redrawn as a blank box, a
module dropped, a duplicate added. This compares the pictures instead, on a
coarse grid (a cell is about 2% of the width), and asks two questions per
cell, each with one cell of slack for things moved a little:

* is something drawn here (lines, text, pictures: edges in the image) in one
  picture but nowhere near in the other?
* is the color here unlike any color near it in the other?

Exact strokes are not compared: the fonts differ and the blueprint has
texture, so per-pixel differences would flag everything. Neighboring cells
that disagree merge into regions, the largest first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from figo.canvas.geometry import BBox
from figo.utils.images import open_rgb

#: Width of the grid, in cells; the height follows the blueprint's shape.
CELLS = 48
#: Pixels per cell side in the shrunk images.
CELL = 8
#: Gradient magnitude (gray levels per pixel, Sobel) of a drawn edge.
EDGE = 80.0
#: Share of a cell's pixels on edges above which something is drawn there.
DRAWN = 0.12
#: RGB distance (0-1) from every nearby cell of the other picture above which
#: a cell's color differs: a white box where the blueprint has a purple one.
COLOR = 0.3
#: Cells a region needs: smaller ones are noise.
MIN_CELLS = 3

DESCRIPTIONS = {
    "missing": "the blueprint draws something here that the figure lacks",
    "added": "the figure draws something here that the blueprint does not",
    "color": "the colors here differ from the blueprint's",
}


@dataclass(frozen=True)
class Difference:
    """A region where the figure differs from the blueprint."""

    kind: str
    #: In blueprint pixels and in canvas units.
    blueprint: BBox
    canvas: BBox

    def describe(self) -> str:
        box = [round(v) for v in self.blueprint.to_list()]
        return f"blueprint {box}: {DESCRIPTIONS[self.kind]}"


@dataclass(frozen=True)
class Comparison:
    """Every region where the figure differs from the blueprint, the largest
    first, and the share of the grid those regions cover (the residual)."""

    regions: list[Difference]
    share: float


def differences(
    blueprint: bytes, render: bytes, canvas: tuple[float, float], *, limit: int = 3
) -> list[Difference]:
    """The ``limit`` largest regions where ``render`` differs from ``blueprint``."""
    return compare(blueprint, render, canvas).regions[:limit]


def compare(blueprint: bytes, render: bytes, canvas: tuple[float, float]) -> Comparison:
    """Where ``render`` differs from ``blueprint``, and how much of it does.

    The share counts only cells in regions of at least :data:`MIN_CELLS`, the
    same regions that are listed, so it falls exactly as listed regions are fixed.
    """
    import cv2
    import numpy as np

    source = np.asarray(open_rgb(blueprint), dtype=np.float32)
    height, width = source.shape[:2]
    rows = max(1, round(CELLS * height / width))
    size = (CELLS * CELL, rows * CELL)
    # INTER_AREA averages pixels, so both pictures shrink the same way.
    a = cv2.resize(source, size, interpolation=cv2.INTER_AREA)
    b = cv2.resize(
        np.asarray(open_rgb(render), dtype=np.float32),
        size,
        interpolation=cv2.INTER_AREA,
    )
    near = np.ones((3, 3), np.uint8)
    drawn_a = (_cells(_edges(a), rows) > DRAWN).astype(np.uint8)
    drawn_b = (_cells(_edges(b), rows) > DRAWN).astype(np.uint8)
    kinds = {
        "missing": drawn_a & (1 - cv2.dilate(drawn_b, near)),
        "added": drawn_b & (1 - cv2.dilate(drawn_a, near)),
        "color": (_color_distance(_cells(a, rows), _cells(b, rows)) > COLOR).astype(
            np.uint8
        ),
    }
    flagged = kinds["missing"] | kinds["added"] | kinds["color"]
    count, labels, stats, _ = cv2.connectedComponentsWithStats(flagged, connectivity=8)
    to_x, to_y = width / CELLS, height / rows
    found = []
    for index in range(1, count):
        x, y, w, h, cells = stats[index]
        if cells < MIN_CELLS:
            continue
        region = labels == index
        # The region is what most of its cells say.
        kind = max(kinds, key=lambda name: int(kinds[name][region].sum()))
        box = BBox(x * to_x, y * to_y, w * to_x, h * to_y)
        sx, sy = canvas[0] / width, canvas[1] / height
        placed = BBox(box.x * sx, box.y * sy, box.w * sx, box.h * sy)
        found.append((int(cells), Difference(kind, box, placed)))
    found.sort(key=lambda item: -item[0])
    share = sum(cells for cells, _ in found) / flagged.size
    return Comparison([difference for _, difference in found], share)


def _edges(image: Any) -> Any:
    """1 where the image has a drawn edge, else 0."""
    import cv2
    import numpy as np

    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    gx, gy = cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    return (np.hypot(gx, gy) > EDGE).astype(np.float32)


def _cells(values: Any, rows: int) -> Any:
    """The mean of ``values`` over each grid cell, as a (rows, CELLS[, c]) array."""
    shape = (rows, CELL, CELLS, CELL, *values.shape[2:])
    return values.reshape(shape).mean(axis=(1, 3))


def _color_distance(a: Any, b: Any) -> Any:
    """Per cell of ``a``, the RGB distance (0-1) to the closest of the nine
    cells around it in ``b``."""
    import numpy as np

    padded = np.pad(b, ((1, 1), (1, 1), (0, 0)), mode="edge")
    rows, cols = a.shape[:2]
    closest = np.full((rows, cols), np.inf)
    for dy in range(3):
        for dx in range(3):
            shifted = padded[dy : dy + rows, dx : dx + cols]
            closest = np.minimum(closest, np.linalg.norm(a - shifted, axis=2) / 255)
    return closest
