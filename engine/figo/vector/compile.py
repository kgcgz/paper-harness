"""Compile the frozen layout into the first ``figure.svg``.

Deterministic: the same blueprint and layout always give the same source. The agent refines the result; it does not write the first draft.

What comes from where:

* structure (which node, extra, group, edge, label, and illustration; their
  ids and ``ph-*`` annotations; which group holds what) from the layout,
  following the representation contract (``docs/representation.md``);
* positions from the layout, scaled from blueprint pixels to canvas units
  (:class:`~figo.vector.layout.Scale`);
* fills, outlines, shapes, radii, text sizes and colors, arrow colors and
  widths from the blueprint's pixels (:mod:`figo.canvas.measure`);
* visible text from the layout's ``lines``, else what the OCR reads in the
  box. Formulas (``$...$``) written in ``lines`` are left out of the text:
  the agent typesets them with ``place_formulas``.

Illustrations are cropped from the blueprint into ``assets/blueprint/`` and
embedded with their source region recorded in ``ph-source``. A crop keeps the
text the SVG does not write (a plot's axes, a legend); the OCR lines the SVG
writes as text are painted out of it, so no text shows twice. Parts (grids,
stacks, cylinders) are drawn instead, as vectors measured from the pixels
(:mod:`figo.vector.parts`), over the crops of the object they belong to.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import cached_property, reduce
from pathlib import Path
from statistics import median_high
from typing import Any

from figo.canvas.colors import hex_color, rgb_color
from figo.canvas.geometry import BBox
from figo.canvas.measure import (
    FrameStyle,
    LineStyle,
    Pixels,
    TextStyle,
)
from figo.canvas.svg import SVG_NS, serialize, sub_element, svg_number
from figo.canvas.text_metrics import CAP_EM, ink_width_em
from figo.fonts.faces import TEXT_FACES, TextFace, font_face_css
from figo.ocr import FORMULA, TextBox, words
from figo.utils.images import encode_png
from figo.utils.io import write_bytes_atomic
from figo.vector import arrows, crops, shapes
from figo.vector.arrows import DEFAULT_LINE, Arrow, Markers, callout_lines, snap
from figo.vector.layers import TEXT_LAYER
from figo.vector.layout import Layout, Scale, box, part_spec, structure
from figo.vector.naming import MATCH, place_name, share
from figo.vector.parts import draw_part

#: Where crops of illustrations go, relative to the pack.
ASSET_DIR = "assets/blueprint"
#: Pixels around a block arrow's route searched for its traced shape, at
#: least; three shaft widths when that is more.
BLOCK_REACH = 24

Point = tuple[float, float]


@dataclass
class Compiled:
    """The compiled source, the crops it references, and what was measured."""

    svg: str
    #: Pack-relative path -> PNG bytes, to be written next to the source.
    assets: dict[str, bytes] = field(default_factory=dict)
    #: Measured styles per object, kept as ``blueprint/style.json``.
    styles: dict[str, Any] = field(default_factory=dict)


def plain_label(label: str) -> str:
    """A label without its formulas, which ``place_formulas`` adds."""
    return re.sub(r"\s+", " ", FORMULA.sub(" ", label)).strip()


def compile_layout(
    layout: Layout,
    pixels: Pixels,
    ocr: list[TextBox],
    *,
    canvas: tuple[int, int],
) -> Compiled:
    """Build the first ``figure.svg`` from the layout.

    Args:
        layout: The frozen layout, in blueprint pixels.
        pixels: The blueprint.
        ocr: The blueprint's OCR lines.
        canvas: Canvas size in units.
    """
    return _Compiler(layout, pixels, ocr, canvas).run()


def font_size(measured: float, scale: Scale, face: TextFace) -> float:
    """A size measured in the blueprint's pixels as a font size in canvas units
    for ``face``: the blueprint's sans-serif and ``face`` may have capitals of
    different heights per em (Termes's are smaller), so the size is scaled
    until ``face``'s capitals are as tall as the blueprint's."""
    return round(measured * scale.mean * CAP_EM / face.cap_em, 1)


def write_assets(compiled: Compiled, pack_root: Path) -> None:
    for relative, data in compiled.assets.items():
        write_bytes_atomic(pack_root / relative, data)


class _Compiler:
    """One compilation: the SVG tree under construction and what it has placed."""

    def __init__(
        self,
        layout: Layout,
        pixels: Pixels,
        ocr: list[TextBox],
        canvas: tuple[int, int],
    ) -> None:
        self.layout, self.pixels, self.ocr = layout, pixels, ocr
        #: The face all text is set in (Termes unless the layout chose another).
        self.face = TEXT_FACES[layout.font]
        pixels.calibrate(ocr)
        self.scale = Scale.of(pixels.size, canvas)
        #: Size of text the OCR did not read: about 1/80 of the canvas width.
        self.base = canvas[0] / 80
        # An object is named by its own text, as the layout writes it or the
        # OCR reads it inside its box.
        self.labels = {
            item.id: " ".join(item.lines) or self._read(box(item.box))
            for item in layout.nodes
        } | {
            g.id: g.title or (self._read(box(g.title_box)) if g.title_box else "")
            for g in layout.groups
        }
        self.out = Compiled(svg="")
        #: Placed frames by object id, in canvas units; edges snap onto them.
        self.frames: dict[str, BBox] = {}
        #: Routes, widths, and colors of the drawn arrows, in blueprint pixels.
        self.strokes: list[tuple[list[Point], float, str]] = []
        self.crops = [box(i.box) for i in layout.illustrations]
        self.structure = structure(layout)
        #: Blueprint boxes of the OCR lines written as SVG text, painted out
        #: of the crops that hold them.
        self.written: list[BBox] = []
        #: Crops placed so far (asset path, region); their pixels are cut
        #: once all text is written, so they know which lines to paint out.
        self.pending: list[tuple[str, BBox]] = []
        width, height = canvas
        self.root = ET.Element(
            f"{{{SVG_NS}}}svg",
            {
                "viewBox": f"0 0 {width} {height}",
                "width": str(width),
                "height": str(height),
                "font-family": self.face.css,
            },
        )
        self.defs = sub_element(self.root, "defs")
        self.markers = Markers(self.defs)
        sub_element(self.defs, "style").text = font_face_css(layout.font)
        sub_element(
            self.root, "rect", x=0, y=0, width=width, height=height,
            fill=hex_color(pixels.background),
        )  # fmt: skip
        #: Every text goes here, drawn last (:mod:`figo.vector.layers`).
        self.text = ET.Element(f"{{{SVG_NS}}}g", {"id": TEXT_LAYER})

    def run(self) -> Compiled:
        # Back to front: pictures that belong to nothing, groups (frame, then
        # their pictures, then members), nodes (frame, then pictures), arrows,
        # and the text layer on top. Members sit inside their group's element
        # for the coverage check; groups go largest first, so a nested group
        # finds its parent placed.
        self._pictures(self.root, None)
        groups: dict[str, ET.Element] = {}
        for group in sorted(self.layout.groups, key=lambda g: -box(g.box).area):
            groups[group.id] = self._group(group, self._parent(group.id, groups))
        for node in self.layout.nodes:
            self._node(node, self._parent(node.id, groups))
        for extra in self.layout.extras:
            self._extra(extra, self._parent(extra.id, groups))
        for group in self.layout.groups:
            if group.zooms:
                self._callout(group.id, group.zooms)
        self._edges()
        for label in self.layout.labels:
            self._label(label)
        self.root.append(self.text)
        for path, region in self.pending:
            # Crops are cut last: by now every text and arrow the SVG draws
            # itself is known, and comes out of the picture.
            texts = [line for line in self.written if region.covers(line.cx, line.cy)]
            from PIL import Image

            pixels = crops.clean(self.pixels.crop(region), region, texts, self.strokes)
            self.out.assets[path] = encode_png(Image.fromarray(pixels))
        if self.markers.empty:
            self.markers.ref(
                DEFAULT_LINE, (12.0, 12.0), "filled"
            )  # the head the guides name
        ET.indent(self.root, space="  ")
        self.out.svg = serialize(self.root)
        return self.out

    # ------------------------------------------------------------------
    # Objects
    # ------------------------------------------------------------------

    def _read(self, region: BBox) -> str:
        """The OCR lines whose centers lie in ``region``, in reading order."""
        return " ".join(
            line.text
            for line in self.ocr
            if region.boundary_offset(line.box.cx, line.box.cy) <= 0
        )

    def _parent(self, object_id: str, groups: dict[str, ET.Element]) -> ET.Element:
        """The element of the group the layout puts ``object_id`` in, else the root."""
        return groups.get(self.structure.parent.get(object_id, ""), self.root)

    def _group(self, group: Any, parent: ET.Element) -> ET.Element:
        style = self.pixels.frame(box(group.box), shape=group.shape)
        placed = self._place_frame(group.id, style)
        element = sub_element(parent, "g", id=group.id, ph_role="group")
        shapes.frame(
            element, placed, style, self.scale, fill=self._fill(element, style)
        )
        title = (
            group.title
            if group.title is not None
            else plain_label(self.labels[group.id])
        )
        # A title is drawn only where the blueprint shows one: a title box
        # with text in it. An untitled inset or panel stays untitled.
        if title and group.title_box and self._has_text(box(group.title_box)):
            # The panel's title, not a member: drawn as ``title``, which the
            # containment check leaves out, since blueprints often write it on
            # or above the border.
            label = sub_element(
                self.text,
                "g",
                id=f"label-{group.id.removeprefix('group-')}",
                ph_role="title",
                ph_owner=group.id,
            )
            self._text_in(
                label, [title], box(group.title_box), fallback=max(self.base, 0.06 * placed.h),
                align="start", behind=style.fill,
            )  # fmt: skip
        self._pictures(element, group.id)
        self.out.styles[group.id] = style.to_dict()
        return element

    def _node(self, node: Any, parent: ET.Element) -> None:
        style = self.pixels.frame(box(node.box), shape=node.shape)
        placed = self._place_frame(node.id, style)
        pictures = [
            box(i.box) for i in self.layout.illustrations if i.inside == node.id
        ]
        element = sub_element(
            parent, "g", id=node.id, ph_role="node", ph_label=self.labels[node.id]
        )
        shapes.frame(
            element, placed, style, self.scale, fill=self._fill(element, style)
        )
        self._pictures(element, node.id)
        label = plain_label(self.labels[node.id])
        found = self._lines_for(style.box, " ".join(node.lines) or label)
        place = place_name(
            node.id, style.box, " ".join(node.lines) or label, inside=found,
            layout=self.layout, ocr=self.ocr, taken=self.written,
        )  # fmt: skip
        if not place.inside:
            # The blueprint names it outside its box: the box stays bare.
            found = []
            if place.caption:
                self.written += [line.box for line in place.caption]
                self._caption(node, place.caption, node.lines or [label])
        text = self.pixels.text(found, behind=rgb_color(style.fill))
        size = self._font(text, max(self.base, min(placed.h * 0.28, 22.0)))
        lines = (
            (node.lines or _default_lines(label, placed.w, size))
            if place.inside
            else []
        )
        if lines:
            # Centered on the blueprint's text block, else on the frame.
            block = self.scale.box(text.block) if text.block else placed
            shapes.text(
                self.text, lines, block.cx, block.cy, size, text.color, "middle",
                bold=text.bold, owner=node.id,
            )  # fmt: skip
        painted = [*pictures, *([text.block] if lines and text.block else [])]
        if style.shape == "none":
            # A component drawn without a frame: the gate measures it by what
            # it paints (canvas.svg._frame_of), so its arrows meet its icons,
            # pictures, and text, not the empty box around them. The layout
            # knows no boxes for the icons the agent may draw later, so read
            # the content's box from the blueprint's pixels too.
            if content := self.pixels.content_box(box(node.box)):
                painted.append(content)
            if painted:
                self.frames[node.id] = self.scale.box(reduce(BBox.union, painted))
        self.out.styles[node.id] = {**style.to_dict(), "text": text.to_dict()}

    def _caption(self, node: Any, found: list[TextBox], lines: list[str]) -> None:
        """``lines`` where the blueprint writes them outside ``node``'s box: a
        label the node owns, so its text need not fit the frame (only a node's
        own text must) and arrows into the box pass it by."""
        style = self.pixels.text(found)
        block = self.scale.box(style.block) if style.block else None
        if block is None:
            return
        element = sub_element(
            self.text, "g", id=f"label-{node.id.removeprefix('node-')}",
            ph_role="label", ph_owner=node.id,
        )  # fmt: skip
        size = self._font(style, self.base)
        shapes.text(
            element, lines, block.cx, block.cy, size, style.color, "middle",
            bold=style.bold,
        )  # fmt: skip

    def _extra(self, extra: Any, parent: ET.Element) -> None:
        """A box the blueprint draws beyond the flow's components, with its own text."""
        style = self.pixels.frame(box(extra.box), shape=extra.shape)
        placed = self._place_frame(extra.id, style)
        element = sub_element(parent, "g", id=extra.id, ph_role="extra")
        shapes.frame(
            element, placed, style, self.scale, fill=self._fill(element, style)
        )
        self._pictures(element, extra.id)
        found = (
            self._lines_for(style.box, " ".join(extra.lines))
            if extra.lines
            else self._lines_for(style.box, None)
        )
        text = self.pixels.text(found, behind=rgb_color(style.fill))
        lines = extra.lines or [line.text for line in found]
        if lines:
            block = self.scale.box(text.block) if text.block else placed
            shapes.text(
                self.text, lines, block.cx, block.cy,
                self._font(text, max(self.base, min(placed.h * 0.28, 22.0))),
                text.color, "middle", bold=text.bold, owner=extra.id,
            )  # fmt: skip
        self.out.styles[extra.id] = {**style.to_dict(), "text": text.to_dict()}

    def _callout(self, inset: str, module: str) -> None:
        """Dashed lines from a module to the inset that opens it up, drawn as
        extra edges."""
        source, target = self.frames.get(module), self.frames.get(inset)
        if source is None or target is None:
            return
        color = self.out.styles[inset].get("stroke") or DEFAULT_LINE
        for index, (start, end) in enumerate(callout_lines(source, target), 1):
            element = sub_element(
                self.root, "g", id=f"callout-{inset.removeprefix('group-')}-{index}",
                ph_role="extra-edge", ph_from=module, ph_to=inset,
            )  # fmt: skip
            arrows.draw(
                element,
                Arrow([start, end], color, 1.2, dash=(5.0, 4.0), head="none"),
                self.markers,
            )

    def _edges(self) -> None:
        edges = self.layout.edges
        routes = [[(p[0], p[1]) for p in edge.points] for edge in edges]
        lines = [self.pixels.line(route) for route in routes]
        # A route drawn across a photo or a dark frame reads as a thick line,
        # so a width over twice the median of the figure's arrows counts as a
        # misreading and takes the median.
        widths = [line.width for line in lines if line is not None]
        typical = median_high(widths) if widths else 2 / self.scale.mean
        for index, (edge, route, measured) in enumerate(
            zip(edges, routes, lines, strict=True)
        ):
            element = self._edge(
                edge, self._edge_name(edge, index), route, measured, typical
            )
            # An arrow's label is the text the blueprint writes in its
            # ``label_box``; without one, the arrow has no label.
            text = self._read(box(edge.label_box)) if edge.label_box else ""
            if text and edge.label_box:
                self._text_in(
                    self.text,
                    [text],
                    box(edge.label_box),
                    fallback=self.base,
                    align="middle",
                    owner=element.get("id"),
                )

    def _edge(
        self,
        edge: Any,
        name: str,
        route: list[Point],
        measured: LineStyle | None,
        typical: float,
    ) -> ET.Element:
        color = measured.color if measured else DEFAULT_LINE
        width = measured.width if measured else typical
        width = typical if width > 2 * typical else width
        # The drawn arrow is painted out of the crops it crosses (in blueprint
        # pixels): the figure draws it once, as SVG.
        self.strokes.append((route, width, color))
        stroke = max(1.0, round(width * self.scale.mean, 2))
        dash = measured.dash if measured else None
        if edge.dashed is not None:
            dash = (dash or (width * 3, width * 2)) if edge.dashed else None
        outline = None
        if edge.block:
            region = BBox.from_points(route)
            # Search wide enough to take in the head, which outgrows the shaft.
            reach = max(BLOCK_REACH, 3 * (measured.width if measured else width))
            traced = self.pixels.outline(region.inset(-reach))
            outline = [self.scale.point(p) for p in traced] if traced else None
        points = snap(
            [self.scale.point(p) for p in route],
            self.frames.get(edge.source),
            self.frames.get(edge.target),
        )
        element = sub_element(
            self.root, "g", id=name, ph_role="extra-edge" if edge.extra else "edge",
            ph_from=edge.source, ph_to=edge.target,
        )  # fmt: skip
        zoom = self.scale.mean
        arrow = Arrow(
            points, color, stroke,
            dash=(dash[0] * zoom, dash[1] * zoom) if dash else None,
            head=edge.head, both=edge.both, curve=edge.curve, outline=outline,
            # The head as the blueprint draws it, when it could be read.
            head_size=(measured.head[0] * zoom, measured.head[1] * zoom)
            if measured and measured.head else None,
        )  # fmt: skip
        arrows.draw(element, arrow, self.markers)
        self.out.styles[name] = {
            "line": measured.to_dict() if measured else None,
            "points": [[round(v, 1) for v in p] for p in points],
        }
        return element

    def _edge_name(self, edge: Any, index: int) -> str:
        """``edge-<source>-<target>`` without the ``node-``/``group-`` prefixes;
        a second edge between the same ends gets its index appended."""
        stem = f"{edge.source.split('-', 1)[1]}-{edge.target.split('-', 1)[1]}"
        return (
            f"edge-{stem}"
            if f"edge-{stem}" not in self.out.styles
            else f"edge-{stem}-{index}"
        )

    def _label(self, label: Any) -> None:
        region = box(label.box)
        element = sub_element(self.text, "g", id=label.id, ph_role="label")
        style = self._text_in(
            element, label.text.split("\n"), region,
            fallback=max(self.base, self.scale.box(region).h * 0.7), align="start",
        )  # fmt: skip
        self.out.styles[label.id] = style.to_dict()

    def _pictures(self, parent: ET.Element, owner: str | None) -> None:
        """What belongs to ``owner`` besides its frame and text: the crops,
        then the parts drawn from the pixels, over them."""
        self._illustrations(parent, owner)
        for part in self.layout.parts:
            if part.inside != owner:
                continue
            try:
                svg, _ = draw_part(self.image, part_spec(part), self.scale)
            except ValueError as exc:
                raise ValueError(f"{part.id}: {exc}") from exc
            parent.append(ET.fromstring(f'<svg xmlns="{SVG_NS}">{svg}</svg>')[0])

    @cached_property
    def image(self) -> Any:
        """The blueprint as a Pillow image, for the parts."""
        from PIL import Image

        return Image.fromarray(self.pixels.array.astype("uint8"))

    def _illustrations(self, parent: ET.Element, owner: str | None) -> None:
        for item in self.layout.illustrations:
            if item.inside != owner:
                continue
            # Take in the frame drawn around the picture, which the layout's box
            # often stops just short of.
            crop = self.pixels.grow_to_outline(box(item.box))
            path = f"{ASSET_DIR}/{item.id}.png"
            self.pending.append((path, crop))
            placed = self.scale.box(crop)
            region = ",".join(str(round(v)) for v in crop.to_list(0))
            sub_element(
                parent, "image", id=item.id, href=path, x=svg_number(placed.x), y=svg_number(placed.y),
                width=svg_number(placed.w), height=svg_number(placed.h), preserveAspectRatio="none",
                ph_source=f"blueprint/blueprint.png#xywh={region}",
            )  # fmt: skip

    # ------------------------------------------------------------------
    # Shared pieces
    # ------------------------------------------------------------------

    def _fill(self, element: ET.Element, style: FrameStyle) -> str:
        """The frame's fill: its color, or a gradient defined once for it."""
        if style.gradient is None:
            return style.fill
        name = f"ph-fill-{element.get('id')}"
        dx, dy = style.gradient.direction
        # Along the direction across the frame's box, in bounding-box units.
        gradient = sub_element(
            self.defs, "linearGradient", id=name, x1=(1 - dx) / 2, y1=(1 - dy) / 2,
            x2=(1 + dx) / 2, y2=(1 + dy) / 2,
        )  # fmt: skip
        sub_element(gradient, "stop", offset=0, stop_color=style.gradient.start)
        sub_element(gradient, "stop", offset=1, stop_color=style.gradient.end)
        return f"url(#{name})"

    def _place_frame(self, object_id: str, style: FrameStyle) -> BBox:
        placed = self.scale.box(style.box)
        self.frames[object_id] = placed
        return placed

    def _has_text(self, region: BBox) -> bool:
        return any(region.covers(line.box.cx, line.box.cy) for line in self.ocr)

    def _lines_for(self, region: BBox, text: str | None) -> list[TextBox]:
        """The OCR lines in ``region`` that show ``text``, which the SVG writes.

        A line is ``text``'s when most of its words are ``text``'s, so a
        legend that shares one word with a label stays the legend's. Without such a line
        (the OCR misread it, or ``text`` is ``None``: take what is there) the
        lines outside crops count, since a crop's own text (a plot's axes, a
        legend) belongs to the picture. The lines taken are painted out of
        the crops that hold them.
        """
        inside = [line for line in self.ocr if region.covers(line.box.cx, line.box.cy)]
        wanted = set(words(text or ""))
        found = [line for line in inside if share(line.text, wanted) > MATCH]
        if not found:
            found = [
                line
                for line in inside
                if not any(crop.covers(line.box.cx, line.box.cy) for crop in self.crops)
            ]
        self.written += [line.box for line in found]
        return found

    def _font(self, style: TextStyle, fallback: float) -> float:
        """The blueprint's measured size in canvas units, for the figure's face;
        ``fallback`` for text the OCR did not read. There is no minimum: text
        follows the blueprint.
        """
        if not style.size:
            return round(fallback, 1)
        return font_size(style.size, self.scale, self.face)

    def _text_in(
        self,
        parent: ET.Element,
        lines: list[str],
        region: BBox,
        *,
        fallback: float,
        align: str,
        behind: str | None = None,
        owner: str | None = None,
    ) -> TextStyle:
        """Write ``lines`` where the blueprint shows text inside ``region``.

        The block sits on the OCR lines found there, else on the region: its
        left edge for ``start``, its center for ``middle``; vertically centered.
        A single line the blueprint writes on several is broken as it does.
        """
        found = self._lines_for(region, " ".join(lines))
        style = self.pixels.text(found, behind=rgb_color(behind) if behind else None)
        if len(lines) == 1:
            lines = _break_like(lines[0], found)
        anchor = self.scale.box(style.block or region)
        x = anchor.x if align == "start" else anchor.cx
        shapes.text(
            parent, lines, x, anchor.cy, self._font(style, fallback), style.color,
            align, bold=style.bold, owner=owner,
        )  # fmt: skip
        return style


# ---------------------------------------------------------------------------
# Elements
# ---------------------------------------------------------------------------


def _break_like(text: str, found: list[TextBox]) -> list[str]:
    """``text`` broken into lines as the blueprint's OCR ``found`` lines break
    it: as many words on each line as the OCR read there, top to bottom.
    One line, or lines whose words do not add up to ``text``'s, leave it whole."""
    rows = sorted(found, key=lambda line: line.box.cy)
    counts = [len(row.text.split()) for row in rows]
    parts = text.split()
    if len(rows) < 2 or sum(counts) != len(parts):
        return [text]
    lines, start = [], 0
    for count in counts:
        lines.append(" ".join(parts[start : start + count]))
        start += count
    return lines


def _default_lines(label: str, width: float, size: float) -> list[str]:
    """The label on one line, or split in two at its most balanced space when
    one line would not fit the frame."""
    if not label:
        return []
    if ink_width_em(label) * size <= width * 0.9 or " " not in label:
        return [label]
    words = label.split(" ")
    best = min(
        range(1, len(words)),
        key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
    )
    return [" ".join(words[:best]), " ".join(words[best:])]
