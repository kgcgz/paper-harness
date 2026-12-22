"""The poster pipeline: from a paper to a filled, printed poster (design §18.3).

Each stage leaves its outcome in the pack's ``pack.json``, so a resumed run
goes on where the last one stopped:

1. :func:`create_pack`: a poster pack in ``packs/poster/``, which extracts
   the paper itself or, made from a paper project, links to its extraction;
   :func:`prepare` crops the paper's figures into ``figures/`` and adds the
   project's figo method figures.
2. The brief session (:mod:`figo.poster.brief`): the agent asks the user what
   only they know, has the summary confirmed, and freezes the spec and header.
3. :func:`choose_template`: candidate combinations of template parts, each
   composed with the spec's claims and rendered, are shown to the user, who
   picks one or asks for another set. The chosen page is laid out for the
   fill, with each card's word range from its measured area.
4. The fill session (:mod:`figo.poster.fill`), then the page printed to PDF.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
from html import escape
from pathlib import Path
from typing import Any

from figo.ask import Asker, Brief, Question
from figo.figure.pack import Pack, Project
from figo.poster import limits, templates
from figo.poster.compile import compose
from figo.poster.crops import crop_figures
from figo.poster.measure import CardFill, print_poster, render_poster
from figo.poster.pack import PosterPack
from figo.poster.spec import PosterSpec, load_header, load_spec, placeholders
from figo.session.events import Emit, enter, leave, plan
from figo.sources.acquire import acquire, extract_paper
from figo.sources.inputs import classify_input
from figo.utils.config import packs_dir
from figo.utils.io import fresh_dir, write_json_atomic
from figo.utils.logging import get_logger

logger = get_logger("poster")

#: The last option of the template question: draw a new set instead.
ANOTHER = "Show another set"
#: The long edge of a preview the user picks from, px.
PREVIEW_LONG_EDGE = 1600


# ---------------------------------------------------------------------------
# 1. The pack
# ---------------------------------------------------------------------------


def create_pack(source: Path | str, *, events: Emit | None = None) -> PosterPack:
    """A new poster pack in ``packs/poster/``, for a paper: a PDF, an arXiv ID,
    a LaTeX project, or a paper project, whose extraction and figo method
    figures are reused.

    The project is found before anything is downloaded: the paper's own path,
    or a project already extracted from the same PDF (:func:`_existing_project`),
    so running the same paper twice does not extract it twice.

    Raises:
        ValueError: If the input is an idea, or the paper has no PDF: the
            poster's figures are cropped from its pages.
    """
    project = Project.for_path(Path(source)) if Path(source).exists() else None
    if project is not None:
        pack = PosterPack.create(
            fresh_dir(packs_dir("poster"), project.root.name),
            source={"kind": "project", "source": str(project.root)},
            project_root=project.root,
        )
    else:
        paper_input = classify_input(source)
        if paper_input.kind == "idea":
            raise ValueError("a poster needs a paper (PDF, arXiv ID, or LaTeX project)")
        reuse = _existing_source(paper_input)
        if reuse is not None:
            root, project = reuse
            logger.info("reusing the extraction in %s", root)
            enter(events, "reusing the extracted paper")
            pack = PosterPack.create(
                fresh_dir(packs_dir("poster"), root.name),
                source={
                    "kind": paper_input.kind,
                    "source": str(paper_input.path or paper_input.name),
                    "reused_from": str(root),
                },
                project_root=root,
            )
        else:
            enter(events, "downloading the paper")
            with tempfile.TemporaryDirectory(prefix="figo-") as scratch:
                # Fetching and parsing happen before any directory exists.
                acquired = acquire(paper_input, Path(scratch))
                pack = PosterPack.create(
                    fresh_dir(packs_dir("poster"), acquired.name),
                    source={"kind": acquired.kind, **acquired.meta},
                )
                enter(events, "extracting the paper")
                logger.info("extracting %s into %s", acquired.meta["source"], pack.root)
                extract_paper(
                    acquired,
                    input_dir=pack.input_dir,
                    extracted_dir=pack.extracted_dir,
                    pages=False,
                )
    if not pack.paper_pdf.is_file():
        raise ValueError(
            f"no paper PDF to crop the poster's figures from: {pack.paper_pdf}"
        )
    prepare(pack, project, events=events)
    return pack


def _existing_source(paper_input: Any) -> tuple[Path, Project | None] | None:
    """A root already holding this paper's extraction (a paper project or an
    earlier poster pack), and its project when it is one.

    Matched by the PDF's sha256, or by the arXiv id, so a poster of a paper
    whose extraction exists reuses it instead of downloading and extracting it
    again. The source's files are only read, never written.
    """
    import hashlib
    import json

    digest = None
    if paper_input.kind == "pdf" and paper_input.path is not None:
        digest = hashlib.sha256(paper_input.path.read_bytes()).hexdigest()
    wanted = paper_input.arxiv.text if paper_input.arxiv is not None else None
    metas = [
        *sorted(packs_dir("paper").glob("*/project.json")),
        *sorted(packs_dir("poster").glob("*/pack.json")),
    ]
    for meta in metas:
        try:
            record = json.loads(meta.read_text(encoding="utf-8")).get("source") or {}
        except (OSError, ValueError):  # a half-made source must not stop the search
            continue
        if record.get("kind") != paper_input.kind:
            continue
        same = (wanted and (record.get("arxiv") or {}).get("id") == wanted) or (
            digest and record.get("sha256") == digest
        )
        root = meta.parent
        if (
            same
            and (root / "input" / "paper.pdf").is_file()
            and (root / "extracted").is_dir()
        ):
            return root, Project.open(root) if Project.is_project(root) else None
    return None


def prepare(
    pack: PosterPack, project: Project | None, *, events: Emit | None = None
) -> None:
    """Fill ``figures/``: the paper's figures cropped from its pages, and the
    paper project's figo method figures (their chosen blueprints);
    ``index.json`` says what each file is."""
    enter(events, "cropping the paper's figures")
    index = []
    for crop in crop_figures(pack.paper_pdf):
        name = f"fig{crop.label.split()[1]}.png"
        (pack.figures / name).write_bytes(crop.png)
        index.append({"file": name, "source": "paper", "label": crop.label,
                      "page": crop.page, "caption": crop.caption})  # fmt: skip
    for figure in project.figures if project is not None else []:
        assert project is not None  # an empty project has no figures to loop over
        source = Pack.open(project.root / figure["path"]).blueprint_path
        if source.is_file():
            name = f"figo-{figure['id']}.png"
            shutil.copyfile(source, pack.figures / name)
            index.append({"file": name, "source": "figo",
                          "label": f"figo method figure '{figure.get('title', figure['id'])}'"})  # fmt: skip
    write_json_atomic(pack.figures / "index.json", index)


# ---------------------------------------------------------------------------
# 2-4. The run
# ---------------------------------------------------------------------------


def run(
    pack: PosterPack, *, asker: Asker | None, renderer: Any, events: Emit | None = None
) -> str:
    """Take a pack from where it stands to a printed poster; its status.

    Stops at ``new`` when the brief session ends without a frozen spec; a
    delivered pack is left as it is.
    """
    from figo.library.posters import PosterLibrary
    from figo.poster.brief.session import brief_session
    from figo.poster.fill.session import fill_session
    from figo.poster.style.contract import directions, styles_missing
    from figo.poster.style.references import choose_references
    from figo.poster.style.session import style_session

    library = PosterLibrary.default()
    plan(events, ["brief", "style", "template", "fill"], _done(pack, library))
    if not pack.spec_frozen:
        brief_session(pack, pack.paper(), asker=asker, events=events)
        if not pack.spec_frozen:
            return pack.status
    spec = load_spec(pack.spec_path)
    offered = directions(library, spec.orientation or "portrait")
    # The look, from real posters, per library layout; skipped when the library
    # offers nothing (or a run already has every set).
    if styles_missing(pack, offered):
        enter(events, "style")
        style_session(pack, library, events=events)
        leave(events, "style")
        if styles_missing(pack, offered):
            return pack.status
    choose_references(pack, asker, events)
    if pack.meta.get("template") is None:
        enter(events, "template")
        choose_template(pack, renderer, asker, events=events)
        leave(events, "template")
    # A fill that ended short of its gate runs again from its cards on resume.
    if not (pack.meta.get("fill") or {}).get("passed"):
        outcome = fill_session(pack, renderer, events=events)
        pdf = print_page(pack, renderer)
        pack.update(fill={
            "passed": outcome["passed"], "rounds": outcome["rounds"],
            "findings": outcome["findings"][:5], "pdf": str(pack.pdf),
            "fits_canvas": pdf.fits_canvas(),
        })  # fmt: skip
        if outcome["passed"]:
            from figo.poster.style.contract import prune_style

            prune_style(pack)
    return pack.status


def _done(pack: PosterPack, library: Any) -> list[str]:
    """The stages of :func:`run` the pack already has."""
    from figo.poster.style.contract import directions, styles_missing

    done: list[str] = []
    if pack.spec_frozen:
        done.append("brief")
        spec = load_spec(pack.spec_path)
        if not styles_missing(
            pack, directions(library, spec.orientation or "portrait")
        ):
            done.append("style")
    if pack.meta.get("template") is not None:
        done.append("template")
    if (pack.meta.get("fill") or {}).get("passed"):
        done.append("fill")
    return done


def print_page(pack: PosterPack, renderer: Any) -> Any:
    """The current fragments and levers, composed and printed to ``poster.pdf``."""
    page, _ = compose(pack.template, pack.fragments(), pack.levers(), pack.figures)
    pack.page.write_text(page, encoding="utf-8")
    pdf = print_poster(renderer, pack.page)
    if pdf.pdf is not None:
        pack.save_pdf(pdf.pdf)
    return pdf


# ---------------------------------------------------------------------------
# 3. The template
# ---------------------------------------------------------------------------


def first_fragments(spec: PosterSpec) -> dict[str, str]:
    """Each card's starting fragment: its figures, then its claims as written."""
    out = {}
    for section in spec.sections:
        parts = [f'<figure><img src="figures/{escape(name)}" alt=""></figure>'
                 for name in section.figures]  # fmt: skip
        parts += [
            f'<p data-spec-id="{c.id}">{escape(c.text)}</p>' for c in section.claims
        ]
        out[section.id] = "\n".join(parts)
    return out


