"""The figure as a draw.io diagram, editable object by object (``docs/drawio.md``).

Every addressable object of the SVG (``docs/representation.md``) becomes a
draw.io cell that keeps its meaning:

* a **group, node, extra, legend, label, or title** is a vertex. Its main
  shape (a rectangle, rounded rectangle, ellipse, or straight-sided polygon)
  becomes the vertex's own editable shape; nested objects are its children,
  so dragging a group drags its members.
* an **edge** is a connector glued to the cells it joins: drag a box and its
  arrows follow. Its waypoints, color, width, dashes, and arrowheads come
  from the SVG. Its label is written free, where the figure draws it, and
  marked ``figoEdge``: :func:`figo.vector.drawio.engine.attach_labels` then
  hangs it on the edge with draw.io's own geometry, so it travels along.
* a **text** is an editable text cell per line inside its owner, at the
  browser's measured box, in Times New Roman (metric-compatible with the
  figure's Termes, and installed wherever draw.io runs). Sub- and
  superscripts become Unicode's where it has them. Labels are never several
  lines or HTML: either makes draw.io's viewer drop the pictures after them.
* an element with an id that paints a picture (a blueprint crop, an icon) is
  a picture of its own inside its owner, so it can be moved on its own.
* a **formula** is its LaTeX (``ph-formula``) in draw.io's own math, at the
  size it was typeset at, so it can be edited there; draw.io typesets it
  with MathJax, whose glyphs differ a little from the figure's XeLaTeX.

Whatever else an object paints (an anonymous decoration, a shape draw.io
cannot draw) is gathered into one SVG picture inside that object, so the
diagram shows everything the figure does. Geometry comes from the browser's
measurements, never from estimates; pictures are embedded, so the file
opens anywhere. How an element looks is read and said in draw.io's terms by
:mod:`figo.vector.drawio.style`; this module builds the cells.
"""

from __future__ import annotations

import base64
import copy
import html
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from figo.canvas.geometry import BBox
from figo.canvas.render import Measured
from figo.canvas.scene import EDGE_ROLES, Scene, SceneObject
from figo.canvas.svg import (
    FRAME_TAGS,
    SVG_NS,
    XLINK_NS,
    canvas_box,
    local_name,
    owners,
    parse_svg,
    parse_tree,
)
from figo.vector.drawio.engine import EDGE_KEY
from figo.vector.drawio.style import (
    FONT,
    PICTURE_TAGS,
    SvgStyle,
    color,
    drawable,
    fmt,
    lines,
)

#: Roles that become vertices; edges become connectors.
VERTEX_ROLES = ("group", "node", "extra", "legend", "label", "title")
#: A painted shape counts as an object's main shape when it covers at least
#: this share of the object's box: smaller ones are decorations.
MAIN_SHARE = 0.5
#: Tags that paint a shape.
SHAPES = FRAME_TAGS | {"line", "polyline"}
#: Attributes a picture inherits from the groups around it.
INHERITED = (
    "fill", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
    "stroke-linejoin", "opacity", "fill-opacity", "stroke-opacity", "font-family",
    "font-size", "font-weight", "font-style", "transform", "style",
)  # fmt: skip
#: A typeset formula's height as a share of its font size.
TYPESET_HEIGHT = 0.9


def to_drawio(source: str, measured: Mapping[int, Measured], base_dir: Path) -> str:
    """The figure ``source`` as a draw.io file.

    Args:
        measured: The browser's measurements of ``source``
            (:meth:`figo.canvas.render.Renderer.render_svg`).
        base_dir: Where the figure's relative pictures (``assets/...``) live.

    Raises:
        ValueError: Without measurements: the geometry is never guessed.
    """
    if not measured:
        raise ValueError("the figure was not measured; render it first")
    return _Builder(source, measured, base_dir).build()


