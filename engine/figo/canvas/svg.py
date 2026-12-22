"""SVG source to scene: annotations from the source, geometry from the browser.

The parser follows the representation contract in ``docs/representation.md``:
elements carrying ``ph-role`` plus a stable ``id`` become semantic
objects (nodes, edges, groups, labels); any other element with an ``id``
becomes a plain ``element`` object so diffs still track it.

The source supplies only structure: roles, IDs, labels, ownership, edge
endpoints by ID, and text content. Every coordinate, box, and font size comes
from the browser (:mod:`figo.canvas.render`): :func:`annotate_indices`
tags every element with ``ph-idx`` in a copy of the source, the browser
measures that copy, and :func:`parse_svg` maps the measurements back to the
elements by index.

Each element's *owner* is its nearest ancestor that carries both a role and an
id, unless the element names its owner itself with ``ph-owner``: then it
counts as nested in that object wherever it is drawn. That lets text sit in
a top layer, above every picture and arrow, and still belong to its node.
Ownership gives an object its ``parent``, its directly owned text (the
fallback label), and its default frame (see :func:`_frame_of`).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import reduce
from typing import TYPE_CHECKING

from figo.canvas.geometry import BBox
from figo.canvas.scene import (
    EDGE_ROLES,
    FRAMED_ROLES,
    Scene,
    SceneObject,
    TextRun,
)

if TYPE_CHECKING:
    from figo.canvas.render import Measured

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
#: Maps browser measurements back to elements (see :func:`annotate_indices`).
INDEX_ATTR = "ph-idx"
ROLE_ATTR = "ph-role"
#: Names the object an element belongs to when it is drawn outside it.
OWNER_ATTR = "ph-owner"

# Register the usual prefixes so serialize() writes SVG as the default
# namespace and uses xlink:, inkscape:, sodipodi: instead of ns0:, ns1:, ...
for _prefix, _uri in {
    "": SVG_NS,
    "xlink": XLINK_NS,
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
}.items():
    ET.register_namespace(_prefix, _uri)

#: Elements that never draw where they appear (definitions, resources,
#: metadata). Their subtrees are skipped, so IDs inside them are not objects.
NON_RENDERED = {
    "defs", "marker", "clipPath", "mask", "pattern", "linearGradient",
    "radialGradient", "symbol", "style", "script", "title", "desc",
    "metadata", "filter",
}  # fmt: skip
#: Shapes that can be an object's frame: the outline its content stays inside.
FRAME_TAGS = {"rect", "circle", "ellipse", "polygon", "path"}
#: Presentation attributes copied into ``SceneObject.attrs``; diffs report a
#: change to any of them as ``style``. Declarations inside a ``style``
#: attribute are not compared.
KEPT_ATTRS = (
    "fill",
    "stroke",
    "stroke-width",
    "stroke-dasharray",
    "font-size",
    "font-weight",
    "opacity",
    "class",
)

_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
#: CSS px per unit of absolute lengths (96 px per inch).
_UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4,
          "cm": 96 / 2.54, "in": 96.0}  # fmt: skip


class SvgParseError(ValueError):
    """The source is not well-formed SVG."""


def local_name(tag: str) -> str:
    """Strip an XML namespace from a tag name."""
    return tag.rsplit("}", 1)[-1]


def parse_tree(text: str) -> ET.Element:
    """Parse SVG text into an element tree, keeping comments.

    Semantic edits (``figo/figure/object_tools.py``) write the tree back with
    :func:`serialize`, so keeping comments preserves the author's notes.
    """
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    try:
        root = ET.fromstring(text, parser=parser)
    except ET.ParseError as exc:
        raise SvgParseError(f"XML parse error: {exc}") from exc
    if not isinstance(root.tag, str) or local_name(root.tag) != "svg":
        raise SvgParseError("the root element must be <svg>")
    return root


def iter_elements(root: ET.Element) -> Iterator[ET.Element]:
    """Yield elements in document order, skipping comments and processing instructions."""
    for element in root.iter():
        if isinstance(element.tag, str):
            yield element


def serialize(root: ET.Element) -> str:
    """Serialize a tree back to SVG text."""
    return ET.tostring(root, encoding="unicode") + "\n"


def annotate_indices(text: str) -> str:
    """Return a copy of the source with ``ph-idx`` on every element.

    Indices follow :func:`iter_elements` order, the same order
    :func:`parse_svg` numbers elements in, so a measurement taken on the
    annotated copy belongs to the element with that index in the original.
    """
    root = parse_tree(text)
    for index, element in enumerate(iter_elements(root)):
        element.set(INDEX_ATTR, str(index))
    return serialize(root)


def sub_element(parent: ET.Element, tag: str, **attributes: object) -> ET.Element:
    """Append an SVG element; keyword names use ``_`` for ``-`` (``stroke_width``).

    Values are stringified, so callers pass numbers as they are.
    """
    return ET.SubElement(
        parent,
        f"{{{SVG_NS}}}{tag}",
        {key.replace("_", "-"): str(value) for key, value in attributes.items()},
    )


def find_by_id(root: ET.Element, element_id: str) -> ET.Element | None:
    """Return the first element with the given ``id``."""
    for element in iter_elements(root):
        if element.get("id") == element_id:
            return element
    return None


def svg_number(value: float) -> str:
    """A coordinate or size as figo writes it: one decimal at most."""
    return f"{round(value, 1):g}"


def length(value: str | None) -> float | None:
    """An absolute SVG length in CSS px; ``None`` if missing, relative, or invalid."""
    if value is None:
        return None
    value = value.strip()
    match = _NUMBER.match(value)
    unit = value[match.end() :].strip() if match else ""
    if not match or unit not in _UNITS:
        return None
    return float(match.group(0)) * _UNITS[unit]


def canvas_box(root: ET.Element) -> tuple[BBox, list[str]]:
    """Return the canvas in user units, plus warnings about how it was found.

    A valid ``viewBox`` wins: it defines the user coordinate system, while
    ``width`` and ``height`` only size the viewport. Without either, the box
    is empty and a warning says so.
    """
    warnings: list[str] = []
    if view_box := root.get("viewBox"):
        values = [float(v) for v in _NUMBER.findall(view_box)]
        if len(values) == 4 and values[2] > 0 and values[3] > 0:
            return BBox(*values), warnings
        warnings.append(f"invalid viewBox {view_box!r}")
    width, height = length(root.get("width")), length(root.get("height"))
    if width and height:
        return BBox(0.0, 0.0, width, height), warnings
    warnings.append("canvas size unknown: set viewBox (preferred) or width and height")
    return BBox(0.0, 0.0, 0.0, 0.0), warnings


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


@dataclass
class _Info:
    """What the parser knows about one rendered element."""

    #: Position in :func:`iter_elements` order, equal to the ``ph-idx``.
    index: int
    element: ET.Element
    tag: str
    #: Nearest ancestor (excluding self) that carries a role and an id.
    owner: str | None
    #: IDs of this element and all its ancestors that have one.
    chain: tuple[str, ...]
    #: Collapsed text of a ``<text>`` element, its lines joined with " / ".
    text: str | None
    #: Browser measurements, in canvas coordinates.
    box: BBox | None = None
    font_size: float | None = None
    ends: tuple[tuple[float, float], tuple[float, float]] | None = None
    points: tuple[tuple[float, float], ...] | None = None
    #: For basic shapes, whether they paint a fill or a stroke.
    paint: bool | None = None


def parse_svg(text: str, measured: Mapping[int, Measured]) -> Scene:
    """Build the scene of an SVG source from its browser measurements.

    Args:
        text: SVG source.
        measured: Browser measurements keyed by element index (see
            :func:`annotate_indices`), in the root's user units.

    Returns:
        The scene in canvas coordinates (origin at the viewBox origin).

    Raises:
        SvgParseError: If the source is not well-formed SVG.
    """
    root = parse_tree(text)
    canvas, warnings = canvas_box(root)
    infos = _collect(root)
    # Measurements are in root user units (viewBox coordinates). Scene
    # coordinates put the viewBox origin at (0, 0): with viewBox "-50 -50 W H",
    # objects, checks, and diffs still work in 0..W x 0..H.
    for info in infos:
        if (item := measured.get(info.index)) is None:
            continue
        if item.box is not None:
            info.box = BBox(
                item.box.x - canvas.x, item.box.y - canvas.y, item.box.w, item.box.h
            )
        info.font_size = item.font_size
        if item.ends is not None:
            info.ends = tuple((x - canvas.x, y - canvas.y) for x, y in item.ends)  # type: ignore[assignment]
        if item.points is not None:
            info.points = tuple((x - canvas.x, y - canvas.y) for x, y in item.points)
        info.paint = item.paint
    scene = Scene(width=canvas.w, height=canvas.h, warnings=warnings)
    _build_objects(scene, infos)
    return scene


def owners(root: ET.Element) -> dict[int, tuple[ET.Element, str | None]]:
    """Every rendered element by index (``ph-idx``), with the object that owns
    it: the nearest ancestor with a role and an id, or the object its
    ``ph-owner`` names. The same rule :func:`parse_svg` builds the scene by."""
    return {info.index: (info.element, info.owner) for info in _collect(root)}


def _collect(root: ET.Element) -> list[_Info]:
    """Walk the rendered tree in document order and describe every element."""
    indices = {id(element): i for i, element in enumerate(iter_elements(root))}
    infos: list[_Info] = []
    #: Each id's chain of enclosing ids, for elements that name their owner.
    chains: dict[str, tuple[str, ...]] = {}

    def visit(element: ET.Element, owner: str | None, chain: tuple[str, ...]) -> None:
        if not isinstance(element.tag, str):
            return
        tag = local_name(element.tag)
        if tag in NON_RENDERED:
            return
        if logical := element.get(OWNER_ATTR):
            # Drawn elsewhere (a top text layer), nested in ``logical``. Its
            # owner precedes it in document order, so its chain is known.
            owner, chain = logical, chains.get(logical, (logical,))
        element_id = element.get("id")
        own_chain = (*chain, element_id) if element_id else chain
        if element_id:
            chains.setdefault(element_id, own_chain)
        infos.append(
            _Info(
                index=indices[id(element)],
                element=element,
                tag=tag,
                owner=owner,
                chain=own_chain,
                text=_text_content(element) if tag == "text" else None,
            )
        )
        # Only elements with both a role and an id own their descendants;
        # elements with just an id are transparent to ownership.
        child_owner = element_id if (element_id and element.get(ROLE_ATTR)) else owner
        # <tspan> children belong to their <text>: they never become objects or
        # text runs of their own, and the browser measures the whole <text>.
        if tag == "text":
            return
        for child in element:
            visit(child, child_owner, own_chain)

    visit(root, None, ())
    return infos


def _text_content(element: ET.Element) -> str | None:
    """Whitespace-collapsed text of a ``<text>``; a ``<tspan>`` with ``x``, ``y``,
    or ``dy`` starts a new line, and lines are joined with " / "."""
    lines = [element.text or ""]
    for child in element:
        if not isinstance(child.tag, str):
            continue
        content = "".join(child.itertext())
        if any(child.get(key) is not None for key in ("x", "y", "dy")):
            lines.append(content)
        else:
            lines[-1] += content
        lines[-1] += child.tail or ""
    texts = [" ".join(line.split()) for line in lines]
    return " / ".join(t for t in texts if t) or None


def _build_objects(scene: Scene, infos: list[_Info]) -> None:
    """Fill ``scene`` with objects, text runs, frames, and edge endpoints."""
    _add_objects(scene, infos)
    _add_texts(scene, infos)
    roles = {obj.id: obj.role for obj in scene.objects.values()}
    own_texts: dict[str, list[str]] = {}
    for run in scene.texts:
        if run.owner:
            own_texts.setdefault(run.owner, []).append(run.text)
    for obj in scene.objects.values():
        if obj.label is None and obj.id in own_texts:
            # Derive labels from directly owned text only, not from nested objects.
            obj.label = " ".join(own_texts[obj.id])
        if obj.role in (*FRAMED_ROLES, "group", "legend"):
            obj.frame = _frame_of(obj, infos, roles)
        if obj.role in EDGE_ROLES:
            _add_route(obj, [info for info in infos if obj.id in info.chain])


def _add_objects(scene: Scene, infos: list[_Info]) -> None:
    """One object per id, defined by the first element that has it; the assets."""
    counts: Counter[str] = Counter()
    for info in infos:
        if info.tag == "image":
            href = info.element.get("href") or info.element.get(f"{{{XLINK_NS}}}href")
            if href:
                scene.assets.append(href)
        element_id = info.element.get("id")
        role = info.element.get(ROLE_ATTR)
        if role and not element_id:
            # Not addressable; the semantic_ids check reports these.
            scene.unnamed_semantic.append(f"<{info.tag}> #{info.index}")
            continue
        if not element_id:
            continue
        # Later elements with the same id are only listed in duplicate_ids.
        counts[element_id] += 1
        if counts[element_id] > 1:
            continue
        scene.objects[element_id] = SceneObject(
            id=element_id,
            role=role or "element",
            tag=info.tag,
            # <svg> elements measure as their viewport, not as drawn content.
            bbox=info.box if info.tag != "svg" else None,
            parent=info.owner,
            label=info.element.get("ph-label"),
            source=info.element.get("ph-source"),
            edge_from=info.element.get("ph-from"),
            edge_to=info.element.get("ph-to"),
            attrs={k: v for k in KEPT_ATTRS if (v := info.element.get(k)) is not None},
            element_index=info.index,
        )
    scene.duplicate_ids = sorted(i for i, n in counts.items() if n > 1)


def _add_texts(scene: Scene, infos: list[_Info]) -> None:
    """A text run per ``<text>``; every enclosing object collects its text."""
    for info in infos:
        if info.tag != "text" or not info.text:
            continue
        scene.texts.append(
            TextRun(
                text=info.text,
                bbox=info.box,
                font_size=info.font_size,
                owner=info.owner,
                element_index=info.index,
            )
        )
        for object_id in info.chain:
            if (obj := scene.objects.get(object_id)) is not None:
                obj.texts.append(info.text)


def _add_route(obj: SceneObject, inside: list[_Info]) -> None:
    """An edge's ends and route, from the first line-like shape inside it in
    document order, and the markers of everything inside it."""
    line = next((info for info in inside if info.ends), None)
    if line is not None:
        obj.endpoints = line.ends
        obj.route = list(line.points or line.ends or ())
    obj.markers = [
        marker
        for info in inside
        for key in ("marker-start", "marker-end")
        if (marker := info.element.get(key))
    ]


def _frame_of(
    obj: SceneObject, infos: list[_Info], roles: Mapping[str, str]
) -> BBox | None:
    """The box the checks measure ``obj`` by: its frame shape's box, or, when
    that shape paints nothing, the box of what the object does paint.

    The frame shape is, in order of preference: the first element marked
    ``ph-frame`` that the object owns itself, the object's own element when it
    is a shape, then the first shape without a role that the object directly
    owns.

    A ``ph-frame`` inside a nested object marks that object's frame, never
    its container's: a group whose member has a shadow would otherwise take
    the member's frame as its own, and every other member would stick out.

    An unpainted frame (a component the blueprint draws without a box) is
    invisible to a reader, so it cannot be what overlap, overflow, and anchor
    checks judge: resizing it would change their verdicts without changing
    the figure. Such an object is measured by what it paints instead.
    """
    frame = _frame_shape(obj, infos)
    if frame is None or frame.paint is not False:
        return frame.box if frame is not None else None
    return _painted_box(obj, infos, roles, frame) or frame.box


def _frame_shape(obj: SceneObject, infos: list[_Info]) -> _Info | None:
    """The element that frames ``obj`` (see :func:`_frame_of`)."""
    for info in infos:
        if (
            info.owner == obj.id
            and info.element.get("ph-frame") is not None
            and info.box
        ):
            return info
    own = next((info for info in infos if info.index == obj.element_index), None)
    if own is not None and own.tag in FRAME_TAGS:
        return own if own.box is not None else None
    for info in infos:
        if (
            info.owner == obj.id
            and info.tag in FRAME_TAGS
            and info.box is not None
            and info.element.get(ROLE_ATTR) is None
        ):
            return info
    return None


#: Elements that paint wherever they render: text, pictures, glyphs, and
#: formulas (an inner ``<svg>``). Shapes paint only if the probe says so.
_PAINTING_TAGS = {"text", "image", "use", "svg"}


def _painted_box(
    obj: SceneObject, infos: list[_Info], roles: Mapping[str, str], frame: _Info
) -> BBox | None:
    """Union of the boxes of everything ``obj`` paints, nested objects
    included but not edges, labels, or titles (an arrow drawn inside a group
    is not the group; a caption beside a node is not its body); ``None`` if
    it paints nothing."""
    boxes = [
        info.box
        for info in infos
        if info is not frame
        and info.box is not None
        and obj.id in info.chain
        and info.index != obj.element_index
        and not any(
            roles.get(i) in (*EDGE_ROLES, "label", "title")
            for i in info.chain[info.chain.index(obj.id) + 1 :]
        )
        and (info.tag in _PAINTING_TAGS or info.paint)
    ]
    if not boxes:
        return None
    return reduce(BBox.union, boxes)