def choose_template(
    pack: PosterPack, renderer: Any, asker: Asker | None, *, events: Emit | None = None
) -> None:
    """Show candidate templates until the user picks one, then lay it out."""
    spec = load_spec(pack.spec_path)
    header = load_header(pack.header_path)
    assert spec.orientation is not None  # submit_spec requires it
    qr = {field: pack.write_qr(field.removesuffix("_url"), link)
          for field in ("paper_url", "code_url")
          if (link := getattr(header, field))}  # fmt: skip
    values = placeholders(header, qr)
    fragments = first_fragments(spec)
    wide = _aspect(pack.figures / header.method_figure) >= limits.WIDE_METHOD_ASPECT
    from figo.poster.style.contract import load_style
    from figo.poster.style.parts import preferences

    prefer = preferences(load_style(pack))
    round_index = 0
    while True:
        round_index += 1
        options = templates.candidates(
            spec.orientation, {s.id for s in spec.sections},
            wide_method=wide, logos=bool(header.logos), seed=round_index,
            prefer=prefer,
        )  # fmt: skip
        shown = [_preview(pack, renderer, parts, values, fragments, round_index, i)
                 for i, parts in enumerate(options, 1)]  # fmt: skip
        write_json_atomic(pack.previews_dir / f"{round_index}" / "previews.json", shown)
        pick = _ask(pack, asker, shown, round_index)
        if pick is not None:
            break
    chosen = shown[pick]
    words = {card: tuple(r) for card, r in chosen["words"].items()}
    parts = templates.Parts(**chosen["parts"])
    pack.lay_out(parts.page(), values, words, fragments,
                 {**chosen["parts"], "round": round_index, "preview": chosen["image"]})  # fmt: skip