@dataclass
class _Cell:
    id: str
    parent: str
    style: str
    #: Absolute canvas box; written relative to the parent's.
    box: BBox | None = None
    value: str = ""
    edge: bool = False
    source: str | None = None
    target: str | None = None
    points: list[tuple[float, float]] = field(default_factory=list)
    #: Where it stacks: the document position of the first element it draws.
    #: SVG paints in document order, so draw.io stacks the cells that way too;
    #: an owner precedes what it owns, so a parent is written before its children.
    order: float = 0.0


class _Builder:
    def __init__(self, source: str, measured: Mapping[int, Measured], base: Path):
        self.root = parse_tree(source)
        self.scene: Scene = parse_svg(source, measured)
        canvas, _ = canvas_box(self.root)
        #: Measurements are in root user units; the scene puts the viewBox at 0, 0.
        self.origin = (canvas.x, canvas.y)
        self.base = base
        self.owned = owners(self.root)
        self.index = {id(e): i for i, (e, _) in self.owned.items()}
        self.style = SvgStyle(self.root)
        self.boxes = {
            i: BBox(m.box.x - canvas.x, m.box.y - canvas.y, m.box.w, m.box.h)
            for i, m in measured.items()
            if m.box is not None
        }
        self.paints = {i: m.paint for i, m in measured.items()}
        self.cells: list[_Cell] = []
        self.done: set[int] = set()  # element indices already drawn by a cell
        self.background = "#ffffff"

    # ------------------------------------------------------------------

    def build(self) -> str:
        objects = self.scene.objects
        placed: dict[str, _Cell] = {}
        for obj in objects.values():  # document order: parents come first
            if obj.role in VERTEX_ROLES:
                placed[obj.id] = self._vertex(obj, placed)
        for obj in objects.values():
            if obj.role in EDGE_ROLES:
                placed[obj.id] = self._edge(obj, placed)
        self._texts(placed)
        self._pictures(placed)
        self._leftovers(placed)
        return self._xml()

    def _vertex(self, obj: SceneObject, placed: Mapping[str, _Cell]) -> _Cell:
        parent = placed.get(obj.parent or "")
        main = self._main_shape(obj)
        if main is not None:
            index, element = main
            box = self.boxes[index]
            style = self.style.shape(element, box, self.origin)
            self.done.add(index)
        else:
            style = "rounded=0;fillColor=none;strokeColor=none;"
            box = obj.shape or BBox(0, 0, 1, 1)
        cell = _Cell(obj.id, parent.id if parent else "1", style + "container=1;"
                     "collapsible=0;recursiveResize=0;", box,
                     order=obj.element_index)  # fmt: skip
        self.cells.append(cell)
        return cell

    def _main_shape(self, obj: SceneObject) -> tuple[int, ET.Element] | None:
        """The object's largest own painted shape, if draw.io can draw it and it
        covers most of the object; ``None`` leaves the object a frame of its parts."""
        box = obj.shape
        if box is None or box.w * box.h <= 0:
            return None
        shapes = [
            (i, el) for i, (el, owner) in self.owned.items()
            if owner == obj.id and local_name(el.tag) in FRAME_TAGS
            and self.paints.get(i) and i in self.boxes and drawable(el)
            and not self.style.transformed(el)
        ]  # fmt: skip
        if not shapes:
            return None
        index, element = max(shapes, key=lambda s: self.boxes[s[0]].area)
        if self.boxes[index].area < MAIN_SHARE * box.w * box.h:
            return None
        return index, element

    def _edge(self, obj: SceneObject, placed: Mapping[str, _Cell]) -> _Cell:
        line = next(
            (
                (i, el) for i, (el, owner) in self.owned.items()
                if owner == obj.id and local_name(el.tag) in ("line", "polyline", "path")
            ),
            None,
        )  # fmt: skip
        style = "edgeStyle=none;html=1;rounded=0;endArrow=none;startArrow=none;"
        if line is not None:
            index, element = line
            self.done.add(index)
            style += self.style.line(element)
        route = [(x, y) for x, y in obj.route] or list(obj.endpoints or ())
        source, target = placed.get(obj.edge_from or ""), placed.get(obj.edge_to or "")
        cell = _Cell(obj.id, "1", style, edge=True,
                     source=source.id if source else None,
                     target=target.id if target else None, points=route,
                     order=obj.element_index)  # fmt: skip
        if route:
            cell.style += _anchor("exit", route[0], source) + _anchor(
                "entry", route[-1], target
            )
        self.cells.append(cell)
        return cell

    def _texts(self, placed: Mapping[str, _Cell]) -> None:
        """Each line of each visible text as an editable text cell in its owner.

        Invisible text is not drawn: the figure keeps a formula's plain words
        as a hidden ``<text>`` (for measuring and checks), and a hidden
        ``<tspan>`` line as a measuring fallback, beside what it shows.
        """
        for run in self.scene.texts:
            if run.bbox is None:
                continue
            element = self.owned[run.element_index][0]
            if self.style.hidden(element):
                continue
            self._mark(element)
            owner = placed.get(run.owner or "")
            style = self.style.text(element, run.font_size)
            # One cell per line, as the SVG draws its lines: a label of several
            # lines makes draw.io's viewer drop every picture after it.
            rows = lines(element, self.style.hidden)
            height = run.bbox.h / len(rows)
            for n, line in enumerate(rows):
                box = BBox(run.bbox.x, run.bbox.y + n * height, run.bbox.w, height)
                parent = owner.id if owner is not None and not owner.edge else "1"
                cell_id = f"text-{run.element_index}" + (f"-{n + 1}" if n else "")
                # An edge's label is free here, at its box; the marker lets
                # draw.io's engine hang it on its edge (drawio_engine).
                mark = (
                    f"{EDGE_KEY}={owner.id};"
                    if owner is not None and owner.edge
                    else ""
                )
                self.cells.append(_Cell(cell_id, parent, style + mark, box, line,
                                        order=run.element_index + n / 100))  # fmt: skip

    def _pictures(self, placed: Mapping[str, _Cell]) -> None:
        """Each named picture (a crop, an icon) as a cell of its own, and each
        typeset formula as draw.io math."""
        for i, (element, owner) in self.owned.items():
            if i in self.done or i not in self.boxes or self.style.nested(element):
                continue
            latex = element.get("ph-formula")
            if local_name(element.tag) not in PICTURE_TAGS or not (
                element.get("id") or latex is not None
            ):
                continue
            box = self.boxes[i]
            if box.w <= 0 or box.h <= 0:
                continue
            parent = placed.get(owner or "")
            if latex is not None:
                self._formula(latex, element, i, parent, box)
            else:
                self._picture(element.get("id") or f"pic-{i}", parent, [element], box)

    def _formula(
        self, latex: str, element: ET.Element, index: int, parent: _Cell | None,
        box: BBox,
    ) -> None:  # fmt: skip
        """A formula as draw.io math, at the size it was typeset at."""
        self._mark(element)
        # A typeset formula's box spans its glyphs' height and depth, about
        # 0.9 of the size it was set at (an "f": 17.6 units tall at size 20).
        size = box.h / TYPESET_HEIGHT
        color = self.style.paint(element, "fill") or "#000000"
        style = (
            "text;html=1;whiteSpace=nowrap;spacing=0;align=center;verticalAlign=middle;"
            f"fontFamily={FONT};fontSize={fmt(size)};fontColor={color};"
        )
        # An HTML label: its value is markup, so the LaTeX is escaped once.
        value = html.escape(f"\\({latex}\\)", quote=False)
        self.cells.append(_Cell(f"formula-{index}", parent.id if parent else "1",
                                style, box, value, order=index))  # fmt: skip

    def _leftovers(self, placed: Mapping[str, _Cell]) -> None:
        """Whatever an object paints that no cell drew, as pictures inside it:
        one per run of it that no other cell interrupts in paint order."""
        rest: dict[str | None, list[ET.Element]] = {}
        for i, (element, owner) in self.owned.items():
            tag = local_name(element.tag)
            if i in self.done or self.style.nested(element) or i not in self.boxes:
                continue
            # Shapes count when they paint; a picture always does.
            if tag not in PICTURE_TAGS and not (tag in SHAPES and self.paints.get(i)):
                continue
            if owner is None and self._page_background(element):
                self.background = (
                    color(self.style.inherited(element, "fill")) or self.background
                )
                self.done.add(i)
                continue
            rest.setdefault(owner, []).append(element)
        # A run of leftovers that another cell interrupts in document order
        # stacks on both sides of it, so each run is a picture of its own.
        starts = sorted(cell.order for cell in self.cells)
        for owner, elements in rest.items():
            runs: list[list[ET.Element]] = []
            for element in elements:
                index = self.index[id(element)]
                previous = self.index[id(runs[-1][-1])] if runs else None
                if previous is None or any(previous < o < index for o in starts):
                    runs.append([])
                runs[-1].append(element)
            parent = placed.get(owner or "")
            for n, run in enumerate(runs):
                box = self.boxes[self.index[id(run[0])]]
                for other in run[1:]:
                    box = box.union(self.boxes[self.index[id(other)]])
                name = f"art-{owner or 'page'}" + (f"-{n + 1}" if n else "")
                self._picture(name, parent, run, box)

    def _picture(
        self, cell_id: str, parent: _Cell | None, elements: list[ET.Element], box: BBox
    ) -> None:
        svg = self._snippet(elements, box)
        data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        style = (
            f"shape=image;imageAspect=0;aspect=fixed;image=data:image/svg+xml,{data};"
        )
        for element in elements:
            self._mark(element)
        order = min(self.index[id(e)] for e in elements)
        self.cells.append(
            _Cell(cell_id, parent.id if parent else "1", style, box, order=order)
        )

    # ------------------------------------------------------------------
    # SVG pieces

    def _snippet(self, elements: Iterable[ET.Element], box: BBox) -> str:
        """A standalone SVG of ``elements`` cropped to ``box`` (canvas units),
        with the figure's definitions and every inherited attribute."""
        x, y = box.x + self.origin[0], box.y + self.origin[1]
        out = ET.Element(f"{{{SVG_NS}}}svg", {
            "viewBox": f"{fmt(x)} {fmt(y)} {fmt(box.w)} {fmt(box.h)}",
            "width": fmt(box.w), "height": fmt(box.h), "overflow": "visible",
        })  # fmt: skip
        for defs in self.root.iter(f"{{{SVG_NS}}}defs"):
            kept = copy.deepcopy(defs)
            for style in kept.findall(f"{{{SVG_NS}}}style"):
                kept.remove(style)  # the fonts' relative URLs cannot travel
            out.append(kept)
        for element in elements:
            holder = out
            for ancestor in self.style.ancestors(element):
                attrs = {k: v for k in INHERITED if (v := ancestor.get(k)) is not None}
                holder = ET.SubElement(holder, f"{{{SVG_NS}}}g", attrs)
            holder.append(self._inline(copy.deepcopy(element)))
        return ET.tostring(out, encoding="unicode")

    def _inline(self, element: ET.Element) -> ET.Element:
        """``element`` with its relative pictures embedded as data URIs."""
        for node in element.iter():
            for key in ("href", f"{{{XLINK_NS}}}href"):
                href = node.get(key)
                if href and not href.startswith(("data:", "#", "http:", "https:")):
                    path = (self.base / urllib.parse.unquote(href)).resolve()
                    if path.is_file():
                        mime = "image/svg+xml" if path.suffix == ".svg" else (
                            "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg")
                            else "image/png")  # fmt: skip
                        data = base64.b64encode(path.read_bytes()).decode("ascii")
                        node.set(key, f"data:{mime};base64,{data}")
            for key in list(node.attrib):
                if key.startswith("ph-"):
                    del node.attrib[key]
        return element

    def _mark(self, element: ET.Element) -> None:
        """Record ``element`` and everything in it as drawn by a cell."""
        self.done.update(
            self.index[id(e)] for e in element.iter() if id(e) in self.index
        )

    def _page_background(self, element: ET.Element) -> bool:
        """A plain rectangle under everything, as large as the canvas."""
        box = self.boxes.get(self.index[id(element)])
        return (
            local_name(element.tag) == "rect"
            and box is not None
            and box.w >= self.scene.width - 1
            and box.h >= self.scene.height - 1
        )

    # ------------------------------------------------------------------

    def _xml(self) -> str:
        width, height = self.scene.width, self.scene.height
        by_id = {c.id: c for c in self.cells}
        self.cells.sort(key=lambda c: c.order)
        lines = [
            '<mxfile host="figo">',
            '<diagram id="figo" name="Figure">',
            f'<mxGraphModel dx="{fmt(width)}" dy="{fmt(height)}" grid="0" '
            f'guides="1" page="1" pageScale="1" pageWidth="{fmt(width)}" '
            # Math on: formulas are draw.io's own, typeset when opened.
            f'pageHeight="{fmt(height)}" background="{self.background}" math="1">',
            "<root>",
            '<mxCell id="0"/>',
            '<mxCell id="1" parent="0"/>',
        ]
        lines.extend(_cell_xml(cell, by_id.get(cell.parent)) for cell in self.cells)
        lines += ["</root>", "</mxGraphModel>", "</diagram>", "</mxfile>"]
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Helpers


