"""Parts: things a figure draws that are made of flat shapes and that the
blueprint's pixels can measure, redrawn as editable SVG instead of cropped.

- :mod:`.grid`: rows and columns of boxes (token rows, matrices, heatmaps,
  color bars, legend swatches);
- :mod:`.stack`: layers stacked with an offset, flat sheets or a block cut
  into slices;
- :mod:`.cylinder`: a cylinder seen from a little above (a database).

The agent says what a part is and counts it (rows and columns, layers); the
module of its kind measures the rest from the blueprint and writes it as one
SVG group in canvas units (its ``draw``). :func:`draw_part` serves both the
compiler (``parts`` in ``layout.json``) and the ``trace_part`` tool
(:mod:`.tools`).
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import Any

from figo.canvas.geometry import BBox

KINDS = ("grid", "stack", "cylinder")


@dataclass(frozen=True)
class PartSpec:
    """What the agent says about a part, in blueprint pixels."""

    id: str
    kind: str
    region: BBox
    rows: int | None = None
    cols: int | None = None
    layers: int | None = None
    style: str | None = None

    def problem(self) -> str | None:
        """What the kind needs and this spec lacks, or ``None``."""
        if self.kind not in KINDS:
            return f"{self.id}: kind is one of {', '.join(KINDS)}, not {self.kind!r}"
        if self.kind == "grid" and not (self.rows and self.cols):
            return f"{self.id}: a grid needs rows and cols, as you count them"
        if self.kind == "stack" and not (self.layers and self.style):
            return f"{self.id}: a stack needs layers (as you count them) and style"
        return None


def draw_part(image: Any, spec: PartSpec, scale: Any) -> tuple[str, dict[str, Any]]:
    """The part measured from ``image`` (the blueprint, a Pillow image) as an
    SVG group in canvas units (``scale``: ``figure.layout.Scale``), and what
    was measured, for the agent.

    Raises:
        ValueError: If the spec is incomplete or the region cannot be measured.
    """
    if problem := spec.problem():
        raise ValueError(problem)
    return import_module(f"{__name__}.{spec.kind}").draw(image, spec, scale)