def _preview(
    pack: PosterPack, renderer: Any, parts: templates.Parts, values: dict[str, str],
    fragments: dict[str, str], round_index: int, number: int,
) -> dict[str, Any]:  # fmt: skip
    """Render one candidate with the spec's claims: its picture, and each card's
    word range from its measured area."""
    from PIL import Image

    page = parts.page()
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    page, _ = compose(page, fragments, {}, pack.figures)
    pack.copy_fonts(page)
    # The page links figures/ and assets/ relative to the pack's root.
    path = pack.root / "preview.html"
    path.write_text(page, encoding="utf-8")
    try:
        shot = render_poster(renderer, path)
    finally:
        path.unlink(missing_ok=True)
    folder = pack.previews_dir / f"{round_index}"
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.open(io.BytesIO(shot.png))
    image.thumbnail((PREVIEW_LONG_EDGE, PREVIEW_LONG_EDGE))
    name = folder / f"c{number}.png"
    image.save(name)
    words = {c.id: capacity(c) for c in shot.cards}
    said = {
        s.id: sum(len(c.text.split()) for c in s.claims)
        for s in load_spec(pack.spec_path).sections
    }
    tight = sorted(
        card for card, (_, high) in words.items() if said.get(card, 0) > high
    )
    return {
        "name": f"c{number}", "parts": parts.__dict__, "label": parts.label(),
        "image": str(name.relative_to(pack.root)), "words": words, "tight": tight,
    }  # fmt: skip