def _cell_xml(cell: _Cell, parent: _Cell | None) -> str:
    attrs = {
        "id": cell.id,
        "value": cell.value,
        "style": cell.style,
        "parent": cell.parent,
    }
    if cell.edge:
        attrs["edge"] = "1"
        attrs.update(
            {k: v for k, v in (("source", cell.source), ("target", cell.target)) if v}
        )
        points = "".join(
            f'<mxPoint x="{fmt(x)}" y="{fmt(y)}"/>' for x, y in cell.points[1:-1]
        )
        ends = ""
        if cell.points:
            (sx, sy), (tx, ty) = cell.points[0], cell.points[-1]
            ends = (f'<mxPoint x="{fmt(sx)}" y="{fmt(sy)}" as="sourcePoint"/>'
                    f'<mxPoint x="{fmt(tx)}" y="{fmt(ty)}" as="targetPoint"/>')  # fmt: skip
        inner = f'<mxGeometry relative="1" as="geometry">{ends}<Array as="points">{points}</Array></mxGeometry>'
        return f"<mxCell {_attrs(attrs)}>{inner}</mxCell>"
    attrs["vertex"] = "1"
    box = cell.box or BBox(0, 0, 1, 1)
    # A child's box is relative to its parent vertex's; edges' children are labels.
    ox, oy = (
        (parent.box.x, parent.box.y)
        if parent and parent.box and not parent.edge
        else (0, 0)
    )
    geometry = (f'<mxGeometry x="{fmt(box.x - ox)}" y="{fmt(box.y - oy)}" '
                f'width="{fmt(box.w)}" height="{fmt(box.h)}" as="geometry"/>')  # fmt: skip
    return f"<mxCell {_attrs(attrs)}>{geometry}</mxCell>"


def _attrs(attrs: Mapping[str, str]) -> str:
    return " ".join(f'{k}="{html.escape(v, quote=True)}"' for k, v in attrs.items())


def _anchor(kind: str, point: tuple[float, float], cell: _Cell | None) -> str:
    """Where an edge leaves or enters ``cell``, as draw.io's relative 0..1
    point on the cell's box, so the arrow keeps its blueprint position."""
    if cell is None or cell.box is None or cell.box.w <= 0 or cell.box.h <= 0:
        return ""
    box = cell.box
    rx = min(1.0, max(0.0, (point[0] - box.x) / box.w))
    ry = min(1.0, max(0.0, (point[1] - box.y) / box.h))
    return f"{kind}X={fmt(rx)};{kind}Y={fmt(ry)};{kind}Perimeter=0;"
