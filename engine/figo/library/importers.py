"""Filling the library: PaperBanana-Bench's reference split, FigureBench's
development split, ``figo-ref`` (figures picked from conference papers,
from a paperdata export), labeling, and analysis.

PaperBanana-Bench (``dwzhu/PaperBananaBench`` on Hugging Face) publishes a
reference pool of 298 method diagrams (its ``ref`` split); the library
imports that split.

The file is pinned to a commit and checked by its SHA-256
(:mod:`figo.utils.hub`).
"""

from __future__ import annotations

import io
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

from figo.library.sheet import contact_sheet
from figo.library.store import Exemplar, Library
from figo.library.taxonomy import STRUCTURES, TOPICS
from figo.planner.base import Consult
from figo.utils.hub import Pinned, hub_file
from figo.utils.images import jpeg, scale_png
from figo.utils.logging import get_logger

logger = get_logger("library")

#: The reference split, pinned: dataset, commit, file, and its SHA-256.
PAPERBANANA_REF = Pinned(
    "dwzhu/PaperBananaBench",
    "2ac62aa3e9118d0ea8d169d00a8c3b0f05b9cb09",
    "data/diagram/ref-00000-of-00001.parquet",
    "bb571a58c01c58fae8288427719cd89bfb3fd58b4a9ff7f1a6ece89f243fa23c",
)
SOURCE = "paperbanana-ref"
#: Characters of the method section kept with an exemplar.
TEXT_CHARS = 2400
#: Figures labeled per question. Four fill a 2 x 2 sheet, each large enough
#: that its structure is read from the drawing, not guessed from a thumbnail.
LABEL_BATCH = 4


def import_paperbanana_ref(
    library: Library, *, transport: httpx.BaseTransport | None = None
) -> int:
    """Add the reference split to ``library``; returns how many figures were added.

    Each exemplar's topic is its PaperBanana category; :func:`label` reads
    its structure off the figure.
    """
    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(hub_file(PAPERBANANA_REF, transport)))
    added = 0
    for row in table.to_pylist():
        exemplar = Exemplar(
            id=f"{SOURCE}/{row['id']}",
            paper=re.sub(r"\.pdf$", "", row["source_pdf"]),
            caption=row["visual_intent"],
            text=row["content"][:TEXT_CHARS],
            topics=[row["category"]],
            origin={
                "dataset": PAPERBANANA_REF[0],
                "revision": PAPERBANANA_REF[1],
                "category": row["category"],
                "section": row["method_section_title"],
            },
        )
        library.add(exemplar, as_png(row["image"]["bytes"]))
        added += 1
    library.save()
    return added


#: FigureBench's development split (``WestlakeNLP/FigureBench``, CC-BY-4.0):
#: 3,000 arXiv papers, each with the figure that best shows its method.
FIGUREBENCH_DEV = Pinned(
    "WestlakeNLP/FigureBench",
    "4acdb1335432a3ddeecd567f5f678eaa7890af45",
    "data/dev.parquet",
    "42d8a79298aaf47ca93a4e0c5d82c3680fdb7499e1fc2a40ddc6060de1a0ce1e",
)


