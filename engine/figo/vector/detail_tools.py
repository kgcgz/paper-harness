"""Tools that look at one region closely: the blueprint and the figure zoomed
side by side, and what the blueprint's pixels measure there.

Whole-figure views are scaled down, and in them a model cannot tell a 2-unit
line from a 3-unit one, an arrowhead's size, a corner's radius, or one font
size from the next. Zooming in on a region does better than looking harder:

- ``compare_region`` crops the same region of the blueprint and of the latest
  render, enlarges both to one size, and draws the same grid on both, labeled
  in canvas units, with the objects of the scene in the region listed;
- ``measure_region`` reads the region's pixels with the compiler's own
  measurements (:class:`~figo.canvas.measure.Pixels`): its colors and their
  shares, the frame it boxes, the size of its text, and the line along a
  route, all converted to canvas units, ready to write into the SVG.

Regions are blueprint pixels ``[x, y, w, h]``, as in ``read_blueprint`` and
the region findings; results are canvas units, as in the SVG.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from figo.canvas.colors import rgb_color
from figo.canvas.diff import change_map
from figo.canvas.geometry import BBox
from figo.canvas.measure import Pixels, colors
from figo.canvas.text_metrics import CAP_EM
from figo.canvas.zoom import view as zoom_view
from figo.fonts.faces import DEFAULT_FACE, TEXT_FACES
from figo.ocr import load_ocr
from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.images import encode_png, open_rgb
from figo.vector.compile import font_size
from figo.vector.layout import Scale, load_layout
from figo.vector.layout_tools import layout_scale

if TYPE_CHECKING:
    from PIL import Image

    from figo.vector.toolkit import FigureToolkit

#: Objects ``compare_region`` lists; a region holding more is too large to
#: compare in detail.
MAX_OBJECTS = 40


class DetailTools:
    """``compare_region`` and ``measure_region``, bound to a figure toolkit
    whose pack has a blueprint. ``pixels`` gives the blueprint's pixels,
    shared with the layout tools."""

    def __init__(self, toolkit: FigureToolkit, pixels: Callable[[], Pixels]) -> None:
        self._toolkit = toolkit
        self._pixels = pixels

    def _region(self, values: list[float]) -> BBox | str:
        """``values`` as a box inside the blueprint, or why it is not one."""
        pixels = self._pixels()
        if len(values) != 4:
            return "region is [x, y, w, h] in blueprint pixels"
        area = BBox.from_list(values)
        x0, y0 = max(0.0, area.x), max(0.0, area.y)
        x1, y1 = min(float(pixels.width), area.x2), min(float(pixels.height), area.y2)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return f"the region {values} has no area inside the blueprint ({pixels.width} x {pixels.height})"
        return BBox(x0, y0, x1 - x0, y1 - y0)

    def _scale(self) -> Scale:
        return layout_scale(self._toolkit, self._pixels().size)

    @tool(readonly=True)
    def compare_region(self, region: list[float]) -> ToolResult:
        """Zoom into one region: the blueprint (left or top) and the latest render (right or bottom), enlarged to one size, with the same grid on both labeled in canvas units, and the objects in the region listed. Use it to compare details the full view blurs: line widths, arrowheads, corners, text size, small offsets.

        Args:
            region: [x, y, w, h] in blueprint pixels.
        """
        toolkit = self._toolkit
        area = self._region(region)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        latest = toolkit.history.latest()
        if latest is None or "render.png" not in latest.files:
            return tool_error("no_render", "no render yet; call render")
        scale = self._scale()
        canvas_area = scale.box(area)
        render = open_rgb(toolkit.history.read_bytes(latest.index, "render.png"))
        # The render is the canvas at the toolkit's device scale.
        per_unit = render.width / (scale.x * self._pixels().width)
        original = self._pixels().crop_png(area)
        figure = _png(render.crop(_pixel_box(canvas_area, per_unit)))
        image = zoom_view(
            [(original, "original"), (figure, "figure")], canvas_area, per_unit
        )
        scene = toolkit.scene_at(latest.index)
        objects = [
            obj.to_dict()
            for obj in (scene.objects.values() if scene else ())
            if obj.bbox and obj.bbox.intersection_area(canvas_area) > 0
        ]
        data: dict[str, Any] = {
            "revision": latest.index,
            "region": area.to_list(),
            "canvas_region": canvas_area.to_list(),
            "objects": objects[:MAX_OBJECTS],
        }
        if len(objects) > MAX_OBJECTS:
            data["more_objects"] = len(objects) - MAX_OBJECTS
        if toolkit.pack.source_sha256() != latest.source_sha256:
            data["stale"] = "the source changed after this revision; call render"
        return ToolResult(data=data, images=[image])

    @tool(readonly=True)
    def diff_region(self, region: list[float]) -> ToolResult:
        """Show where the latest render differs from the blueprint in one region: the pixels that differ tinted red, the rest pale, and the share that differs. Use it to find what the figure misses or moved; compare_region shows the same region side by side.

        Args:
            region: [x, y, w, h] in blueprint pixels.
        """
        toolkit = self._toolkit
        area = self._region(region)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        latest = toolkit.history.latest()
        if latest is None or "render.png" not in latest.files:
            return tool_error("no_render", "no render yet; call render")
        scale = self._scale()
        canvas_area = scale.box(area)
        render = open_rgb(toolkit.history.read_bytes(latest.index, "render.png"))
        per_unit = render.width / (scale.x * self._pixels().width)
        figure = render.crop(_pixel_box(canvas_area, per_unit))
        # Both are crops of the same region, at their own resolutions.
        image, share = change_map(self._pixels().crop_png(area), _png(figure))
        return ToolResult(
            data={
                "revision": latest.index,
                "region": area.to_list(),
                "canvas_region": canvas_area.to_list(),
                "changed": share,
            },
            images=[image],
        )

    @tool(readonly=True)
    def measure_region(
        self, region: list[float], route: list[list[float]] | None = None
    ) -> ToolResult:
        """Measure one region of the blueprint from its pixels, in canvas units: its main colors and their shares; the frame it boxes (fill, outline color and width, corner radius, dash); the text in it (font size in the figure's face, cap height, weight, color); and, given a route, the line drawn along it (color, width, dash, arrowhead length and width). Write these numbers into the SVG instead of judging them by eye.

        Args:
            region: [x, y, w, h] in blueprint pixels; box a frame tightly to measure it.
            route: Points [[x, y], ...] in blueprint pixels along a drawn line, ending at its tip, to measure that line.
        """
        area = self._region(region)
        if isinstance(area, str):
            return tool_error("bad_region", area)
        if route is not None and (len(route) < 2 or any(len(p) != 2 for p in route)):
            return tool_error("bad_route", "route is two or more points [x, y]")
        pixels, scale = self._pixels(), self._scale()
        # Lengths in canvas units, to one decimal as figo writes SVG numbers.
        unit = scale.mean
        frame = pixels.frame(area, shape="rounded")
        data: dict[str, Any] = {
            "region": area.to_list(),
            "canvas_region": scale.box(area).to_list(),
            "colors": colors(pixels.region(area)),
            "frame": {
                "box": scale.box(frame.box).to_list(),
                "fill": frame.fill,
                "stroke": frame.stroke,
                "stroke_width": round(frame.stroke_width * unit, 1),
                "radius": round(frame.radius * unit, 1),
                "dash": [round(v * unit, 1) for v in frame.dash]
                if frame.dash
                else None,
            },
            "text": self._text(area, frame.fill, scale),
        }
        if route is not None:
            line = pixels.line([(float(x), float(y)) for x, y in route])
            data["line"] = (
                {
                    "color": line.color,
                    "width": round(line.width * unit, 1),
                    "dash": [round(v * unit, 1) for v in line.dash]
                    if line.dash
                    else None,
                    "head": [round(v * unit, 1) for v in line.head]
                    if line.head
                    else None,
                }
                if line
                else "no line found along the route"
            )
        return ToolResult(data=data)

    def _text(self, area: BBox, behind: str, scale: Scale) -> dict[str, Any] | None:
        """The size, weight, and color of the OCR lines centered in ``area``."""
        pack, pixels = self._toolkit.pack, self._pixels()
        ocr = load_ocr(pack.blueprint_ocr_path)
        lines = [line for line in ocr if area.covers(line.box.cx, line.box.cy)]
        if not lines:
            return None
        # Sizes read off a word's width depend on how wide the blueprint's
        # font runs; the compiler calibrates the same way.
        pixels.calibrate(ocr)
        style = pixels.text(lines, behind=rgb_color(behind))
        if not style.size:
            return None
        face = (
            load_layout(pack.layout_path).font if pack.layout_frozen else DEFAULT_FACE
        )
        return {
            "lines": style.lines,
            "font_size": font_size(style.size, scale, TEXT_FACES[face]),
            "face": face,
            # Measured sizes are in the blueprint's sans-serif, whose capitals
            # are CAP_EM of the size.
            "cap_height": round(style.size * scale.mean * CAP_EM, 1),
            "bold": style.bold,
            "color": style.color,
        }


def _pixel_box(area: BBox, per_unit: float) -> tuple[int, int, int, int]:
    """``area`` in canvas units as a crop box of a render ``per_unit`` pixels a unit."""
    return (
        round(area.x * per_unit),
        round(area.y * per_unit),
        max(round(area.x2 * per_unit), round(area.x * per_unit) + 1),
        max(round(area.y2 * per_unit), round(area.y * per_unit) + 1),
    )


def _png(image: Image.Image) -> bytes:
    return encode_png(image)
