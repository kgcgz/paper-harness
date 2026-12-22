"""draw.io's own engine, in the renderer's Chromium (``docs/drawio.md``).

draw.io's viewer (``figo/vector/drawio/viewer/``, pinned by version and SHA-256) carries
draw.io's graph engine. Running it lets figo ask draw.io itself where things
go instead of re-deriving its rules: :func:`attach_labels` hangs each edge's
label on the edge with draw.io's own geometry (``engine.js``),
:func:`fit_formulas` sizes each formula by what draw.io's MathJax makes of
it, and :func:`render` draws a whole export, as
:mod:`figo.vector.drawio.compare` compares it with the figure.

diagrams.net serves only its current viewer and MathJax build, at addresses
without a version, so the package keeps copies: every install works offline,
at the same version. ``figo/vector/drawio/viewer/README.md`` says how to move
to a newer one.
"""

from __future__ import annotations

import html
import json
import math
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from figo.canvas.geometry import BBox
from figo.canvas.render import Renderer
from figo.utils.io import sha256
from figo.vector.drawio.style import fmt

#: The style key :mod:`figo.vector.drawio.compile` marks an edge's label with.
EDGE_KEY = "figoEdge"
SCRIPT = Path(__file__).with_name("engine.js")


@dataclass(frozen=True)
class Viewer:
    version: str
    path: Path
    sha256: str


VENDOR = Path(__file__).resolve().parent / "viewer"
VIEWER = Viewer(
    version="32.7.5",
    path=VENDOR / "viewer-static.min.js",
    sha256="e6223a15cdd7df2012b618102456360747844c6c7e8f2c7be692bb4b4eea541f",
)
#: The MathJax the viewer typesets formulas with: draw.io's build (MathJax
#: 4.1.3 with its fonts), which the viewer loads from ``DRAW_MATH_URL``.
MATHJAX = Viewer(
    version="4.1.3",
    path=VENDOR / "drawio-mathjax.min.js",
    sha256="335bd61e5213d844d17e28bffa605ab22c7a7189526d07832687f3b93d9c0569",
)


def viewer_script(viewer: Viewer = VIEWER) -> Path:
    """A pinned script in the checkout: the viewer, or MathJax.

    Raises:
        ValueError: If it is missing or not the pinned version.
    """
    if not viewer.path.is_file():
        raise ValueError(f"draw.io's {viewer.path.name} is missing: {viewer.path}")
    if sha256(viewer.path.read_bytes()) != viewer.sha256:
        raise ValueError(
            f"{viewer.path} is not version {viewer.version}: its SHA-256 differs "
            "from the pin in figo/vector/drawio/engine.py (figo/vector/drawio/viewer/README.md)"
        )
    return viewer.path


def page(body: str = "") -> str:
    """An HTML page with draw.io's engine and figo's functions on it, then
    ``body``; formulas are typeset with the checkout's MathJax, offline.

    Raises:
        ValueError: If the viewer or MathJax is not the pinned one.
    """
    math = viewer_script(MATHJAX).parent.as_uri()
    scripts = "".join(
        f"<script src='{path.as_uri()}'></script>" for path in (viewer_script(), SCRIPT)
    )
    return (
        "<!doctype html><html><body style='margin:0;background:#fff'>"
        f"<script>window.DRAW_MATH_URL = {json.dumps(math)};</script>"
        f"{body}{scripts}</body></html>"
    )


def attach_labels(renderer: Renderer, drawio: str) -> str:
    """``drawio`` with each label marked ``figoEdge`` hung on its edge where it
    sits, by draw.io's own geometry, so it travels with the edge; unchanged
    if the engine cannot run (the labels then stay where they are, free)."""
    if f"{EDGE_KEY}=" not in drawio:
        return drawio
    try:
        html = page()
    except ValueError:
        return drawio
    with tempfile.TemporaryDirectory() as scratch:
        placed = renderer.evaluate_page(
            html, "xml => figoAttachLabels(xml)", drawio, base_dir=Path(scratch),
            ready="typeof figoAttachLabels === 'function'",
        )  # fmt: skip
    if not placed:
        return drawio
    root = ET.fromstring(drawio)
    for cell in root.iter("mxCell"):
        where = placed.get(cell.get("id") or "")
        if where is None:
            continue
        geometry = cell.find("mxGeometry")
        assert geometry is not None  # a label cell the page attached has its box
        width, height = geometry.get("width"), geometry.get("height")
        cell.set("parent", where["edge"])
        cell.set("connectable", "0")
        cell.set("style", _without(cell.get("style") or "", EDGE_KEY))
        cell.remove(geometry)
        geometry = ET.SubElement(cell, "mxGeometry", {
            "x": fmt(where["x"]), "relative": "1", "width": width or "1",
            "height": height or "1", "as": "geometry",
        })  # fmt: skip
        ET.SubElement(geometry, "mxPoint", {
            "x": fmt(where["dx"]), "y": fmt(where["dy"]), "as": "offset",
        })  # fmt: skip
    return ET.tostring(root, encoding="unicode") + "\n"


def _without(style: str, key: str) -> str:
    return "".join(
        f"{item};"
        for item in style.split(";")
        if item and not item.startswith(f"{key}=")
    )


#: The color of the mark :func:`render` puts at the canvas origin.
MARK = "#fe01fe"


