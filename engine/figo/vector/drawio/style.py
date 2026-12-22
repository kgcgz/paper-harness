"""SVG presentation read as draw.io style, for :mod:`figo.vector.drawio.compile`.

:class:`SvgStyle` answers what an element of a figure looks like (its
inherited attributes, resolved paints and gradients) and says it in
draw.io's style language: a shape's fill and outline, a line's stroke,
dashes, and arrowheads, a text's font. It knows the SVG tree and nothing
of draw.io's cells, which :mod:`figo.vector.drawio.compile` builds.
"""

from __future__ import annotations

import base64
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from collections.abc import Callable

from figo.canvas.geometry import BBox
from figo.canvas.svg import SVG_NS, local_name
from figo.fonts.faces import drawio_font

#: The face draw.io writes text in: Termes's metric twin, on every system.
FONT = "Times New Roman"
#: SVG's ``text-anchor`` as draw.io's ``align``.
ALIGN = {"start": "left", "middle": "center", "end": "right"}
#: Tags that paint a picture as a whole: never taken apart.
PICTURE_TAGS = {"image", "svg", "use"}
_POLYGON_PATH = re.compile(
    r"^\s*M[\d\s.,eE+-]+(?:L[\d\s.,eE+-]+)+Z?\s*$", re.IGNORECASE
)
_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
#: Unicode sub- and superscripts, for a ``<tspan>`` shifted down or up.
_SUB = str.maketrans("0123456789+-=()aehijklmnoprstuvx",
                     "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")  # fmt: skip
_SUP = str.maketrans("0123456789+-=()abdeghijklmnoprstuvwxyzT",
                     "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᵈᵉᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀ")  # fmt: skip


