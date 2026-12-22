"""The poster library: other papers' conference posters, one JPEG and one record each.

    library/poster/
      index.json                                    every record; the truth
      <orientation>/<layout>/<source>/<name>.jpg    the poster, under its layout
      <orientation>/unlabeled/<source>/<name>.jpg   a poster with no layout yet

Like the exemplar library (:mod:`figo.library.store`), the folders are for a
person browsing and the index is the truth: a poster's file follows its
record, and the next :meth:`PosterLibrary.save` moves it when its layout
changes. Orientation comes from the picture's size; layout, column count, and
topics are read by a model (:func:`label`). How a poster is drawn is read
once more, in detail, by :func:`analyze` and kept in ``analysis``: the
abstract says what the paper is about, but a poster reference lends its
design, so the analysis is what a blueprint or a style discussion reads.

Posters are kept as JPEG at :data:`POSTER_SIDE` on their longer side: the
library travels in a dataset (:mod:`figo.library.dataset`; git does not
carry it), and a poster's text and layout stay readable at that size, while
the originals (about 4000 px, 3 MB each) would add 2 GB.

The poster style phase (:mod:`figo.poster.style`) reads it: per library
layout it searches (orientation, layout, topic, and text over the recorded
analysis), keeps a set, and induces the look the templates then follow. The
paper being drawn is never returned. The image-model blueprint (design §18.3
step 4) may use the same sets later.
"""

from __future__ import annotations

import io
import json
import math
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from figo.library.importers import parse_labels
from figo.library.search import bm25, normal_title, tokens
from figo.library.store import Review, library_dir
from figo.library.taxonomy import POSTER_LAYOUTS, TOPICS
from figo.planner.base import Consult
from figo.utils.io import read_json, write_bytes_atomic, write_json_atomic
from figo.utils.logging import get_logger

logger = get_logger("library")

INDEX = "index.json"
UNLABELED = "unlabeled"
#: Longer side of a stored poster, in pixels.
POSTER_SIDE = 2400
JPEG_QUALITY = 90
#: Characters of the abstract kept with a poster.
ABSTRACT_CHARS = 2000
#: Posters labeled per question, on a 2 x 2 sheet; each cell is large enough
#: that the columns are counted from the picture, not guessed.
LABEL_BATCH = 4
SHEET_CELL = 900
#: Longest side of the image a poster's analysis is read from, px.
ANALYSIS_SIDE = 1600
#: Fewest posters of the asked topic before a search keeps only that topic.
MIN_IN_TOPIC = 2

Orientation = Literal["landscape", "portrait"]


def poster_dir() -> Path:
    """Where the user's poster library lives: ``<home>/library/poster``."""
    return library_dir() / "poster"


