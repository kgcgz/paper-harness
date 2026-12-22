"""Icons as safe, self-contained SVG: what may stay, and how it is rewritten.

Icon files are untrusted and come from many editors (Inkscape, Illustrator,
Figma, hand-written sets). :func:`clean_icon` keeps what draws (shapes,
gradients, clip paths, masks, local ``<use>``) and drops what loads, runs,
or depends on fonts (scripts, links, images, foreign content, text). Paint
given by CSS is moved onto the elements first:

- ``style="fill:#f00;stroke:none"`` becomes ``fill`` and ``stroke`` attributes;
- a ``<style>`` sheet's class rules (``.cls-1{fill:#f00}``, the form editors
  export) are applied to the elements that carry the class. Other selectors
  are dropped; the build's render check (:mod:`figo.assets.icon_build`)
  rejects an icon whose look depended on them.

References stay inside the icon: ``url(#id)`` and ``href="#id"`` only, and
:func:`scope_ids` prefixes every id when the icon is placed, so two icons in
one figure never share a gradient by accident.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from figo.canvas.svg import SVG_NS, local_name

XLINK_NS = "http://www.w3.org/1999/xlink"
#: Elements an icon may hold. ``switch`` (Illustrator's wrapper) is unwrapped.
ELEMENTS = {
    "svg", "g", "path", "circle", "ellipse", "line", "polyline", "polygon",
    "rect", "defs", "linearGradient", "radialGradient", "stop", "clipPath",
    "mask", "use", "symbol",
}  # fmt: skip
#: Attributes kept: geometry, paint, and the local references paint needs.
ATTRIBUTES = {
    "id", "viewBox", "d", "cx", "cy", "r", "rx", "ry", "x", "y", "x1", "y1",
    "x2", "y2", "fx", "fy", "width", "height", "points", "transform",
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width",
    "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit",
    "stroke-dasharray", "stroke-dashoffset", "clip-rule", "clip-path", "mask",
    "opacity", "offset", "stop-color", "stop-opacity", "gradientUnits",
    "gradientTransform", "spreadMethod", "clipPathUnits", "maskUnits",
    "maskContentUnits", "href", "preserveAspectRatio", "display", "visibility",
}  # fmt: skip
#: Properties a ``style`` may set, as attributes of the same name.
STYLE_PROPERTIES = ATTRIBUTES - {"id", "viewBox", "d", "points", "href", "transform"}
#: Only references into the icon itself.
LOCAL_URL = re.compile(r"url\(\s*['\"]?#([^'\")\s]+)['\"]?\s*\)")
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _declarations(text: str) -> dict[str, str]:
    """``fill:#f00; stroke:none`` as a dict, only properties that paint."""
    found = {}
    for part in text.split(";"):
        key, _, value = part.partition(":")
        key, value = key.strip(), value.strip()
        if key in STYLE_PROPERTIES and value and "!" not in value:
            found[key] = value
    return found


def _class_rules(root: ET.Element) -> dict[str, dict[str, str]]:
    """Declarations by class name from the icon's ``<style>`` sheets."""
    rules: dict[str, dict[str, str]] = {}
    for element in root.iter():
        if local_name(element.tag) != "style" or not element.text:
            continue
        sheet = re.sub(r"/\*.*?\*/", "", element.text, flags=re.DOTALL)
        for selectors, body in _RULE.findall(sheet):
            for selector in selectors.split(","):
                selector = selector.strip()
                if re.fullmatch(r"\.[A-Za-z0-9_-]+", selector):
                    rules.setdefault(selector[1:], {}).update(_declarations(body))
    return rules


def _safe(key: str, value: str) -> bool:
    """A kept value references nothing outside the icon."""
    if key == "href":
        return value.startswith("#")
    if "url(" in value:
        return all(
            LOCAL_URL.fullmatch(part.strip())
            for part in re.findall(r"url\([^)]*\)", value)
        )
    return "javascript:" not in value.lower()


def _copy(element: ET.Element, rules: dict[str, dict[str, str]]) -> list[ET.Element]:
    """``element`` cleaned, as a list: an unwrapped or dropped one gives its
    children or nothing."""
    name = local_name(element.tag)
    if name == "switch":
        return [c for child in element for c in _copy(child, rules)]
    if name not in ELEMENTS or (
        element.tag.startswith("{") and not element.tag.startswith(f"{{{SVG_NS}}}")
    ):
        return []
    copy = ET.Element(f"{{{SVG_NS}}}{name}")
    paint: dict[str, str] = {}
    # Presentation attributes first; class rules over them; inline style last,
    # as CSS ranks them.
    for key, value in element.attrib.items():
        key = "href" if key == f"{{{XLINK_NS}}}href" else key
        if key in ATTRIBUTES:
            paint[key] = value
    for cls in element.get("class", "").split():
        paint.update(rules.get(cls, {}))
    paint.update(_declarations(element.get("style", "")))
    for key, value in paint.items():
        if _safe(key, value):
            copy.set(key, value)
    for child in element:
        copy.extend(_copy(child, rules))
    return [copy]


def clean_icon(svg: str) -> ET.Element:
    """The icon's root ``<svg>``, cleaned (see the module docstring).

    Raises:
        ValueError: If ``svg`` is not an SVG document or draws nothing.
    """
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError(f"the icon is not SVG: {exc}") from exc
    if local_name(root.tag) != "svg":
        raise ValueError("the icon is not SVG")
    (clean,) = _copy(root, _class_rules(root))
    if not any(local_name(e.tag) not in {"svg", "g", "defs"} for e in clean.iter()):
        raise ValueError("the icon draws nothing")
    if "viewBox" not in clean.attrib:
        width, height = (_number(root.get(k)) for k in ("width", "height"))
        if not width or not height:
            raise ValueError("the icon has no viewBox and no size")
        clean.set("viewBox", f"0 0 {width:g} {height:g}")
    return clean


def _number(text: str | None) -> float | None:
    match = re.match(r"\s*([0-9.]+)", text or "")
    return float(match.group(1)) if match else None


def scope_ids(root: ET.Element, prefix: str) -> None:
    """Prefix every id in ``root`` and every local reference to one, in place."""
    ids = {e.get("id") for e in root.iter() if e.get("id")}
    if not ids:
        return
    for element in root.iter():
        if (value := element.get("id")) in ids:
            element.set("id", f"{prefix}-{value}")
        for key, value in list(element.attrib.items()):
            if key == "href" and value[1:] in ids:
                element.set(key, f"#{prefix}-{value[1:]}")
            elif "url(" in value:
                element.set(
                    key,
                    LOCAL_URL.sub(
                        lambda m: (
                            f"url(#{prefix}-{m.group(1)})"
                            if m.group(1) in ids
                            else m.group(0)
                        ),
                        value,
                    ),
                )


def serialize(root: ET.Element) -> str:
    """``root`` as SVG text with the SVG namespace as the default one."""
    ET.register_namespace("", SVG_NS)
    return ET.tostring(root, encoding="unicode")