def render(
    renderer: Renderer, drawio: str, size: tuple[float, float]
) -> tuple[bytes, list[list[float]]] | None:
    """The export as draw.io's viewer draws it, formulas typeset, cropped to
    the canvas, with the boxes of the formulas MathJax typeset (``x, y, w, h``
    on the canvas); ``None`` if the viewer never finished.

    The viewer draws a diagram from the top-left corner of all it paints,
    which a title's text may push above or left of the canvas. So this copy
    carries a one-unit mark at the canvas origin, and the screenshot starts
    where the mark lands.

    Raises:
        ValueError: If the viewer or MathJax is not the pinned one.
    """
    mark = (
        f'<mxCell id="figo-origin" style="fillColor={MARK};strokeColor=none;" '
        'vertex="1" parent="1"><mxGeometry width="1" height="1" as="geometry"/></mxCell>'
    )
    # After the default layer: written `parent="0"/>` or, re-serialized, `parent="0" />`.
    drawio = re.sub(
        r'(<mxCell id="1" parent="0"\s*/>)',
        lambda m: m.group(1) + mark,
        drawio,
        count=1,
    )
    pictures = drawio.count("shape=image;")
    formulas = len(re.findall(r'<mxCell id="formula-', drawio))
    config = {"xml": drawio, "toolbar": "", "nav": False, "resize": False,
              "lightbox": False, "border": 0}  # fmt: skip
    diagram = f"<div class='mxgraph' data-mxgraph=\"{html.escape(json.dumps(config))}\"></div>"
    # Ready once the diagram is drawn with every picture and every formula
    # typeset (MathJax replaces a formula's text with an mjx-container).
    ready = (
        "(() => { const svg = document.querySelector('.mxgraph svg');"
        f" return !!svg && svg.querySelectorAll('image').length >= {pictures}"
        f" && svg.querySelectorAll('mjx-container').length >= {formulas}; }})()"
    )
    origin = (
        f"(() => {{ const r = document.querySelector('.mxgraph svg [fill=\"{MARK}\"]')"
        ".getBoundingClientRect(); return [r.x + scrollX, r.y + scrollY]; })()"
    )
    # Each typeset formula's box against the origin mark.
    boxes = (
        f"(() => {{ const o = document.querySelector('.mxgraph svg [fill=\"{MARK}\"]')"
        ".getBoundingClientRect();"
        " return [...document.querySelectorAll('.mxgraph svg mjx-container > svg')]"
        ".map(m => { const r = m.getBoundingClientRect();"
        " return [r.x - o.x, r.y - o.y, r.width, r.height]; }); })()"
    )
    # The page links the scripts by absolute URLs, so it is written apart
    # from the checkout.
    html_page = page(diagram)
    with tempfile.TemporaryDirectory() as scratch:
        return renderer.screenshot_page(
            html_page, base_dir=Path(scratch), width=round(size[0]),
            height=round(size[1]), ready=ready, origin=origin, measure=boxes,
        )  # fmt: skip


def formula_boxes(drawio: str) -> list[BBox]:
    """The canvas boxes of the export's formula cells: where the figure has them."""
    cells = {c.get("id"): c for c in ET.fromstring(drawio).iter("mxCell")}

    def corner(cell_id: str | None) -> tuple[float, float]:
        """A vertex's top-left corner on the canvas: its parents' plus its own."""
        cell = cells.get(cell_id or "")
        if cell is None:
            return 0.0, 0.0
        geometry = cell.find("mxGeometry")
        if geometry is None or cell.get("vertex") != "1":
            return 0.0, 0.0
        x, y = corner(cell.get("parent"))
        return x + float(geometry.get("x", 0)), y + float(geometry.get("y", 0))

    boxes = []
    for cell_id, cell in cells.items():
        geometry = cell.find("mxGeometry")
        if cell_id and cell_id.startswith("formula-") and geometry is not None:
            x, y = corner(cell_id)
            boxes.append(BBox(x, y, float(geometry.get("width", 0)),
                              float(geometry.get("height", 0))))  # fmt: skip
    return boxes


def fit_formulas(renderer: Renderer, drawio: str, size: tuple[float, float]) -> str:
    """``drawio`` with each formula's font size set so that draw.io's MathJax
    typesets it as tall as the figure's (its cell's box).

    A formula's box holds its accents, fractions, and scripts, so no one
    ratio turns its height into a font size; MathJax's height grows in
    proportion to the size, so one typesetting gives each formula's own
    ratio. Each formula is paired with the typeset box nearest it. Unchanged
    if the engine cannot run.
    """
    if 'id="formula-' not in drawio:
        return drawio
    try:
        drawn = render(renderer, drawio, size)
    except ValueError:
        return drawio
    if drawn is None or not drawn[1]:
        return drawio
    typeset = [BBox(*box) for box in drawn[1]]
    root = ET.fromstring(drawio)
    wanted = dict(zip(_formula_ids(root), formula_boxes(drawio), strict=True))
    for cell in root.iter("mxCell"):
        want = wanted.get(cell.get("id") or "")
        if want is None or want.h <= 0:
            continue
        center = (want.cx, want.cy)
        got = min(typeset, key=lambda b: math.dist((b.cx, b.cy), center))
        if got.h <= 0:
            continue
        style = cell.get("style") or ""
        found = re.search(r"fontSize=([\d.]+)", style)
        assert found is not None  # every formula cell is written with a fontSize
        size_now = float(found.group(1))
        cell.set(
            "style",
            re.sub(
                r"fontSize=[\d.]+", f"fontSize={fmt(size_now * want.h / got.h)}", style
            ),
        )
    return ET.tostring(root, encoding="unicode") + "\n"


def _formula_ids(root: ET.Element) -> list[str]:
    return [
        cell_id
        for c in root.iter("mxCell")
        if (cell_id := c.get("id") or "").startswith("formula-")
    ]