@dataclass
class Poster:
    """One conference poster of another paper, with how it is laid out."""

    #: ``<source>/<name>``, e.g. ``figo-ref/iclr-10006907``.
    id: str
    paper: str
    abstract: str
    orientation: Orientation
    #: The original poster's size in pixels, before it was scaled down.
    width: int
    height: int
    #: A :data:`~figo.library.taxonomy.POSTER_LAYOUTS` id, or "" until labeled.
    layout: str = ""
    #: Main columns of cards, counted from the picture; 0 until labeled.
    columns: int = 0
    #: :data:`~figo.library.taxonomy.TOPICS` ids, primary first.
    topics: list[str] = field(default_factory=list)
    #: Where it came from: venue, program page, paper, original image URL.
    origin: dict[str, Any] = field(default_factory=dict)
    review: Review = ""
    #: How the poster is drawn, read once from the picture
    #: (:func:`analyze`); "" until read.
    analysis: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PosterLibrary:
    """The posters under ``root``, indexed in one JSON file."""

    def __init__(self, root: Path) -> None:
        self.root = root
        index = root / INDEX
        records = read_json(index) if index.is_file() else []
        self._items = {item["id"]: Poster(**item) for item in records}
        #: Where each poster's file is now; :meth:`save` moves the ones whose
        #: record says otherwise.
        self._files = {p.id: self._file(p) for p in self._items.values()}

    @classmethod
    def default(cls) -> PosterLibrary:
        return cls(poster_dir())

    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> list[Poster]:
        return list(self._items.values())

    def usable(self) -> list[Poster]:
        """The posters a person kept."""
        return [p for p in self._items.values() if p.review == "keep"]

    def get(self, poster_id: str) -> Poster:
        """Raises: KeyError if there is no such poster."""
        return self._items[poster_id]

    def image_path(self, poster_id: str) -> Path:
        """Raises: KeyError if there is no such poster."""
        return self._files[poster_id]

    def _file(self, poster: Poster) -> Path:
        return (
            self.root
            / poster.orientation
            / (poster.layout or UNLABELED)
            / f"{poster.id}.jpg"
        )

    def add(self, poster: Poster, image: bytes) -> None:
        """Store the poster (any image format; scaled and saved as JPEG) and
        keep its record; call :meth:`save` after a batch. Importing a poster
        again keeps its review, labels, and analysis."""
        if previous := self._items.get(poster.id):
            poster.review = previous.review or poster.review
            poster.layout = poster.layout or previous.layout
            poster.columns = poster.columns or previous.columns
            poster.topics = poster.topics or previous.topics
            poster.analysis = poster.analysis or previous.analysis
            self._files[poster.id].unlink(missing_ok=True)
        path = self._file(poster)
        write_bytes_atomic(path, _scaled_jpeg(image))
        self._items[poster.id] = poster
        self._files[poster.id] = path

    def save(self) -> None:
        """Write the index, and move each file whose layout changed to its folder."""
        for poster in self._items.values():
            target = self._file(poster)
            if self._files[poster.id] != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                self._files[poster.id].replace(target)
                self._files[poster.id] = target
        write_json_atomic(
            self.root / INDEX, [item.to_dict() for item in self._items.values()]
        )


