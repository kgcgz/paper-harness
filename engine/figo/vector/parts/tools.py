"""``trace_part``: draw a part of the blueprint as vectors into figure.svg,
for one the layout missed or one to redraw (:func:`~figo.vector.parts.draw_part`)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from figo.canvas.geometry import BBox
from figo.canvas.svg import iter_elements
from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.images import open_rgb
from figo.vector.layout_tools import layout_scale
from figo.vector.object_tools import ObjectTools, parse_fragment
from figo.vector.parts import PartSpec, draw_part

if TYPE_CHECKING:
    from figo.vector.toolkit import FigureToolkit

#: A part's id: ``part-`` plus lowercase words.
PART_ID = re.compile(r"part-[a-z0-9][a-z0-9-]*")


class PartTools:
    """``trace_part``, bound to a figure toolkit whose pack has a blueprint."""

    def __init__(self, toolkit: FigureToolkit) -> None:
        self._toolkit = toolkit
        self._ops = ObjectTools(toolkit)

    @tool
    def trace_part(
        self,
        id: str,
        kind: str,
        region: list[float],
        into: str,
        rows: int | None = None,
        cols: int | None = None,
        layers: int | None = None,
        style: str | None = None,
    ) -> ToolResult:
        """Draw a part of the blueprint made of flat shapes as editable vectors, measured from its pixels: a grid (token rows, matrices, heatmaps, color bars, legend swatches), a stack (flat sheets, or a block cut into slices), or a cylinder (a database). Count it yourself (zoom in with compare_region); the tool measures where each cell or layer sits, fills, outlines, corners, and depth. It is written into an element of figure.svg as one group; drawing the same id again replaces it. Prefer it to cropping such a part.

        Args:
            id: The part's id, `part-` plus lowercase words, e.g. part-tokens.
            kind: grid, stack, or cylinder.
            region: [x, y, w, h] of the whole part in blueprint pixels, outline included.
            into: Id of the element it belongs to (a node, group, or extra).
            rows: grid: rows of cells.
            cols: grid: columns of cells.
            layers: stack: how many layers.
            style: stack: sheets (flat layers, each shifted from the one behind) or slices (a block cut into slices, seen at an angle).
        """
        if not PART_ID.fullmatch(id):
            return tool_error(
                "invalid_id", f"{id!r}: the id is part- plus lowercase words"
            )
        if len(region) != 4:
            return tool_error("invalid_part", "region is [x, y, w, h]")
        spec = PartSpec(id, kind, BBox.from_list(region), rows, cols, layers, style)
        image = open_rgb(self._toolkit.pack.blueprint_path.read_bytes())
        scale = layout_scale(self._toolkit, image.size)
        try:
            svg, measured = draw_part(image, spec, scale)
        except ValueError as exc:
            return tool_error("invalid_part", str(exc))
        root = self._ops.load()
        target = next((e for e in iter_elements(root) if e.get("id") == into), None)
        if target is None:
            return tool_error("unknown_id", f"no element with id {into!r}")
        parents = {child: parent for parent in iter_elements(root) for child in parent}
        for element in [e for e in parents if e.get("id") == id]:
            parents[element].remove(element)
        target.append(parse_fragment(root, svg))
        self._ops.save(root)
        return ToolResult(data={"placed": id, "kind": kind, "into": into, **measured})