def capacity(card: CardFill) -> tuple[int, int]:
    """A card's word range: its text area once the heading and figure are out."""
    taken = sum(
        b["bottom"] - b["top"] for b in card.blocks
        if b["top"] is not None and b["element"].split(".")[0] in ("h2", "figure")
    )  # fmt: skip
    return templates.capacity(card.padding.w, card.padding.h - taken, card.line_px)


def _ask(
    pack: PosterPack, asker: Asker | None, shown: list[dict[str, Any]], round_index: int
) -> int | None:
    """The user's pick among ``shown``, or ``None`` for another set. Without an
    asker, the first candidate whose cards hold the spec's claims."""
    fits = [i for i, c in enumerate(shown) if not c["tight"]]
    recommended = fits[0] if fits else 0
    if asker is None:
        return recommended
    lines = [
        f"{c['name']}: {c['label']}"
        + (f" — too small for {', '.join(c['tight'])}" if c["tight"] else "")
        for c in shown
    ]
    question = Question(
        id=f"q-template-{round_index}",
        question="Which template should the poster use? Pick one, or ask for another set.",
        why="The cards' sizes, colours, and titlebar come from it; each card's word "
        "range is set from its area.",
        options=[*lines, ANOTHER],
        recommended=recommended,
        images=[str(pack.root / c["image"]) for c in shown],
        reply="options_or_text",
    )
    answer = asker.ask(question, accepted=Brief())
    if answer.option is not None and answer.option < len(shown):
        return answer.option
    return None


def _aspect(path: Path) -> float:
    from figo.utils.images import image_size

    width, height = image_size(path)
    return width / height if height else 0.0


#: What a resumed run does next, by status (:attr:`PosterPack.status`).
NEXT = {
    "new": "the brief session",
    "spec_ready": "the look, then a template",
    "styled": "a template",
    "filling": "the fill",
    "needs_decision": "the fill again, from its cards",
    "passed": "nothing: the poster was delivered",
}


def progress(pack: PosterPack) -> dict[str, Any]:
    """Where a pack stands, for a front end that resumes it: its status, the
    sessions so far, and what the run does next."""
    status = pack.status
    shown: dict[str, Any] = {
        "status": status,
        "next": NEXT.get(status, status),
        "sessions": [
            {"phase": s.get("phase"), "elapsed_s": s.get("elapsed_s"),
             "cost_usd": s.get("cost_usd"), "gate_passed": None}
            for s in pack.meta.get("sessions", [])
        ],
    }  # fmt: skip
    if fill := pack.meta.get("fill"):
        poster = pack.revision(fill["rounds"]) / "poster.png"
        if poster.is_file():
            shown["blueprint"] = str(poster)
    return shown


def summary(pack: PosterPack, status: str) -> dict[str, Any]:
    """Where a run ended and what to do next."""
    meta = pack.meta
    sessions = meta.get("sessions", [])
    out: dict[str, Any] = {
        "pack": str(pack.root),
        "status": status,
        "elapsed_s": round(sum(s.get("elapsed_s") or 0 for s in sessions), 1),
        "cost_usd": round(sum(s.get("cost_usd") or 0 for s in sessions), 4),
    }
    if status == "new":
        out["error"] = (
            "the brief session ended without a frozen spec; "
            f'`/figo-poster "{pack.root}"` tries again'
        )
    elif status == "spec_ready":
        out["next"] = f'`/figo-poster "{pack.root}"` chooses the look, then a template'
    elif status == "styled":
        out["next"] = f'`/figo-poster "{pack.root}"` chooses a template from the look'
    elif status in ("passed", "needs_decision"):
        fill = meta["fill"]
        out.update(
            gate={"passed": fill["passed"]}, rounds=fill["rounds"],
            poster=str(pack.revision(fill["rounds"]) / "poster.png"),
            exports=[fill["pdf"]], findings=fill["findings"],
            template=json.dumps({k: v for k, v in meta["template"].items()
                                 if k in ("layout", "style", "titlebar", "theme", "scan")}),
            next=f"the PDF is {fill['pdf']}" if fill["passed"] else
            f'`/figo-poster "{pack.root}"` fills it again from its cards',
        )  # fmt: skip
    return out
