"""Checking a draw.io export against the figure it came from (``docs/drawio.md``).

The export is drawn by draw.io's own viewer (``viewer-static.min.js``, the
script diagrams.net embeds diagrams with; :mod:`figo.vector.drawio.engine`)
in the same Chromium that renders the figure, and the two pictures are
compared region by region (:func:`figo.canvas.regions.differences`): what
the figure draws and the export lacks, what the export adds, and where the
colors differ; each typeset formula must also land where the figure's is. The
findings are warnings for the report; the gate judges the SVG alone.
"""

from __future__ import annotations

import math

from figo.canvas.geometry import BBox
from figo.canvas.regions import differences
from figo.canvas.render import Renderer
from figo.vector.drawio.engine import formula_boxes, render

#: What each kind of region means here (the figure is the reference).
MEANINGS = {
    "missing": "the figure draws something here that the draw.io export lacks",
    "added": "the draw.io export draws something here that the figure does not",
    "color": "the draw.io export's colors here differ from the figure's",
}


#: How far a typeset formula may stray from the figure's: its center by this
#: share of the figure formula's height, its height by this share of itself.
#: MathJax and XeLaTeX set the same formula a little differently.
FORMULA_SLACK = 0.5


def check(
    renderer: Renderer, drawio: str, figure_png: bytes, size: tuple[float, float]
) -> list[str]:
    """Warnings where the export looks unlike the figure; empty if alike.

    The pictures are compared region by region, which is too blunt for a
    formula; so each formula draw.io's MathJax typesets must also land about
    where, and as large as, the figure's (its cell's box).

    Args:
        figure_png: The figure's render, at any scale.
        size: The canvas, in units (= the export's px).
    """
    try:
        drawn = render(renderer, drawio, size)
    except ValueError as exc:
        return [f"The draw.io export was not checked: {exc}"]
    if drawn is None:
        return [
            "The draw.io export was not checked: its viewer did not finish drawing it."
        ]
    picture, typeset = drawn
    found = [
        f"canvas {[round(v) for v in d.canvas.to_list()]}: {MEANINGS[d.kind]}"
        for d in differences(figure_png, picture, size)
    ]
    # Each formula against the typeset box nearest it: the viewer puts
    # formulas in the page in no order of the cells'.
    formulas = formula_boxes(drawio)
    boxes = [BBox(*got) for got in typeset]
    for want in formulas:
        box = min(boxes, default=None,
                  key=lambda b: math.dist((b.cx, b.cy), (want.cx, want.cy)))  # fmt: skip
        if box is None:
            found.append(f"canvas {[round(v) for v in want.to_list()]}: draw.io did "
                         "not typeset the formula here")  # fmt: skip
            continue
        off = math.dist((box.cx, box.cy), (want.cx, want.cy))
        if off > FORMULA_SLACK * want.h or abs(box.h - want.h) > FORMULA_SLACK * want.h:
            found.append(
                f"canvas {[round(v) for v in want.to_list()]}: draw.io typesets the "
                f"formula here {round(off)} units off and {box.h / want.h:.1f}x as tall"
            )
    return found
