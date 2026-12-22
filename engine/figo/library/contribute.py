"""Adding your own figures and posters to the libraries from one folder.

A contribution is a folder anyone can put together by hand, with no other
tool (docs/library-contributing.md walks through it):

    my-figures/
      library.json        the source's name and one record per picture
      figures/*.png       method figures (PNG, JPEG, or WebP)
      posters/*.jpg       conference posters (any of the same formats)

:func:`read` checks the whole folder and names every problem before
anything is written; :func:`add` then files the pictures into the exemplar
library and the poster library, kept: the person who wrote the records
picked them. Labels a record leaves out (topics, structure, a poster's
layout) are read later by ``figo library label``; how a picture is drawn by
``figo library analyze``, unless the record already says.

This module reads only the folder and writes only through the libraries'
own classes, so the rest of figo never depends on it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from figo.library.posters import ABSTRACT_CHARS, Poster, PosterLibrary
from figo.library.store import Exemplar, Library
from figo.library.taxonomy import POSTER_LAYOUTS, STRUCTURES, TOPICS

MANIFEST = "library.json"
#: The sources figo's own importers fill; a contribution may not reuse one,
#: so it never replaces their records.
RESERVED = frozenset({"paperbanana-ref", "figurebench-dev", "figo-ref"})
#: A source or a picture's name: lowercase, digits, ``-``, ``.``, ``_``.
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
#: Characters of the method text kept with a figure (as the importers keep).
TEXT_CHARS = 2400
#: Smallest picture that is still useful as a reference, in pixels: a
#: figure's width, a poster's longer side. The libraries' smallest are about
#: this size; below it labels and strokes are no longer readable.
MIN_FIGURE_WIDTH = 600
MIN_POSTER_SIDE = 800
#: Problems listed in one error, so a broken folder does not print hundreds.
SHOWN = 20


@dataclass
class Contribution:
    """A checked folder: what :func:`add` will file."""

    source: str
    #: Each figure's record and picture file.
    figures: list[tuple[Exemplar, Path]] = field(default_factory=list)
    posters: list[tuple[Poster, Path]] = field(default_factory=list)


def read(folder: Path) -> Contribution:
    """Read and check ``folder``; nothing is written.

    Raises:
        ValueError: Naming every problem found (up to :data:`SHOWN`).
    """
    path = folder / MANIFEST
    if not path.is_file():
        raise ValueError(f"{folder} has no {MANIFEST}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: not JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected an object with source, figures, posters")
    problems: list[str] = []
    source = str(data.get("source") or "")
    if not NAME.fullmatch(source):
        problems.append(
            "source: give a short lowercase name, e.g. my-lab (letters, digits, - . _)"
        )
    elif source in RESERVED:
        problems.append(f"source: {source} is figo's own; pick another name")
    contribution = Contribution(source)
    figures = data.get("figures") or []
    posters = data.get("posters") or []
    if not isinstance(figures, list) or not isinstance(posters, list):
        raise ValueError(f"{path}: figures and posters must be lists")
    if not figures and not posters:
        problems.append("nothing to add: figures and posters are both empty")
    # Names are checked across both lists first, so a repeat is reported
    # even when the record has other problems.
    seen: set[str] = set()
    for kind, records in (("figures", figures), ("posters", posters)):
        for index, record in enumerate(records):
            if isinstance(record, dict) and NAME.fullmatch(
                name := str(record.get("name") or "")
            ):
                if name in seen:
                    problems.append(f"{kind}[{index}]: name repeats {name!r}")
                seen.add(name)
    for index, record in enumerate(figures):
        where = f"figures[{index}]"
        if (found := _figure(folder, source, record, where, problems)) is not None:
            contribution.figures.append(found)
    for index, record in enumerate(posters):
        where = f"posters[{index}]"
        if (found := _poster(folder, source, record, where, problems)) is not None:
            contribution.posters.append(found)
    if problems:
        more = len(problems) - SHOWN
        listed = "\n".join(f"  - {p}" for p in problems[:SHOWN])
        tail = f"\n  ... and {more} more" if more > 0 else ""
        raise ValueError(f"{path} has {len(problems)} problems:\n{listed}{tail}")
    return contribution


def add(
    contribution: Contribution, papers: Library, posters: PosterLibrary
) -> dict[str, int]:
    """File a checked contribution into both libraries; returns how many of each.

    Adding the same folder again replaces its records and keeps the labels
    and analysis read since (the libraries' ``add`` does).
    """
    from figo.library.importers import as_png

    for exemplar, image in contribution.figures:
        papers.add(exemplar, as_png(image.read_bytes()))
    for poster, image in contribution.posters:
        posters.add(poster, image.read_bytes())
    if contribution.figures:
        papers.save()
    if contribution.posters:
        posters.save()
    return {"figures": len(contribution.figures), "posters": len(contribution.posters)}


def _figure(
    folder: Path, source: str, record: Any, where: str, problems: list[str]
) -> tuple[Exemplar, Path] | None:
    if not isinstance(record, dict):
        problems.append(f"{where}: expected an object")
        return None
    fields = _common(folder, record, where, problems)
    caption = str(record.get("caption") or "").strip()
    if not caption:
        problems.append(f"{where}: caption is required (the figure's caption)")
    topics = _topics(record, where, problems)
    structure = str(record.get("structure") or "")
    if structure and structure not in STRUCTURES:
        problems.append(
            f"{where}: structure {structure!r} is not one of {', '.join(STRUCTURES)}"
        )
    if fields is None or not caption:
        return None
    name, image, size = fields
    if size[0] < MIN_FIGURE_WIDTH:
        problems.append(
            f"{where}: {image.name} is {size[0]} px wide; give at least "
            f"{MIN_FIGURE_WIDTH} px"
        )
        return None
    exemplar = Exemplar(
        id=f"{source}/{name}",
        paper=str(record["paper"]).strip(),
        caption=caption,
        text=str(record.get("text") or "").strip()[:TEXT_CHARS],
        topics=topics,
        structure=structure if structure in STRUCTURES else "",
        origin=_origin(source, record),
        review="keep",
        analysis=str(record.get("analysis") or "").strip(),
    )
    return exemplar, image


def _poster(
    folder: Path, source: str, record: Any, where: str, problems: list[str]
) -> tuple[Poster, Path] | None:
    if not isinstance(record, dict):
        problems.append(f"{where}: expected an object")
        return None
    fields = _common(folder, record, where, problems)
    topics = _topics(record, where, problems)
    layout = str(record.get("layout") or "")
    if layout and layout not in POSTER_LAYOUTS:
        problems.append(
            f"{where}: layout {layout!r} is not one of {', '.join(POSTER_LAYOUTS)}"
        )
    columns = record.get("columns") or 0
    if not isinstance(columns, int) or not 0 <= columns <= 8:
        problems.append(f"{where}: columns is a whole number from 1 to 8")
        columns = 0
    if fields is None:
        return None
    name, image, (width, height) = fields
    if max(width, height) < MIN_POSTER_SIDE:
        problems.append(
            f"{where}: {image.name} is {width}x{height} px; give at least "
            f"{MIN_POSTER_SIDE} px on its longer side"
        )
        return None
    # A poster is filed under its layout only once it has a column count too,
    # as the labeler leaves it; otherwise ``figo library poster label`` reads both.
    labeled = layout in POSTER_LAYOUTS and columns > 0
    poster = Poster(
        id=f"{source}/{name}",
        paper=str(record["paper"]).strip(),
        abstract=str(record.get("abstract") or "").strip()[:ABSTRACT_CHARS],
        orientation="portrait" if height > width else "landscape",
        width=width,
        height=height,
        layout=layout if labeled else "",
        columns=columns if labeled else 0,
        topics=topics,
        origin=_origin(source, record),
        review="keep",
        analysis=str(record.get("analysis") or "").strip(),
    )
    return poster, image


def _common(
    folder: Path, record: dict[str, Any], where: str, problems: list[str]
) -> tuple[str, Path, tuple[int, int]] | None:
    """The fields every record has: its name, its picture, its paper and license.

    Returns the name, the picture's path, and its size, or None after noting
    what is wrong.
    """
    ok = True
    name = str(record.get("name") or "")
    if not NAME.fullmatch(name):
        problems.append(
            f"{where}: name {name!r}: give a short lowercase name "
            "(letters, digits, - . _), unique in the folder"
        )
        ok = False
    if not str(record.get("paper") or "").strip():
        problems.append(f"{where}: paper is required (the paper's title)")
        ok = False
    if not str(record.get("license") or "").strip():
        problems.append(
            f"{where}: license is required (the license the picture is under, "
            "e.g. CC-BY-4.0); without one it cannot be shared"
        )
        ok = False
    relative = str(record.get("image") or "")
    image = (folder / relative).resolve()
    if not relative or not image.is_relative_to(folder.resolve()):
        problems.append(f"{where}: image must be a path inside the folder")
        return None
    if not image.is_file():
        problems.append(f"{where}: no picture at {relative}")
        return None
    try:
        size = _size(image)
    except OSError:
        problems.append(f"{where}: {relative} is not a picture figo can read")
        return None
    return (name, image, size) if ok else None


def _topics(record: dict[str, Any], where: str, problems: list[str]) -> list[str]:
    topics = record.get("topics") or []
    if not isinstance(topics, list):
        problems.append(f"{where}: topics is a list of topic ids")
        return []
    unknown = [t for t in topics if t not in TOPICS]
    if unknown:
        problems.append(f"{where}: unknown topics {unknown}; use {', '.join(TOPICS)}")
    return [t for t in topics if t in TOPICS][:3]


def _origin(source: str, record: dict[str, Any]) -> dict[str, Any]:
    """Where the picture came from, as the dataset export reads it: the
    license under ``license`` (:func:`figo.library.dataset.figure_license`)."""
    origin = {
        "dataset": "contributed",
        "contributor": source,
        "license": str(record["license"]).strip(),
        "url": str(record.get("url") or ""),
    }
    if venue := str(record.get("venue") or ""):
        origin["venue"] = venue
    return origin


def _size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as image:
        image.verify()  # a truncated file fails here, not at the first resize
    with Image.open(path) as image:
        return image.size
