"""Starting, delivering, and deciding on a figure's ``figure.svg``.

:func:`start_source` starts it from the blank template; after a session,
:func:`deliver` exports the revision the gate judged, records the result,
keeps the images worth looking back at (:func:`slim_revisions`), and writes
the report; :func:`decide` records the user's decision on it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from figo.canvas.render import Renderer
from figo.figure.pack import Pack
from figo.figure.report import write_report
from figo.fonts.faces import FONT_FAMILY, font_face_css, install_fonts
from figo.session.run_record import RunRecord
from figo.utils.clock import now
from figo.utils.logging import get_logger
from figo.utils.placeholders import substitute_text
from figo.vector.export import copy_into_project, export_figure

logger = get_logger("vector")

TEMPLATE = Path(__file__).resolve().parent / "templates" / "blank.svg"
#: Canvas width in SVG units; the height follows the image's aspect ratio.
#: Only proportions matter (the figure is scaled to its printed width), so
#: any width works; 1200 gives the agent room for detail.
CANVAS_WIDTH = 1200


def start_source(pack: Pack, canvas: tuple[int, int]) -> None:
    """Start ``figure.svg`` from the blank template on a ``canvas`` of
    (width, height) units, unless it exists, with the text face installed."""
    install_fonts(pack.root)
    if pack.source_path.is_file():
        return
    width, height = canvas
    values = {
        "canvas_width": width,
        "canvas_height": height,
        "font_family": FONT_FAMILY,
        "font_face": font_face_css(),
    }
    template = TEMPLATE.read_text(encoding="utf-8")
    pack.write_source(substitute_text(template, values, strict=True))


def deliver(pack: Pack, renderer: Renderer, record: RunRecord) -> None:
    """Export the judged revision, record the result, write the report, and copy if passed."""
    verdict = record.verdict or {"passed": False, "revision": None}
    exports, drawio_warnings = export_figure(pack, renderer, verdict["revision"])
    passed = bool(verdict["passed"])
    result: dict[str, Any] = {
        "status": "passed" if passed else "needs_decision",
        "revision": verdict["revision"],
        "verdict": verdict,
        "agent_finish": record.agent_finish,
        "agent_error": record.agent_error,
        "gate_refusals": record.gate_refusals,
        "exports": exports,
        "drawio_warnings": drawio_warnings,
        "copied_to": None,
        "delivered_at": now(),
    }
    # Only a figure the gate passed goes into the paper project unasked; any
    # other waits for the user's decision.
    if passed and pack.options.copy_to:
        result["copied_to"] = str(copy_into_project(pack, Path(pack.options.copy_to)))
    pack.update(result=result)
    slim_revisions(pack, verdict["revision"])
    write_report(pack)


#: Images a revision stores that its source renders again on demand.
REVISION_IMAGES = {"render.png", "overlay.png", "compare.png"}


def slim_revisions(pack: Pack, delivered: int | None) -> None:
    """Keep the images of the revisions worth looking back at, and drop the rest.

    A session records a revision for every edit, each with three images
    (about 1.5 MB): a run of 30 edits left 50 MB. The images serve the agent
    while it works; afterwards only a few states matter: the session's start,
    the compiled layout, each state a residual round looked at
    (:mod:`figo.edit.reconstruct.feedback`), and the delivered and final ones. Every revision keeps its source, scene, and report.
    """
    history = pack.history
    revisions = history.all()
    if not revisions:
        return
    keep = {revisions[0].index, revisions[-1].index}
    keep |= {r.index for r in revisions if r.action in ("baseline", "submit_layout")}
    keep |= {entry["revision"] for entry in pack.meta.get("residual_rounds") or []}
    if delivered is not None:
        keep.add(delivered)
    freed = history.prune(REVISION_IMAGES, keep=keep)
    logger.info("kept the images of %d of %d revisions (%.0f MB freed)",
                len(keep), len(revisions), freed / 1e6)  # fmt: skip


def decide(
    pack: Pack, choice: str, *, note: str = "", copy_to: Path | None = None
) -> Path | None:
    """Record the user's decision on a delivered figure; accepting copies it into the paper project.

    Returns:
        Where the figure was copied, if it was.

    Raises:
        ValueError: If nothing was delivered yet.
    """
    if not pack.result:
        raise ValueError(f"{pack.root.name} has no delivered figure to decide on yet")
    target = copy_to or (Path(pack.options.copy_to) if pack.options.copy_to else None)
    copied = copy_into_project(pack, target) if choice == "accept" and target else None
    pack.update(
        decision={
            "choice": choice,
            "note": note,
            "copied_to": str(copied) if copied else None,
            "decided_at": now(),
        }
    )
    write_report(pack)
    return copied