def import_figurebench_dev(
    library: Library,
    images: Path,
    *,
    since: str = "",
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Add FigureBench's development split; returns how many figures were added.

    Its 3,000 images (3 GB) are downloaded beforehand into ``images``, laid
    out as on the Hub (``<arXiv id>/<file>.png``); a missing one is skipped.
    Each row is a prompt holding the paper's LaTeX, from the introduction
    on: the figure's caption is read from the figure environment that
    includes it, and the text from the rest. The split has no titles, so a
    figure's paper is its arXiv id.

    Args:
        since: The earliest arXiv month kept, as ``YYMM`` (``2401``): older
            figures follow older drawing habits.
    """
    import pyarrow.parquet as pq

    table = pq.read_table(io.BytesIO(hub_file(FIGUREBENCH_DEV, transport)))
    added = 0
    for row in table.to_pylist():
        name = row["images"][0].removeprefix("images/")
        path = images / name
        if not path.is_file():
            continue
        latex = row["messages"][1]["content"].split("\n", 1)[-1]
        arxiv = name.split("/", 1)[0]
        if arxiv[:4] < since:  # new-style arXiv ids start with YYMM
            continue
        exemplar = Exemplar(
            id=f"figurebench-dev/{arxiv}",
            paper=f"arXiv:{arxiv}",
            caption=_caption(latex, Path(name).stem.split("_", 1)[-1]),
            text=_FIGURES.sub(" ", latex)[:TEXT_CHARS].strip(),
            origin={"dataset": FIGUREBENCH_DEV[0], "revision": FIGUREBENCH_DEV[1],
                    "arxiv": arxiv},
        )  # fmt: skip
        try:
            png = as_png(path.read_bytes())
        except OSError:  # a download cut short; importing again adds it later
            logger.warning("skipping %s: the image is incomplete", name)
            continue
        library.add(exemplar, png)
        added += 1
    library.save()
    return added


#: A LaTeX figure environment, starred or not.
_FIGURES = re.compile(r"\\begin\{figure\*?\}.*?\\end\{figure\*?\}", re.DOTALL)


def _caption(latex: str, stem: str) -> str:
    """The caption of the figure environment that includes ``stem``; "" if none does."""
    for figure in _FIGURES.findall(latex):
        if stem.lower() in figure.lower() and (start := figure.find("\\caption{")) >= 0:
            return _braced(figure, start + len("\\caption{"))
    return ""


def _braced(text: str, start: int) -> str:
    """The text from ``start`` to its closing brace, with labels and spacing tidied."""
    depth = 1
    # An unclosed brace takes the rest of the text.
    end = len(text)
    for index in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            end = index
            break
    body = re.sub(r"\\label\{[^}]*\}", "", text[start:end])
    return " ".join(body.split())


def as_png(data: bytes) -> bytes:
    """``data`` as an RGB PNG on white: a transparent figure goes on a page."""
    from PIL import Image

    picture = Image.open(io.BytesIO(data))
    if picture.mode in ("RGBA", "LA", "P"):
        picture = picture.convert("RGBA")
        page = Image.new("RGB", picture.size, "white")
        page.paste(picture, mask=picture.getchannel("A"))
        picture = page
    buffer = io.BytesIO()
    picture.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()


#: Figo's own references: figures a person picked from conference papers
#: (2026 CCF-A so far), collected by paperdata and read from its exported folder.
PAPERDATA_SOURCE = "figo-ref"


def import_paperdata(
    library: Library, folder: Path, *, selection: Path | None = None
) -> int:
    """Add a paperdata collection: ``folder/manifest.json`` and its images.

    paperdata is a separate project; figo reads only what it exports, never
    its code. A person picked every figure that comes in, so they come in
    kept: every figure in the manifest, or with ``selection`` (a review
    page's ``selection.json``, ``{"kept": [figure id, ...]}``) only those.
    Papers are keyed by ``paper_id`` (a conference id) or by
    ``arxiv_id``; the method text is the figure's own when it has one. A topic
    the collector could not tell (``unknown``) is left for :func:`label`. A
    missing image is skipped.
    """
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    papers = {
        paper.get("paper_id") or paper["arxiv_id"]: paper
        for paper in manifest["papers"]
    }
    figures = manifest["figures"]
    if selection is not None:
        kept = json.loads(selection.read_text(encoding="utf-8"))["kept"]
        known = {figure["id"]: figure for figure in figures}
        if unknown := [fid for fid in kept if fid not in known]:
            raise ValueError(
                f"{selection.name} names figures {folder.name} lacks: {unknown[:5]}"
            )
        figures = [known[fid] for fid in kept]
    added = 0
    for figure in figures:
        path = folder / figure["image"]
        if not path.is_file():
            logger.warning("skipping %s: no image at %s", figure["id"], path)
            continue
        key = figure.get("paper_id") or figure["id"].split("/")[1]
        paper = papers[key]
        topic = figure.get("topic") or ""
        method = figure.get("method") or paper.get("method") or ""
        exemplar = Exemplar(
            id=f"{PAPERDATA_SOURCE}/{key}-fig{int(figure['number']):02d}",
            paper=paper["title"],
            caption=figure["caption"],
            text=method[:TEXT_CHARS],
            topics=[topic] if topic in TOPICS else [],
            origin={
                "dataset": "paperdata",
                "venue": paper.get("venue", ""),
                "arxiv": paper.get("arxiv_url") or "",
                "license": paper.get("license", ""),
                "distinctions": figure.get("distinctions")
                or paper.get("distinctions")
                or [],
                "proceedings": figure.get("proceedings_url")
                or figure.get("paper_pdf_url")
                or paper.get("paper_pdf_url")
                or "",
            },
            review="keep",
        )
        library.add(exemplar, as_png(path.read_bytes()))
        added += 1
    library.save()
    return added


def label(library: Library, consult: Consult, *, relabel: bool = False) -> int:
    """Read each exemplar's structure, and its topics where it has none, with
    a model, in batches.

    A batch is a few figures with their captions; the answer is one JSON
    object per figure. Unknown labels are dropped, so a figure keeps its old
    labels rather than gaining invented ones; topics a source gave (a
    PaperBanana category) stay.
    """
    pending = [e for e in library.all() if relabel or not e.structure]
    done = 0
    for start in range(0, len(pending), LABEL_BATCH):
        batch = pending[start : start + LABEL_BATCH]
        # One numbered sheet rather than a file per figure: the model reads one
        # image instead of choosing among ten files (given ten, it answered
        # from the captions alone).
        sheet = jpeg(contact_sheet(library, batch, columns=2, first=0))
        try:
            answer = consult(_label_prompt(batch), {"figures.jpg": sheet})
        except Exception as exc:  # one failed batch must not cost the others
            logger.warning("labeling %s failed: %s", batch[0].id, exc)
            continue
        for index, labels in parse_labels(answer).items():
            if index >= len(batch):
                continue
            exemplar = batch[index]
            topics = (
                exemplar.topics
                or [t for t in labels.get("topics", []) if t in TOPICS][:3]
            )
            structure = labels.get("structure")
            if topics and structure in STRUCTURES:
                exemplar.topics, exemplar.structure = topics, structure
                library.update(exemplar)
                done += 1
        library.save()  # after every batch, so an interruption keeps the work
    return done


def _label_prompt(batch: list[Exemplar]) -> str:
    topics = "\n".join(f"- {key}: {name}" for key, name in TOPICS.items())
    structures = "\n".join(f"- {key}: {about}" for key, about in STRUCTURES.items())
    figures = "\n".join(f"{i}: {e.caption[:300]}" for i, e in enumerate(batch))
    return (
        "Label each method figure of an AI paper. First read figures.jpg: the "
        "figures, each under its number. Judge the structure from the picture; the "
        "captions only help.\n\n"
        f"Topics (1 to 3 ids, primary first):\n{topics}\n\n"
        f"Structures (one id, how the figure is composed):\n{structures}\n\n"
        f"Figures and captions:\n{figures}\n\n"
        'Answer with JSON only: {"0": {"topics": [...], "structure": "..."}, ...}'
    )


#: Longest side of a figure shown for analysis: palette and strokes stay
#: readable, and the JPEG stays under the agent SDK's 1 MB message limit.
ANALYSIS_SIDE = 1600


def analyze(
    library: Library,
    consult: Consult,
    instructions: str,
    *,
    ids: list[str] | None = None,
    redo: bool = False,
    workers: int = 1,
) -> int:
    """Read how each kept figure is drawn, once, and store it; returns how many.

    ``instructions`` say what to read (the figure task's ``read-exemplar``
    skill supplies them), so the rule lives in one place. Only figures a
    person kept are read: the others are never used. One figure per
    question, at full detail, ``workers`` questions at a time; a failed one
    is skipped and tried next time.
    """
    pending = [
        e for e in library.usable()
        if (ids is None or e.id in ids) and (redo or not e.analysis)
    ]  # fmt: skip
    prompt = _analysis_prompt(instructions)

    def read(exemplar: Exemplar) -> str:
        image = scale_png(
            library.image_path(exemplar.id).read_bytes(), max_side=ANALYSIS_SIDE
        )
        return consult(prompt, {"figure.jpg": jpeg(image)})

    done = 0
    # The questions run in threads; only this thread touches the library, so
    # each answer is stored and saved in turn and an interruption keeps them.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(read, e): e for e in pending}
        for future in as_completed(futures):
            exemplar = futures[future]
            try:
                answer = future.result()
            except Exception as exc:  # one failed figure must not cost the others
                logger.warning("analyzing %s failed: %s", exemplar.id, exc)
                continue
            if answer.strip():
                exemplar.analysis = answer.strip()
                library.save()
                done += 1
    return done


def _analysis_prompt(instructions: str) -> str:
    return (
        "figure.jpg is a method figure from an AI paper, kept as an exemplar of good "
        "figure design. Read it at full detail, then write its analysis as the "
        "instructions below say: Markdown, one short paragraph per numbered point, "
        "headed by the point's name in bold. Describe how it is drawn; name its "
        "parts only as far as needed to place them. Answer with the analysis only.\n\n"
        f"{instructions.strip()}"
    )


def parse_labels(answer: str) -> dict[int, dict]:
    match = re.search(r"\{.*\}", answer, re.DOTALL)
    if not match:
        return {}
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return {
        int(k): v for k, v in data.items() if str(k).isdigit() and isinstance(v, dict)
    }
