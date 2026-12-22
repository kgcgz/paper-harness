"""The delivered files of a figure: its exports, and its copy in the paper project.

A delivered revision is written as ``exports/figure.pdf`` (the print the gate
checked), ``exports/figure.png``, and ``exports/figure.drawio``
(``docs/drawio.md``); the one the user's ``--copy-to`` names is copied into
the paper project.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from figo.canvas.render import Renderer
from figo.canvas.svg import annotate_indices, canvas_box, parse_tree
from figo.figure.pack import DELIVERABLES, Pack
from figo.utils.io import write_bytes_atomic, write_text_atomic
from figo.utils.logging import get_logger
from figo.vector.drawio.compare import check as check_drawio
from figo.vector.drawio.compile import to_drawio
from figo.vector.drawio.engine import attach_labels, fit_formulas

logger = get_logger("export")

#: Device pixels per canvas unit of ``exports/figure.png``.
EXPORT_SCALE = 2.0


def export_figure(
    pack: Pack, renderer: Renderer, revision: int | None
) -> tuple[list[str], list[str]]:
    """Write ``exports/figure.pdf`` (the gate's print), ``exports/figure.png``
    (a 2x render), and ``exports/figure.drawio`` (``docs/drawio.md``).

    Returns:
        The pack-relative paths written, and where the draw.io export looks
        unlike the figure (warnings). A source that could not be measured has
        no exports.
    """
    if revision is None:
        return [], []
    history = pack.history
    stored = history.get(revision)
    if "scene.json" not in stored.files:
        return [], []
    pack.exports_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if "print.pdf" in stored.files:
        shutil.copyfile(history.path(revision, "print.pdf"), pack.figure_pdf_path)
        written.append(pack.relative(pack.figure_pdf_path))
    source = history.read_bytes(revision, stored.source_name).decode(
        "utf-8", errors="replace"
    )
    # One render gives the picture and the measurements the draw.io export
    # takes its geometry from.
    output = renderer.render_svg(
        annotate_indices(source), base_dir=pack.root, scale=EXPORT_SCALE
    )
    if output.png is not None:
        write_bytes_atomic(pack.figure_png_path, output.png)
        written.append(pack.relative(pack.figure_png_path))
    if not output.measured:
        return written, []
    canvas, _ = canvas_box(parse_tree(source))
    size = (canvas.w, canvas.h)
    drawio = to_drawio(source, output.measured, pack.root)
    # draw.io's engine places what only draw.io knows: labels on its edges,
    # formulas at its MathJax's size.
    drawio = fit_formulas(renderer, attach_labels(renderer, drawio), size)
    write_text_atomic(pack.figure_drawio_path, drawio)
    written.append(pack.relative(pack.figure_drawio_path))
    warnings = (
        check_drawio(renderer, drawio, output.png, size)
        if output.png is not None
        else []
    )
    return written, warnings


def copy_into_project(pack: Pack, target: Path) -> Path:
    """Copy the delivered figure to ``target``; its suffix picks the file.

    Raises:
        ValueError: If the suffix is not one of :data:`~figo.figure.pack.DELIVERABLES`.
        FileNotFoundError: If that file was not exported.
    """
    source = pack.deliverable(target.suffix)
    if source is None:
        raise ValueError(
            f"the copy target must end in {', '.join(DELIVERABLES)}: {target}"
        )
    if not source.is_file():
        raise FileNotFoundError(
            f"{source.name} was not exported, so it cannot be copied"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    logger.info("copied %s to %s", source.name, target)
    return target.resolve()
