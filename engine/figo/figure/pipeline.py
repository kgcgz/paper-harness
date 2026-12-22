"""The figure pipeline: from the user's inputs to a chosen blueprint.

Each stage leaves its outcome in ``pack.json``, so ``resume`` continues where
a run stopped (``docs/design.md`` §5):

1. :func:`create_pack` creates a paper project, copies its shared paper and
   extracts it once; :func:`add_figure` adds another figure to that project
   without fetching or extracting again. A masked run removes the paper's own
   method figure first.
2. :func:`~figo.figure.session.write_spec`: the first agent session
   writes the spec, which is frozen once accepted. A spec the user gives or
   edits is validated and frozen instead (:func:`adopt_user_spec`).
   :func:`~figo.figure.session.write_style` then chooses each direction's set of library figures and the style it shares
   (:mod:`figo.figure.exemplars`), when the library holds reviewed figures.
3. :func:`make_blueprint`: every configured image model draws every layout
   direction of the spec (with the sketch as input image, if any); OCR
   screens the candidates (:mod:`figo.figure.candidates`), and the user
   picks one or asks for edits (:mod:`figo.figure.blueprint`). The run stops
   if nothing could be drawn.
4. :func:`deliver_blueprint` records the chosen blueprint and writes the
   report; the paper line stops there. Editable SVG is made by ``/figo-edit``'s
   reconstruction (:mod:`figo.vector`).
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from figo.ask import Asker
from figo.canvas.render import Renderer
from figo.figure.blueprint import choose_blueprint
from figo.figure.candidates import make_candidates
from figo.figure.exemplars import choose_references, styles_missing
from figo.figure.pack import FigureOptions, Pack, Project, figure_dir_name
from figo.figure.report import write_blueprint_report
from figo.figure.session import AgentOptions, write_spec, write_style
from figo.figure.spec import FigureSpec, load_spec
from figo.figure.style import add_reference, parse_reference, preset
from figo.fonts import get_font_set
from figo.imagegen import ImageSettings
from figo.library.store import Library
from figo.session.events import Emit, enter, leave, plan
from figo.sources.acquire import acquire, extract_paper
from figo.sources.arxiv import ArxivClient
from figo.sources.inputs import PaperInput, classify_input
from figo.sources.paper import Mask, Paper
from figo.tools.file_tools import IMAGE_SUFFIXES, png_bytes
from figo.utils.clock import now
from figo.utils.config import get_font_set_name, packs_dir
from figo.utils.io import (
    fresh_dir,
    read_json,
    write_bytes_atomic,
)
from figo.utils.logging import get_logger

logger = get_logger("pipeline")


# ---------------------------------------------------------------------------
# 1. The pack
# ---------------------------------------------------------------------------


def figure_options(
    config: Mapping[str, Any],
    *,
    aspect: float | None = None,
    font: str | None = None,
    style_preset: str | None = None,
    **given: Any,
) -> FigureOptions:
    """What the user asked for, completed from ``config.toml`` and checked, so a
    typo fails before any paid session: the aspect ratio (else ``[image]
    aspect``), the font set (else ``[font] set``), and the built-in style.

    Raises:
        ValueError: If one of them is not allowed or does not exist.
    """
    font = font or get_font_set_name(config)
    get_font_set(font)
    if style_preset:
        preset(style_preset)
    return FigureOptions(
        aspect_ratio=ImageSettings.from_config(config).resolve_aspect(aspect),
        font=font,
        style_preset=style_preset or None,
        **given,
    )


def create_pack(
    source: Path | str,
    *,
    options: FigureOptions,
    sketch: Path | None = None,
    sketch_figure: str | None = None,
    spec: Path | None = None,
    mask: Mask | None = None,
    root: Path | None = None,
    arxiv: ArxivClient | None = None,
    references: Sequence[str] = (),
) -> Pack:
    """Create a pack from a paper or an idea, and extract it once.

    Args:
        source: A paper PDF, an arXiv ID or URL, a LaTeX project (a folder, an
            archive, or a ``.tex`` file), or an idea as Markdown or plain text.
        options: What the user asked for.
        sketch: The user's preliminary drawing as a PNG or JPEG file.
        sketch_figure: The sketch is this figure of the paper, e.g. 'Fig. 2';
            the spec session finds and crops it.
        spec: A spec the user wrote; it is frozen at once and no spec session runs.
        mask: Region of the paper to remove before anyone sees it (the paper's
            own figure, when redrawing it from scratch).
        root: Pack directory; defaults to a new project under ``packs/paper``.
        arxiv: The arXiv client; tests pass one with a mock transport.
        references: Style reference images (:func:`~figo.figure.style.add_reference`).

    Raises:
        ValueError: If the inputs do not fit together or the spec is invalid.
        ArxivError: If arXiv has no such paper or cannot be reached.
        LatexSourceError: If a LaTeX project has no readable paper in it.
    """
    paper_input = classify_input(source)
    _check_inputs(
        paper_input, sketch=sketch, sketch_figure=sketch_figure, spec=spec, mask=mask
    )
    for given in references:
        parse_reference(given)  # a typo fails before anything is fetched
    with tempfile.TemporaryDirectory(prefix="figo-") as scratch:
        # Everything that can fail or wait on the network happens before the
        # pack directory exists.
        acquired = acquire(paper_input, Path(scratch), client=arxiv)
        project: Project | None = None
        figure_id: str | None = None
        if root is None:
            project = Project.create(
                fresh_dir(packs_dir("paper"), acquired.name),
                source={"kind": acquired.kind, **acquired.meta},
            )
            figure_id = figure_dir_name("method")
            root = project.figures_dir / figure_id
        else:
            root = root.resolve()
        sketch_meta = None
        if sketch is not None:
            sketch_meta = {"kind": "image", "source": str(sketch.resolve())}
        elif sketch_figure:
            sketch_meta = {"kind": "paper_figure", "hint": sketch_figure}
        inputs = {
            "kind": acquired.kind,
            **acquired.meta,
            "mask": {"page": mask.page, "box": list(mask.box)}
            if mask is not None
            else None,
            "sketch": sketch_meta,
        }
        pack = Pack.create(
            root,
            inputs=inputs,
            options=options,
            project_root=project.root if project is not None else None,
        )
        logger.info("extracting %s into %s", acquired.meta["source"], root)
        paper = extract_paper(
            acquired,
            input_dir=pack.paper_input_dir,
            extracted_dir=pack.extracted_dir,
            mask=mask,
        )
    if sketch is not None:
        write_bytes_atomic(pack.sketch_path, png_bytes(sketch))
    for given in references:
        add_reference(pack, given)
    pack.save()
    if project is not None and figure_id is not None:
        project.add_figure(pack.root, figure_id=figure_id, title=paper.title)
    if spec is not None:
        shutil.copyfile(spec, pack.spec_path)
        adopt_user_spec(pack)
    return pack


def add_figure(
    project: Project,
    *,
    figure: str,
    options: FigureOptions,
    sketch: Path | None = None,
    sketch_figure: str | None = None,
    spec: Path | None = None,
    references: Sequence[str] = (),
) -> Pack:
    """Add another figure to an existing project, reusing its paper and extraction.

    The project root owns ``input/paper.pdf`` (or ``idea.md``) and ``extracted/``;
    the new pack gets its own ``input/`` for the sketch and brief. Nothing is
    fetched or extracted again.

    Raises:
        ValueError: If the project has no extraction, the figure name is empty,
            or the sketch/spec inputs do not fit together.
    """
    title = figure.strip()
    if not title:
        raise ValueError("give the new figure a name, e.g. --figure 'training loop'")
    source = project.meta.get("source") or {}
    kind = source.get("kind", "pdf")
    _check_inputs(
        PaperInput(kind, path=None),
        sketch=sketch,
        sketch_figure=sketch_figure,
        spec=spec,
        mask=None,
    )
    for given in references:
        parse_reference(given)
    sections = project.extracted_dir / "sections.json"
    if not sections.is_file():
        raise ValueError(
            f"the project has no shared extraction: {project.extracted_dir}"
        )
    paper = Paper.from_dict(read_json(sections))
    figure_id = _unique_figure_id(project, figure_dir_name(title))
    root = project.figures_dir / figure_id
    sketch_meta = None
    if sketch is not None:
        sketch_meta = {"kind": "image", "source": str(sketch.resolve())}
    elif sketch_figure:
        sketch_meta = {"kind": "paper_figure", "hint": sketch_figure}
    inputs = {
        **source,
        "kind": kind,
        "mask": None,
        "sketch": sketch_meta,
        "title": paper.title,
    }
    pack = Pack.create(
        root,
        inputs=inputs,
        options=options,
        project_root=project.root,
    )
    logger.info("adding figure %s to %s", figure_id, project.root)
    if sketch is not None:
        write_bytes_atomic(pack.sketch_path, png_bytes(sketch))
    for given in references:
        add_reference(pack, given)
    pack.save()
    project.add_figure(pack.root, figure_id=figure_id, title=title)
    if spec is not None:
        shutil.copyfile(spec, pack.spec_path)
        adopt_user_spec(pack)
    return pack


def _unique_figure_id(project: Project, base: str) -> str:
    """A free ``fig-<slug>`` id, with a numeric suffix if the slug is taken."""
    used = {item["id"] for item in project.figures}
    candidate, index = base, 2
    while candidate in used or (project.figures_dir / candidate).exists():
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def _check_inputs(
    paper_input: PaperInput,
    *,
    sketch: Path | None,
    sketch_figure: str | None,
    spec: Path | None,
    mask: Mask | None,
) -> None:
    """Refuse inputs that do not fit together, before anything is fetched or written."""
    if paper_input.kind in ("idea", "latex") and (mask is not None or sketch_figure):
        what = "an idea" if paper_input.kind == "idea" else "a LaTeX project"
        raise ValueError(
            f"--mask and --sketch-figure need a paper PDF, and {what} has none: "
            "give an arXiv ID or the paper's PDF"
        )
    if sketch is not None and sketch_figure:
        raise ValueError("give --sketch or --sketch-figure, not both")
    if spec is not None and sketch_figure:
        # Without a spec session, nobody would find and crop the figure.
        raise ValueError(
            "--sketch-figure needs the spec session; give the sketch with --sketch"
        )
    if sketch is not None and (
        sketch.suffix.lower() not in IMAGE_SUFFIXES or not sketch.is_file()
    ):
        raise ValueError(f"the sketch must be a PNG or JPEG file: {sketch}")


# ---------------------------------------------------------------------------
# 2-5. The run
# ---------------------------------------------------------------------------


def run(
    pack: Pack,
    agent: AgentOptions,
    *,
    renderer: Renderer,
    stop_after_spec: bool = False,
    stop_after_style: bool = False,
    stop_after_candidates: bool = False,
    events: Emit | None = None,
    images: ImageSettings | None = None,
) -> str:
    """Take a pack from where it stands to delivery, and return its status.

    The run stops early at ``new`` when the spec session ends without a frozen
    spec, and at ``spec_ready`` with ``stop_after_spec``, when the style
    session ends without every direction's set, with ``stop_after_style``, or
    with ``stop_after_candidates`` once the candidates are drawn: the next run
    asks for the pick without drawing them again.

    Args:
        images: The image models; read from ``config.toml`` when omitted.

    Raises:
        ValueError: If the figure was already delivered, a spec the user
            edited is invalid, or no image model is configured.
        BlueprintError: If no candidate could be drawn.
    """
    if pack.result:
        raise ValueError(
            f"{pack.root.name} was already delivered ({pack.status}); record your "
            "decision with `figo decide`"
        )
    # A missing or broken image configuration fails before any paid session.
    images = images or ImageSettings.from_config()
    stops = (stop_after_spec, stop_after_style, stop_after_candidates)
    plan(events, *_stages(pack, images, *stops))
    enter(events, "prepare")
    if pack.spec_frozen:
        adopt_user_spec(pack)
    else:
        enter(events, "spec")
        write_spec(pack, agent, images, events=events)
        if not pack.spec_frozen:
            leave(events, "spec")
            return pack.status
    if stop_after_spec:
        leave(events, "spec")
        return pack.status
    spec = load_spec(pack.spec_path)
    leave(events, "spec")
    if pack.chosen is None:
        if _needs_style(pack, images.directions):
            enter(events, "style")
            write_style(pack, spec, agent, images, events=events)
            if styles_missing(pack, images.directions):
                return pack.status
            leave(events, "style")
        if stop_after_style:
            return pack.status
        # The user's pick of each direction's reference picture, once per set.
        choose_references(pack, agent.asker, events)
    if pack.chosen is None:
        enter(events, "blueprint")
        if stop_after_candidates:
            draw_candidates(pack, spec, images, events=events)
            return pack.status
        make_blueprint(pack, spec, images, agent.asker, events=events)
        leave(events, "blueprint")
    enter(events, "deliver")
    deliver_blueprint(pack)
    leave(events, "deliver")
    if events is not None:
        result = pack.result
        events("result", {"status": result.get("status")})
    return pack.status


def _stages(
    pack: Pack,
    images: ImageSettings,
    stop_after_spec: bool,
    stop_after_style: bool,
    stop_after_candidates: bool = False,
) -> tuple[list[str], list[str]]:
    """The stages :func:`run` goes through, and those the pack already has. A
    spec the user edited since may discard some; the run then enters them again."""
    stages = ["prepare", "spec", "style", "blueprint", "deliver"]
    if stop_after_spec:
        stages = stages[:2]
    elif stop_after_style:
        stages = stages[:3]
    elif stop_after_candidates:
        stages = stages[:4]
    done = ["spec"] if pack.spec_frozen else []
    if pack.chosen is not None:
        done += ["style", "blueprint"]
    elif pack.spec_frozen and not _needs_style(pack, images.directions):
        done.append("style")
    return stages, done


def progress(pack: Pack) -> dict[str, Any]:
    """Where a pack stands, for a front end that resumes it: what is done,
    the files that show it, and what the run does next."""
    latest = pack.history.latest()
    render = (
        pack.history.path(latest.index, "render.png")
        if latest is not None and "render.png" in latest.files
        else None
    )
    if pack.result.get("status") == "blueprint_ready":
        upcoming = "the SVG reconstruction: `/figo-edit` on this project"
    elif pack.result:
        upcoming = "nothing: the figure was delivered"
    elif not pack.spec_frozen:
        upcoming = "the spec session"
    elif pack.chosen is None and _needs_style(
        pack, ImageSettings.from_config().directions
    ):
        upcoming = "the style session"
    elif pack.chosen is None:
        upcoming = "the blueprint candidates"
    else:
        upcoming = "the SVG reconstruction: `/figo-edit` on this project"
    shown = {
        "brief": pack.summary_path,
        "blueprint": pack.blueprint_path,
        "render": render,
    }
    return {
        "status": pack.status,
        "next": upcoming,
        **{name: str(path) for name, path in shown.items() if path and path.is_file()},
        "sessions": [
            {
                key: session.get(key)
                for key in ("phase", "elapsed_s", "gate_passed", "cost_usd")
            }
            for session in pack.sessions
        ],
    }


def adopt_user_spec(pack: Pack) -> None:
    """Validate and freeze a spec the user wrote or edited; an unchanged frozen spec stays.

    A changed spec also discards what was drawn from the old one: the
    candidates and blueprint, the layout, and the figure compiled from it
    (earlier revisions stay in the history). ``figure.svg`` restarts from the
    template, so its canvas follows the new spec's aspect ratio.

    Raises:
        ValueError: With every problem listed, if the spec is missing or invalid.
    """
    if pack.spec_frozen and pack.intact("spec"):
        return
    load_spec(pack.spec_path)
    pack.freeze_spec(by="user")
    shutil.rmtree(pack.blueprint_dir, ignore_errors=True)
    pack.layout_path.unlink(missing_ok=True)
    pack.source_path.unlink(missing_ok=True)
    pack.update(blueprint=None, layout=None)
    logger.info("froze the spec the user gave")


def _needs_style(pack: Pack, directions: int) -> bool:
    """Whether the style session has work: a direction without its set, and
    reviewed figures in the library to choose from."""
    return bool(styles_missing(pack, directions)) and bool(Library.default().usable())


def make_blueprint(
    pack: Pack,
    spec: FigureSpec,
    images: ImageSettings,
    asker: Asker | None,
    *,
    events: Emit | None = None,
) -> dict[str, Any]:
    """Draw the candidates (unless a previous run did) and have the user choose the blueprint.

    Raises:
        BlueprintError: If no candidate could be drawn.
    """
    draw_candidates(pack, spec, images, events=events)
    chosen = choose_blueprint(pack, spec, images, asker)
    if events is not None:
        events("blueprint", {"chosen": chosen["name"], "image": chosen["image"]})
    return chosen


def draw_candidates(
    pack: Pack,
    spec: FigureSpec,
    images: ImageSettings,
    *,
    events: Emit | None = None,
) -> None:
    """Draw the candidates a previous run did not, and show them all.

    Raises:
        BlueprintError: If no candidate could be drawn.
    """
    candidates = pack.blueprint.get("candidates") or []
    if not candidates or not all(c.get("image") for c in candidates):
        make_candidates(pack, spec, images, events=events)
    if events is not None:
        events("candidates", {"candidates": pack.blueprint["candidates"]})


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------


def deliver_blueprint(pack: Pack) -> dict[str, Any]:
    """Stop a paper run at its chosen blueprint: record it and write the report."""
    chosen = pack.blueprint.get("chosen")
    if not chosen:
        raise ValueError("no blueprint was chosen")
    result = {
        "status": "blueprint_ready",
        "blueprint": chosen,
        "image": pack.relative(pack.blueprint_path),
        "verdict": None,
        "exports": [],
        "copied_to": None,
        "delivered_at": now(),
    }
    pack.update(result=result)
    write_blueprint_report(pack)
    return result
