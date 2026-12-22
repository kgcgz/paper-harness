"""Tools of the reconstruction's first step: read the blueprint, write and submit the layout.

The agent studies ``blueprint/blueprint.png`` (``read_blueprint`` zooms into a
region and lists the OCR lines in it), writes ``layout.json``, checks it
drawn over the blueprint (``preview_layout``), and submits it
(``submit_layout``). Submitting validates the layout, freezes the file, measures the styles, and compiles the first ``figure.svg``;
from then on the agent refines that source.
"""

from __future__ import annotations

import base64
import xml.etree.ElementTree as ET
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from figo.canvas.checks import run_checks
from figo.canvas.geometry import BBox
from figo.canvas.measure import Pixels
from figo.canvas.svg import (
    SVG_NS,
    canvas_box,
    parse_tree,
    serialize,
    sub_element,
)
from figo.fonts.faces import install_fonts
from figo.ocr import load_ocr
from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.images import image_size, scale_png
from figo.utils.io import write_json_atomic
from figo.vector.compile import Compiled, compile_layout, write_assets
from figo.vector.fit import fit_text
from figo.vector.gate import FigureContext
from figo.vector.layout import (
    Layout,
    Scale,
    box,
    layout_problems,
    load_layout,
    targets,
)

if TYPE_CHECKING:
    from figo.vector.toolkit import FigureToolkit

#: Longest side, in pixels, of the images these tools return.
VIEW_SIZE = 1600
#: Compiled errors ``preview_layout`` lists; the rest are counted. Enough to
#: show the kinds of mistake without flooding the agent's context.
MAX_PREVIEW_ERRORS = 25
#: Colors of the layout preview, per kind (Tableau 10, as the ID overlay).
PREVIEW_COLORS = {
    "node": "#1f77b4",
    "extra": "#17becf",
    "group": "#2ca02c",
    "edge": "#ff7f0e",
    "label": "#9467bd",
    "illustration": "#d62728",
    "part": "#e377c2",
}


def layout_scale(toolkit: FigureToolkit, size: tuple[int, int]) -> Scale:
    """Blueprint pixels to the canvas of the current source."""
    canvas, _ = canvas_box(parse_tree(toolkit.pack.read_source()))
    return Scale.of(size, (canvas.w, canvas.h))


def layout_context(
    base: FigureContext, layout: Layout, scale: Scale, blueprint: bytes | None
) -> FigureContext:
    """``base`` with what ``layout`` decides for the checks: where each object
    belongs. ``blueprint`` enables the region comparison; ``None`` skips it."""
    return replace(
        base,
        targets=targets(layout, scale),
        blueprint=blueprint,
        render=None,
    )


def bind_frozen_layout(toolkit: FigureToolkit) -> None:
    """Judge the figure from now on by what the frozen layout decides."""
    pack = toolkit.pack
    if not pack.layout_frozen or not pack.blueprint_path.is_file():
        return
    layout = load_layout(pack.layout_path)
    scale = layout_scale(toolkit, image_size(pack.blueprint_path))
    toolkit.check_context = layout_context(
        toolkit.check_context, layout, scale, pack.blueprint_path.read_bytes()
    )