class SvgStyle:
    """The look of the elements of one figure's SVG tree."""

    def __init__(self, root: ET.Element) -> None:
        self.root = root
        self._parents = {child: el for el in root.iter() for child in el}

    # ------------------------------------------------------------------
    # The tree

    def ancestors(self, element: ET.Element) -> list[ET.Element]:
        """The groups around ``element``, outermost first, the root excluded."""
        chain = []
        node = self._parents.get(element)
        while node is not None and node is not self.root:
            chain.append(node)
            node = self._parents.get(node)
        return chain[::-1]

    def nested(self, element: ET.Element) -> bool:
        """Whether ``element`` is part of a picture (an icon's path, a formula's
        glyph): it is drawn with that picture, never on its own."""
        return any(local_name(a.tag) in PICTURE_TAGS for a in self.ancestors(element))

    def transformed(self, element: ET.Element) -> bool:
        return any(e.get("transform") for e in (element, *self.ancestors(element)))

    def inherited(self, element: ET.Element, name: str) -> str | None:
        """A presentation attribute, from the element or the nearest group."""
        for node in (element, *reversed(self.ancestors(element)), self.root):
            if (value := _attribute(node, name)) is not None:
                return value
        return None

    def hidden(self, element: ET.Element) -> bool:
        """Whether the figure paints nothing of ``element``.

        An element (or an ancestor) at opacity 0 or ``display: none`` is
        invisible, and a computed ``visibility: hidden`` or ``collapse``
        hides it unless a nearer element says otherwise. The figure keeps
        invisible text beside a formula, as its words for measuring and
        checks; draw.io draws what the figure shows, so it skips that text
        (see :func:`lines` for a hidden line inside a visible one).
        """
        chain = (element, *reversed(self.ancestors(element)), self.root)
        visibility = None
        for node in chain:
            if (_attribute(node, "display") or "").strip() == "none":
                return True
            if number(_attribute(node, "opacity")) == 0:
                return True
            if visibility is None and (value := _attribute(node, "visibility")):
                visibility = value.strip()
        return visibility in ("hidden", "collapse")

    def paint(self, element: ET.Element, name: str) -> str | None:
        """A ``fill`` or ``stroke`` as a draw.io color; a gradient's first stop."""
        value = self.inherited(element, name)
        if value and value.startswith("url("):
            stops = self._gradient(value)
            return stops[0] if stops else None
        return color(value)

    def _gradient(self, reference: str) -> list[str]:
        target = reference[reference.find("#") + 1 : reference.rfind(")")]
        for element in self.root.iter():
            if element.get("id") == target:
                return [
                    c for stop in element.iter(f"{{{SVG_NS}}}stop")
                    if (c := color(_attribute(stop, "stop-color")))
                ]  # fmt: skip
        return []

    # ------------------------------------------------------------------
    # draw.io styles

    def shape(self, element: ET.Element, box: BBox, origin: tuple[float, float]) -> str:
        """A shape's draw.io style: its outline, fill, and stroke.

        Args:
            box: The shape's measured box, in canvas units.
            origin: The canvas origin in the SVG's user units.
        """
        tag = local_name(element.tag)
        if tag == "rect":
            radius = float(_attribute(element, "rx") or _attribute(element, "ry") or 0)
            outline = (
                f"rounded=1;absoluteArcSize=1;arcSize={fmt(2 * radius)};"
                if radius
                else "rounded=0;"
            )
        elif tag in ("ellipse", "circle"):
            outline = "ellipse;"
        else:
            outline = f"shape=stencil({_stencil(element, box, origin)});"
        fill = self.paint(element, "fill")
        if fill is None and self.inherited(element, "fill") is None:
            fill = "#000000"  # SVG's default fill
        style = outline + f"html=1;fillColor={fill or 'none'};"
        fill_ref = self.inherited(element, "fill") or ""
        if fill_ref.startswith("url("):
            stops = self._gradient(fill_ref)
            if len(stops) > 1:
                style += f"gradientColor={stops[-1]};gradientDirection=south;"
        return style + self.stroke(element)

    def line(self, element: ET.Element) -> str:
        """A line's draw.io style: its stroke, curve, and arrowheads."""
        style = self.stroke(element)
        d = element.get("d") or ""
        if re.search(r"[CcQqSsTtAa]", d):
            style += "curved=1;"
        for end, key in (("end", "marker-end"), ("start", "marker-start")):
            marker = self.inherited(element, key)
            if marker and marker.startswith("url("):
                size = self._marker_size(marker, element)
                style += f"{end}Arrow=block;{end}Fill=1;{end}Size={fmt(size)};"
        return style

    def stroke(self, element: ET.Element) -> str:
        """The stroke's color, width, dashes, and opacity."""
        stroke = self.paint(element, "stroke")
        width = float(self.inherited(element, "stroke-width") or 1)
        style = f"strokeColor={stroke or 'none'};strokeWidth={fmt(width)};"
        dash = self.inherited(element, "stroke-dasharray")
        if dash and dash != "none":
            numbers = [float(n) / max(width, 0.1) for n in _NUMBER.findall(dash)]
            if numbers:
                style += f"dashed=1;dashPattern={' '.join(fmt(n) for n in numbers)};"
        opacity = float(self.inherited(element, "opacity") or 1)
        if opacity < 1:
            style += f"opacity={fmt(opacity * 100)};"
        return style

    def text(self, element: ET.Element, measured_size: float | None) -> str:
        """A ``<text>``'s draw.io style: one plain line in its face's draw.io font.

        Args:
            measured_size: The browser's size, its smallest run's; the text's
                own size wins, since a subscript would make it smaller.
        """
        weight = self.inherited(element, "font-weight") or ""
        italic = (self.inherited(element, "font-style") or "") == "italic"
        bold = weight == "bold" or (weight.isdigit() and int(weight) >= 600)
        anchor = self.inherited(element, "text-anchor") or "start"
        size = number(self.inherited(element, "font-size")) or measured_size or 12
        return (
            "text;html=0;whiteSpace=nowrap;spacing=0;verticalAlign=middle;"
            f"fontFamily={drawio_font(self.inherited(element, 'font-family'))};"
            f"fontSize={fmt(size)};"
            f"fontColor={color(self.inherited(element, 'fill')) or '#000000'};"
            f"fontStyle={int(bold) + 2 * int(italic)};"
            f"align={ALIGN.get(anchor, 'left')};"
        )

    def _marker_size(self, reference: str, line: ET.Element) -> float:
        """draw.io's size for an arrowhead drawn by an SVG marker. A marker is
        sized in the line's widths unless it says ``userSpaceOnUse``; draw.io's
        block head looks alike at about 0.6 of the marker's box."""
        target = reference[reference.find("#") + 1 : reference.rfind(")")]
        for marker in self.root.iter(f"{{{SVG_NS}}}marker"):
            if marker.get("id") == target:
                size = float(marker.get("markerWidth") or 3)  # SVG's default
                if marker.get("markerUnits") != "userSpaceOnUse":
                    size *= float(self.inherited(line, "stroke-width") or 1)
                return size * 0.6
        return 6.0


