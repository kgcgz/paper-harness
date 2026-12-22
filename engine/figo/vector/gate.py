"""The hard gate's figure-specific parts: the region warning, and what is
judged once per revision.

``blueprint_regions`` is a scene check registered with ``figo.canvas.checks``
and run on every capture, so the agent sees it after each edit; it reads the
blueprint and the render from :class:`FigureContext` and stays silent without
them. The integrity of the frozen files, the pictures' provenance, and the
export checks run when the gate judges a revision (:func:`judge`); the export
prints the source to PDF and inspects the file. The task's own fidelity
checks (``figo.edit.reconstruct.gate``) build on this context.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree

from figo.assets.provenance import Provenance
from figo.canvas.checks import (
    CheckContext,
    CheckReport,
    Finding,
    register_check,
)
from figo.canvas.geometry import BBox
from figo.canvas.regions import differences
from figo.canvas.render import PdfOutput
from figo.canvas.scene import Scene
from figo.canvas.svg import XLINK_NS, local_name
from figo.figure.pack import FROZEN, Pack

#: An image covering more than this share of the page makes the PDF a raster.
RASTER_SHARE = 0.8


@dataclass
class FigureContext(CheckContext):
    """What the figure's checks read besides the scene."""

    #: Where each node and group sits in the frozen layout, in canvas units
    #: (``figure.layout.targets``); ``None`` before a layout exists.
    targets: dict[str, BBox] | None = None
    #: The blueprint once the layout is frozen, and the render being
    #: checked, for the region comparison; ``None`` skips it.
    blueprint: bytes | None = None
    render: bytes | None = None


def _figure(context: CheckContext) -> FigureContext:
    """The figure's part of ``context``; empty when another task runs the checks."""
    return context if isinstance(context, FigureContext) else FigureContext()


@register_check("blueprint_regions", "layout")
def _blueprint_regions(scene: Scene, context: CheckContext) -> Iterable[Finding]:
    """Regions where the render looks unlike the blueprint; a warning only.

    It catches what the per-object drift cannot: content the layout never
    named, dropped, flattened, or added (:mod:`figo.canvas.regions`).
    """
    figure = _figure(context)
    if figure.blueprint is None or figure.render is None or scene.width <= 0:
        return
    found = differences(figure.blueprint, figure.render, (scene.width, scene.height))
    if found:
        listed = "; ".join(difference.describe() for difference in found)
        yield Finding(
            "blueprint_regions",
            "warning",
            f"The figure differs from the blueprint in {len(found)} region(s): {listed}. "
            "Compare with compare_region([x, y, w, h]); place what the figure lacks with "
            "place_crop, or redraw it.",
        )


def export_findings(output: PdfOutput) -> list[Finding]:
    """Check a printed PDF: one page of the canvas size, vector, fonts embedded."""
    if output.pdf is None:
        return [Finding("export", "error", f"Printing to PDF failed: {output.error}")]
    findings = []
    if not output.fits_canvas():
        findings.append(
            Finding(
                "export",
                "error",
                f"The PDF has {len(output.pages)} page(s) of {output.pages} pt; it must be "
                f"one page of the canvas size {output.canvas} px.",
            )
        )
    try:
        import pymupdf
    except ImportError:
        return [
            *findings,
            Finding("export", "error", "Inspecting the PDF needs the 'pdf' extra."),
        ]
    with pymupdf.open(stream=output.pdf, filetype="pdf") as document:
        page = document[0]
        area = page.rect.width * page.rect.height
        largest = (
            max(
                (info["bbox"][2] - info["bbox"][0])
                * (info["bbox"][3] - info["bbox"][1])
                for info in page.get_image_info()
            )
            if page.get_image_info()
            else 0.0
        )
        if area and largest / area > RASTER_SHARE:
            findings.append(
                Finding(
                    "export",
                    "error",
                    "The PDF is mostly one raster image; draw shapes and text as SVG "
                    "elements instead of embedding a picture of the figure.",
                )
            )
        missing = sorted(
            {font[3] for font in page.get_fonts(full=True) if font[1] == "n/a"}
        )
        if missing:
            findings.append(
                Finding(
                    "export",
                    "error",
                    f"Fonts are not embedded in the PDF: {missing[:5]}",
                )
            )
    return findings


def integrity_findings(pack: Pack) -> list[Finding]:
    """Every frozen file (the spec, the layout) must still have the bytes it was
    frozen with: the figure is judged against them."""
    return [
        Finding(
            "coverage",
            "error",
            f"{FROZEN[key]} changed after it was frozen; the figure is judged "
            "against the frozen file, which may not be edited during a run.",
        )
        for key in FROZEN
        if pack.frozen(key) and not pack.intact(key)
    ]


def judge(
    report: CheckReport,
    *,
    exported: Iterable[dict[str, Any]],
    pack: Pack,
    source: str,
) -> CheckReport:
    """The hard gate on one revision: its scene checks (``report``), then the
    export findings (``export.json``), the frozen files, and the pictures' sources."""
    report.findings.extend(
        Finding(item["check"], item["severity"], item["message"]) for item in exported
    )
    report.findings.extend(integrity_findings(pack))
    report.findings.extend(provenance_findings(pack, source))
    report.checks.append("export")
    return report


#: Pictures whose source is known without a record: crops of the blueprint
#: (``ph-source`` names the region) and the paper's own figure files.
KNOWN_SOURCES = ("assets/blueprint/", "extracted/figures/")


def provenance_findings(pack: Pack, source: str) -> list[Finding]:
    """Every embedded picture must say where it came from (``docs/design.md`` §6):
    a blueprint crop, a figure of the paper, or a generated picture recorded in
    ``assets/provenance.json``. Anything else (a file the agent made, a data
    URI) could be any picture, so the gate refuses it."""
    try:
        root = ElementTree.fromstring(source)
    except ElementTree.ParseError:
        return []  # the measurement already reports a source that does not parse
    recorded = Provenance(pack.provenance_path).files()
    findings = []
    for element in root.iter():
        if local_name(element.tag) != "image":
            continue
        href = element.get("href") or element.get(f"{{{XLINK_NS}}}href") or ""
        if href.startswith(KNOWN_SOURCES) or href in recorded:
            continue
        element_id = element.get("id")
        findings.append(
            Finding(
                "assets",
                "error",
                f"<image id={element_id!r}> embeds {href[:60]!r}, whose source "
                "is unknown: crop pictures from the blueprint in layout.json, or draw "
                "them with generate_asset.",
                (element_id,) if element_id else (),
            )
        )
    return findings