class LayoutTools:
    """The blueprint and layout tools bound to a figure toolkit."""

    def __init__(self, toolkit: FigureToolkit) -> None:
        self._toolkit = toolkit
        self._pixels: Pixels | None = None

    @property
    def pixels(self) -> Pixels:
        if self._pixels is None:
            self._pixels = Pixels(self._toolkit.pack.blueprint_path.read_bytes())
        return self._pixels

    @tool(readonly=True)
    def read_blueprint(self, region: list[float] | None = None) -> ToolResult:
        """Show the blueprint (blueprint/blueprint.png), or a zoomed region of it, with the OCR text lines inside. Coordinates are blueprint pixels [x, y, w, h].

        Args:
            region: [x, y, w, h] to zoom into; the whole blueprint when omitted.
        """
        pixels = self.pixels
        area = BBox(0, 0, pixels.width, pixels.height)
        if region is not None:
            if len(region) != 4:
                return tool_error("bad_region", "region is [x, y, w, h]")
            area = BBox.from_list(region)
            if area.w <= 1 or area.h <= 1:
                return tool_error("bad_region", f"the region {region} has no area")
        image = scale_png(pixels.crop_png(area), max_side=VIEW_SIZE)
        lines = [
            line.to_dict()
            for line in load_ocr(self._toolkit.pack.blueprint_ocr_path)
            if area.covers(line.box.cx, line.box.cy)
        ]
        return ToolResult(
            data={
                "size": [pixels.width, pixels.height],
                "region": area.to_list(),
                "text_lines": lines,
            },
            images=[image],
        )

    @tool(readonly=True)
    def preview_layout(self) -> ToolResult:
        """Draw layout.json over the blueprint (nodes blue, extras cyan, groups green, edges orange, labels purple, illustrations red, parts pink), list what keeps it from being submitted, and list the gate errors the figure compiled from it would have. Fix those in layout.json (a box, a group, an edge's points) before you submit: once frozen, the layout no longer changes."""
        toolkit = self._toolkit
        try:
            layout = load_layout(toolkit.pack.layout_path)
        except ValueError as exc:
            return tool_error("invalid_layout", str(exc))
        problems = layout_problems(layout, self.pixels.size)
        compiled = None if problems else self._compiled_errors(layout)
        svg = _preview_svg(
            toolkit.pack.blueprint_path.read_bytes(), self.pixels.size, layout
        )
        # The page is the blueprint's full size; a device scale below 1 takes
        # the screenshot at VIEW_SIZE directly instead of shrinking it after.
        scale = min(1.0, VIEW_SIZE / max(self.pixels.size))
        output = toolkit.renderer.render_svg(
            svg, base_dir=toolkit.pack.root, scale=scale
        )
        if output.error or output.png is None:
            return tool_error("render_failed", output.error or "no image")
        return ToolResult(
            data={
                "problems": problems or None,
                "ready": not problems,
                "compiled": compiled,
            },
            images=[output.png],
        )

    def _compile(self, layout: Layout) -> Compiled:
        """The figure ``layout`` compiles to, on the current source's canvas."""
        pack = self._toolkit.pack
        canvas, _ = canvas_box(parse_tree(pack.read_source()))
        # The browser measures the figure in its face, which the pack must hold.
        install_fonts(pack.root, layout.font)
        compiled = compile_layout(
            layout,
            self.pixels,
            load_ocr(pack.blueprint_ocr_path),
            canvas=(round(canvas.w), round(canvas.h)),
        )
        # The compiler cannot measure Termes; the browser can: fit node text
        # that came out wider than its frame (figure/fit.py).
        measured = self._toolkit.measure(compiled.svg, rasterize=False, overlay=False)
        if measured.scene is not None:
            compiled.svg = fit_text(compiled.svg, measured.scene)
        return compiled

    def _compiled_errors(self, layout: Layout) -> dict[str, Any]:
        """The gate's errors on the figure ``layout`` would compile to.

        Compiled in memory and measured without writing to the pack: the
        layout is not frozen, so nothing here may become the figure. The
        checks are the gate's own, judged by what this layout decides; crops
        are not written yet, so pictures count by their boxes, not pixels.
        Warnings are only counted: the agent sees them after submitting.
        """
        toolkit = self._toolkit
        try:
            compiled = self._compile(layout)
        except ValueError as exc:  # a part its region cannot be measured in
            return {"error": str(exc)}
        measurement = toolkit.measure(compiled.svg, rasterize=False, overlay=False)
        if measurement.scene is None:
            return {"error": measurement.error}
        scale = layout_scale(toolkit, self.pixels.size)
        context = layout_context(toolkit.check_context, layout, scale, blueprint=None)
        report = run_checks(measurement.scene, toolkit.checks, context)
        errors = [f.message for f in report.findings if f.severity == "error"]
        return {
            "errors": errors[:MAX_PREVIEW_ERRORS] or None,
            "more_errors": max(0, len(errors) - MAX_PREVIEW_ERRORS) or None,
            "warnings": report.counts()["warning"],
        }

    # Stateful: it freezes the layout and writes the figure.
    @tool
    def submit_layout(self) -> ToolResult:
        """Validate layout.json, freeze it, and compile the first figure.svg from it with styles measured from the blueprint's pixels. Fix every reported problem and submit again."""
        toolkit = self._toolkit
        pack = toolkit.pack
        if pack.layout_frozen:
            return tool_error(
                "layout_frozen", "The layout is already frozen; refine figure.svg."
            )
        try:
            layout = load_layout(pack.layout_path)
        except ValueError as exc:
            return tool_error("invalid_layout", str(exc))
        problems = layout_problems(layout, self.pixels.size)
        if problems:
            return tool_error("invalid_layout", "\n".join(problems))
        try:
            compiled = self._compile(layout)
        except ValueError as exc:  # a part its region cannot be measured in
            return tool_error("invalid_layout", str(exc))
        # Frozen only once compiled: if compiling fails, the agent can fix the
        # layout and submit again instead of refining a blank template.
        write_assets(compiled, pack.root)
        write_json_atomic(pack.styles_path, compiled.styles)
        pack.write_source(compiled.svg)
        pack.freeze_layout()
        bind_frozen_layout(toolkit)
        return ToolResult(
            data={
                "frozen": True,
                "compiled": {
                    "nodes": len(layout.nodes),
                    "groups": len(layout.groups),
                    "edges": len(layout.edges),
                    "labels": len(layout.labels),
                    "illustrations": len(layout.illustrations),
                },
                "styles": "blueprint/style.json",
                "next": "figure.svg now holds the compiled figure: compare it with the "
                "blueprint, typeset formulas, and fix the findings.",
            }
        )