# ---------------------------------------------------------------------------
# Values


def drawable(element: ET.Element) -> bool:
    """Whether draw.io can draw this shape as an editable shape of its own."""
    tag = local_name(element.tag)
    if tag in ("rect", "ellipse", "circle"):
        return True
    if tag == "polygon":
        return True
    return tag == "path" and bool(_POLYGON_PATH.match(element.get("d") or ""))


def lines(
    text: ET.Element, hidden: Callable[[ET.Element], bool] | None = None
) -> list[str]:
    """The lines of a ``<text>``: a ``<tspan>`` placed with ``x`` or ``y``
    starts a line; one shifted with ``dy`` alone is a sub- or superscript,
    written with Unicode's sub- and superscript letters where they exist.

    A ``hidden`` predicate skips an invisible ``<tspan>`` (and keeps its tail):
    the figure hides a fallback line beside its visible text for measuring.
    """
    found = [text.text or ""]
    for span in text:
        if not isinstance(span.tag, str):
            continue
        if hidden is not None and hidden(span):
            found[-1] += span.tail or ""
            continue
        content = "".join(span.itertext())
        if span.get("x") is not None or span.get("y") is not None:
            found.append(content)
        else:
            shift = number(span.get("dy")) or 0
            table = _SUB if shift > 0 else _SUP if shift < 0 else None
            found[-1] += content.translate(table) if table else content
        found[-1] += span.tail or ""
    return [" ".join(line.split()) for line in found if line.strip()] or [""]


def number(value: str | None) -> float | None:
    """The number an attribute starts with (``"13"``, ``"13px"``), or ``None``."""
    found = _NUMBER.match(value.strip()) if value else None
    return float(found.group(0)) if found else None


def color(value: str | None) -> str | None:
    """A draw.io color for an SVG paint, or ``None`` for none."""
    if value is None:
        return None
    value = value.strip()
    if value in ("none", "transparent", "") or value.startswith("url("):
        return None
    if re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        return "#" + "".join(c * 2 for c in value[1:])
    return value


def fmt(value: float) -> str:
    """A number as draw.io writes it: at most two decimals, no trailing zeros."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _attribute(element: ET.Element, name: str) -> str | None:
    """A presentation attribute, from ``style`` first, as CSS ranks it."""
    for item in (element.get("style") or "").split(";"):
        key, _, value = item.partition(":")
        if key.strip() == name and value.strip():
            return value.strip()
    return element.get(name)


def _stencil(element: ET.Element, box: BBox, origin: tuple[float, float]) -> str:
    """A straight-sided shape as a draw.io stencil, in the units of its box."""
    if local_name(element.tag) == "polygon":
        numbers = [float(n) for n in _NUMBER.findall(element.get("points") or "")]
    else:
        numbers = [float(n) for n in _NUMBER.findall(element.get("d") or "")]
    points = list(zip(numbers[0::2], numbers[1::2], strict=False))
    x0, y0 = box.x + origin[0], box.y + origin[1]
    w, h = max(box.w, 1e-6), max(box.h, 1e-6)
    steps = "".join(
        f'<{"move" if n == 0 else "line"} x="{fmt(x - x0)}" y="{fmt(y - y0)}"/>'
        for n, (x, y) in enumerate(points)
    )
    xml = (f'<shape w="{fmt(w)}" h="{fmt(h)}" aspect="variable" strokewidth="inherit">'
           f"<foreground><path>{steps}<close/></path><fillstroke/></foreground></shape>")  # fmt: skip
    # draw.io's own encoding: raw deflate of the URI-encoded XML, in base64.
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    raw = compressor.compress(urllib.parse.quote(xml, safe="-_.!~*'()").encode("ascii"))
    return base64.b64encode(raw + compressor.flush()).decode("ascii")