def _scaled_jpeg(image: bytes) -> bytes:
    from PIL import Image

    from figo.utils.images import open_rgb

    # Bytes already in the shape the library keeps are written as they are:
    # a pull must not re-encode what an export shipped.
    with Image.open(io.BytesIO(image)) as probe:
        if probe.format == "JPEG" and max(probe.size) <= POSTER_SIDE:
            return image
    picture = open_rgb(image)
    if max(picture.size) > POSTER_SIDE:
        factor = POSTER_SIDE / max(picture.size)
        size = (round(picture.width * factor), round(picture.height * factor))
        picture = picture.resize(size, Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buffer.getvalue()


def import_posters(library: PosterLibrary, folder: Path, *, source: str) -> int:
    """Add a paperdata collection's conference posters: ``folder/manifest.json``
    and its images; returns how many.

    Only figures whose ``asset_type`` is ``conference_poster`` come in, kept: a
    person picked the collection. A missing image is skipped.
    """
    from figo.utils.images import image_size

    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    papers = {paper["paper_id"]: paper for paper in manifest["papers"]}
    added = 0
    for figure in manifest["figures"]:
        if figure.get("asset_type") != "conference_poster":
            continue
        path = folder / figure["image"]
        if not path.is_file():
            logger.warning("skipping %s: no image at %s", figure["id"], path)
            continue
        # Figure ids are "<venue>/<paper_id>/poster".
        key = figure["id"].split("/")[1]
        paper = papers[key]
        width, height = image_size(path)
        poster = Poster(
            id=f"{source}/{key}",
            paper=paper["title"],
            abstract=(paper.get("abstract") or "")[:ABSTRACT_CHARS],
            orientation="portrait" if height > width else "landscape",
            width=width,
            height=height,
            origin={
                "dataset": "paperdata",
                "venue": paper.get("venue", ""),
                "program": paper.get("program_url") or "",
                "paper": paper.get("openreview_url") or paper.get("arxiv_url") or "",
                "pdf": paper.get("paper_pdf_url") or "",
                "image": figure.get("source_url") or "",
            },
            review="keep",
        )
        library.add(poster, path.read_bytes())
        added += 1
    library.save()
    return added


def search(
    library: PosterLibrary,
    query: str,
    *,
    orientation: Orientation,
    layout: str | None = None,
    topic: str | None = None,
    exclude_papers: Iterable[str] = (),
    limit: int = 8,
) -> list[Poster]:
    """The ``limit`` kept posters of ``orientation`` that best fit ``query``.

    Args:
        query: What the new poster is about (its title and claims), and the look
            wanted; the paper's title, abstract, and analysis are matched.
        layout: Keep only this library layout: one direction's set.
        topic: Prefer posters of this topic when at least two have it.
        exclude_papers: Titles whose posters must not come back: the paper
            being drawn, so a run never copies its own poster.
        limit: How many to return.
    """
    excluded = {normal_title(title) for title in exclude_papers if title}
    pool = [
        poster
        for poster in library.usable()
        if poster.orientation == orientation
        and poster.layout
        and normal_title(poster.paper) not in excluded
    ]
    if layout:
        pool = [poster for poster in pool if poster.layout == layout]
    if topic:
        in_topic = [poster for poster in pool if topic in poster.topics]
        if len(in_topic) >= MIN_IN_TOPIC:
            pool = in_topic
    documents = [tokens(f"{p.paper} {p.abstract} {p.analysis}") for p in pool]
    scores = bm25(tokens(query), documents)
    ranked = sorted(zip(pool, scores, strict=True), key=lambda item: -item[1])
    return [poster for poster, _ in ranked[:limit]]


def label(
    library: PosterLibrary,
    consult: Consult,
    *,
    relabel: bool = False,
    workers: int = 1,
) -> int:
    """Read each poster's layout, column count, and topics with a model, a
    few posters per question; returns how many were labeled.

    Unknown labels are dropped, so a poster keeps its old labels rather than
    gaining invented ones. A failed batch is skipped and tried next time.
    """
    pending = [p for p in library.all() if relabel or not p.layout]
    batches = [
        pending[i : i + LABEL_BATCH] for i in range(0, len(pending), LABEL_BATCH)
    ]

    def ask(batch: list[Poster]) -> str:
        return consult(
            _label_prompt(batch),
            {"posters.jpg": _sheet(library, batch)},
        )

    done = 0
    # The questions run in threads; only this thread touches the library, so
    # each answer is stored and saved in turn and an interruption keeps them.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(ask, batch): batch for batch in batches}
        for future in as_completed(futures):
            batch = futures[future]
            try:
                answer = future.result()
            except Exception as exc:  # one failed batch must not cost the others
                logger.warning("labeling %s failed: %s", batch[0].id, exc)
                continue
            for index, labels in parse_labels(answer).items():
                if index >= len(batch):
                    continue
                poster = batch[index]
                layout = labels.get("layout")
                columns = labels.get("columns")
                topics = [t for t in labels.get("topics", []) if t in TOPICS][:3]
                if (
                    layout in POSTER_LAYOUTS
                    and isinstance(columns, int)
                    and 1 <= columns <= 8
                    and topics
                ):
                    poster.layout, poster.columns, poster.topics = (
                        layout,
                        columns,
                        topics,
                    )
                    done += 1
            library.save()
    return done


def analyze(
    library: PosterLibrary,
    consult: Consult,
    instructions: str,
    *,
    ids: list[str] | None = None,
    redo: bool = False,
    workers: int = 1,
) -> int:
    """Read how each kept poster is drawn, once, and store it; returns how many.

    ``instructions`` say what to read (the poster task's ``read-poster`` skill
    supplies them), so the rule lives in one place. Only posters a person kept
    are read. One poster per question, at the stored size, ``workers``
    questions at a time; a failed one is skipped and tried next time.
    """
    pending = [
        p
        for p in library.usable()
        if (ids is None or p.id in ids) and (redo or not p.analysis)
    ]
    prompt = _analysis_prompt(instructions)

    def read(poster: Poster) -> str:
        return consult(
            prompt, {"poster.jpg": _analysis_image(library.image_path(poster.id))}
        )

    done = 0
    # The questions run in threads; only this thread touches the library, so
    # each answer is stored and saved in turn and an interruption keeps them.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(read, p): p for p in pending}
        for future in as_completed(futures):
            poster = futures[future]
            try:
                answer = future.result()
            except Exception as exc:  # one failed poster must not cost the others
                logger.warning("analyzing %s failed: %s", poster.id, exc)
                continue
            if answer.strip():
                poster.analysis = answer.strip()
                library.save()
                done += 1
    return done


def _analysis_image(path: Path) -> bytes:
    """The stored poster as a JPEG at :data:`ANALYSIS_SIDE`, as the figure
    library sends its figures: enough to read the layout and text, small
    enough for a model's image limit."""
    from figo.utils.images import jpeg, scale_png

    return jpeg(scale_png(path.read_bytes(), max_side=ANALYSIS_SIDE))


def _analysis_prompt(instructions: str) -> str:
    return (
        "poster.jpg is a conference poster of an AI paper, kept as a reference of "
        "good poster design. Read it at full detail, then write its analysis as the "
        "instructions below say: Markdown, one short paragraph per numbered point, "
        "headed by the point's name in bold. Describe how it is laid out; name its "
        "content only as far as needed to place things. Answer with the analysis "
        "only.\n\n"
        f"{instructions.strip()}"
    )


def _sheet(library: PosterLibrary, batch: Sequence[Poster]) -> bytes:
    """The batch's posters on one numbered sheet (0, 1, ...), for labeling."""
    return sheet(library, batch, columns=2, cell=SHEET_CELL, quality=85)


def sheet(
    library: PosterLibrary,
    posters: Sequence[Poster],
    *,
    columns: int = 3,
    cell: int = 600,
    quality: int = 85,
) -> bytes:
    """The posters in a grid, each tagged with its number from 1, as one JPEG an
    agent can look at in one go (the figure library's contact sheet, for posters)."""
    from PIL import Image, ImageDraw, ImageFont

    if not posters:
        raise ValueError("a sheet needs at least one poster")
    pad, caption = 12, 30
    rows = max(1, math.ceil(len(posters) / columns))
    grid = Image.new("RGB", (columns * cell, rows * cell), "white")
    draw = ImageDraw.Draw(grid)
    font = ImageFont.load_default(24)
    for index, poster in enumerate(posters):
        x, y = (index % columns) * cell, (index // columns) * cell
        with Image.open(library.image_path(poster.id)) as picture:
            picture = picture.convert("RGB")
            picture.thumbnail((cell - 2 * pad, cell - 2 * pad - caption))
            grid.paste(picture, (x + pad, y + pad + caption))
        draw.text(
            (x + pad, y + 4), f"{index + 1}. {poster.id}", fill="black", font=font
        )
    buffer = io.BytesIO()
    grid.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _label_prompt(batch: Sequence[Poster]) -> str:
    layouts = "\n".join(f"- {key}: {about}" for key, about in POSTER_LAYOUTS.items())
    topics = "\n".join(f"- {key}: {name}" for key, name in TOPICS.items())
    posters = "\n".join(
        f"{i}: {p.paper}. {p.abstract[:400]}" for i, p in enumerate(batch)
    )
    return (
        "Label each conference poster of an AI paper. First read posters.jpg: the "
        "posters, each under its red number. Judge the layout and the columns from "
        "the picture; the titles and abstracts are for the topics.\n\n"
        f"Layouts (one id, how the body under the title bar is arranged):\n{layouts}\n\n"
        "Columns: how many main columns of cards the body has (an integer; 1 for "
        "a poster read only in rows).\n\n"
        f"Topics (1 to 3 ids, primary first):\n{topics}\n\n"
        f"Posters:\n{posters}\n\n"
        'Answer with JSON only: {"0": {"layout": "...", "columns": 3, '
        '"topics": [...]}, ...}'
    )