def _preview_svg(png: bytes, size: tuple[int, int], layout: Layout) -> str:
    """The blueprint with every layout entry outlined and tagged, as SVG in blueprint pixels."""
    width, height = size
    root = ET.Element(
        f"{{{SVG_NS}}}svg",
        {
            "viewBox": f"0 0 {width} {height}",
            "width": str(width),
            "height": str(height),
        },
    )
    data = base64.b64encode(png).decode()
    sub_element(
        root,
        "image",
        href=f"data:image/png;base64,{data}",
        x=0,
        y=0,
        width=width,
        height=height,
    )
    # A light veil makes the outlines stand out on busy blueprints.
    sub_element(
        root, "rect", x=0, y=0, width=width, height=height, fill="#ffffff", opacity=0.35
    )
    stroke = max(2.0, width / 600)
    font = max(12.0, width / 110)

    def outline(kind: str, name: str, values: list[float]) -> None:
        item = box(values)
        color = PREVIEW_COLORS[kind]
        sub_element(
            root, "rect", x=item.x, y=item.y, width=item.w, height=item.h, fill="none",
            stroke=color, stroke_width=stroke, stroke_dasharray=f"{stroke * 4} {stroke * 2}",
        )  # fmt: skip
        tag = sub_element(
            root, "text", x=item.x + stroke, y=item.y - stroke, fill=color,
            font_size=font, font_family="monospace", font_weight="bold",
        )  # fmt: skip
        tag.text = name

    for group in layout.groups:
        outline("group", group.id, group.box)
        if group.title_box:
            outline("label", f"{group.id} title", group.title_box)
    for node in layout.nodes:
        outline("node", node.id, node.box)
    for extra in layout.extras:
        outline("extra", extra.id, extra.box)
    for label in layout.labels:
        outline("label", label.id, label.box)
    for illustration in layout.illustrations:
        outline("illustration", illustration.id, illustration.box)
    for part in layout.parts:
        outline("part", f"{part.id} ({part.kind})", part.box)
    for edge in layout.edges:
        points = " ".join(f"{x},{y}" for x, y in edge.points)
        color = PREVIEW_COLORS["edge"]
        sub_element(
            root, "polyline", points=points, fill="none", stroke=color,
            stroke_width=stroke * 1.5,
        )  # fmt: skip
        for x, y in edge.points:
            sub_element(root, "circle", cx=x, cy=y, r=stroke * 2.5, fill=color)
        if edge.label_box:
            outline("label", f"{edge.source}->{edge.target} label", edge.label_box)
    return serialize(root)
