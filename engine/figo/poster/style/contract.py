"""The poster's look, induced from a set of real posters per library layout.

A poster style session (``poster-style``) runs after the brief, before the
template is chosen. For each layout direction the library offers for the
poster's orientation it searches the poster library
(``figo.library.posters``), keeps 2 to 8 posters of that layout, and reads the
look they share as a :class:`PosterStyle`. The user then picks one reference
poster per direction (:mod:`figo.poster.style.references`); the style and the
set are copied into the pack's ``style/`` (``style.json`` beside it), so a
resumed run does not search again.

The contract is structured, not prose, because the look has to land on the
template parts figo already has: a palette, a card chrome, a titlebar look,
and a text density, each named by one of the ids the prompt lists. A trait
fewer than half the set shows is refused, as in the figure task: one poster's
quirks are what the templates would otherwise copy.
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from figo.library.posters import Orientation, Poster, PosterLibrary
from figo.poster.pack import PosterPack
from figo.utils.io import read_json, write_json_atomic

#: The library layouts a poster's look is induced per, in the order offered:
#: the ones with too few posters are dropped by :func:`directions`.
DIRECTIONS = {
    "portrait": ("hero_band", "columns", "rows"),
    "landscape": ("hero_band", "columns", "wide_center", "rows"),
}
#: Fewest posters of a layout that make a set.
MIN_SET = 2
MAX_SET = 8
#: Longer side of a poster copied into the pack, px: the size the model reads.
STYLE_SIDE = 1600

#: Card chrome choices, each a look some template styles give.
CHROME = {
    "bordered": "a thin rule around each card",
    "filled": "a pale tinted fill in each card",
    "elevated": "white cards with a soft shadow",
    "left-bar": "a colored bar down each card's left edge",
    "tag": "a filled tag behind each card heading",
    "plain": "plain cards, set apart by white space",
    "bold": "heavy borders and a solid heading bar",
    "rule": "a rule under each card heading",
}
#: Titlebar looks.
TITLEBAR_LOOKS = {
    "band": "a full-width accent-colored title bar",
    "light": "a pale or white title bar with a thin rule",
}
#: How much text a card carries at this size.
DENSITIES = {
    "sparse": "short bullets and a lot of white space",
    "balanced": "two or three short bullets or sentences per card",
    "dense": "full sentences, cards filled to their bottoms",
}


class Swatch(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", description="e.g. #dbe8f7")
    role: str = Field(
        min_length=3,
        description="What the color marks, e.g. 'title bar', 'card fills'; never "
        "the color's own name, which the hex already gives.",
    )
    evidence: list[str] = Field(
        min_length=1,
        description="Ids of the set's posters that use it (a close hue counts): at "
        "least half the set.",
    )


class Choice(BaseModel):
    value: str = Field(
        min_length=3, description="One id from the list the prompt gives."
    )
    evidence: list[str] = Field(
        min_length=1, description="Ids of the set's posters that show it."
    )


class PosterStyle(BaseModel):
    """The look a set of posters shares, in the parts' vocabulary."""

    palette: list[Swatch] = Field(min_length=1, max_length=6)
    chrome: Choice
    titlebar: Choice
    density: Choice
    figures: str = Field(
        "",
        description="How the method figure and its caption sit, and what runs "
        "along the bottom; one sentence.",
    )

    def traits(self) -> list[tuple[str, list[str]]]:
        """Every laboured trait and the poster ids that show it, palette first."""
        return [
            (f"palette {swatch.hex} ({swatch.role})", swatch.evidence)
            for swatch in self.palette
        ] + [
            (f"{name} '{choice.value}'", choice.evidence)
            for name, choice in (
                ("chrome", self.chrome),
                ("titlebar", self.titlebar),
                ("density", self.density),
            )
        ]

    def summary(self) -> str:
        """One line for a prompt: the look the chosen parts carry."""
        palette = ", ".join(f"{s.role} {s.hex}" for s in self.palette)
        figures = f" Figures: {self.figures}" if self.figures else ""
        return (
            f"{CHROME[self.chrome.value]}; {TITLEBAR_LOOKS[self.titlebar.value]}; "
            f"{DENSITIES[self.density.value]}. Palette: {palette}.{figures}"
        )


class Induction(BaseModel):
    direction: str = Field(
        description="A library layout id, one of the directions the prompt lists."
    )
    ids: list[str] = Field(
        min_length=MIN_SET,
        max_length=MAX_SET,
        description="The set: poster ids of one layout, from find_posters.",
    )
    contract: PosterStyle


def directions(library: PosterLibrary, orientation: Orientation) -> tuple[str, ...]:
    """The layouts the library can offer a set for: at least two posters each."""
    counts: dict[str, int] = {}
    for poster in library.usable():
        if poster.orientation == orientation and poster.layout:
            counts[poster.layout] = counts.get(poster.layout, 0) + 1
    return tuple(
        layout for layout in DIRECTIONS[orientation] if counts.get(layout, 0) >= MIN_SET
    )


def load_style(pack: PosterPack) -> list[dict[str, Any]]:
    """Each direction's set and look, from ``style.json``; empty before the session."""
    path = pack.style_path
    return read_json(path) if path.is_file() else []


def styles_missing(pack: PosterPack, offered: tuple[str, ...]) -> list[str]:
    """The directions without a set yet."""
    kept = {record["direction"] for record in load_style(pack)}
    return [direction for direction in offered if direction not in kept]


def style_complete(pack: PosterPack, offered: tuple[str, ...]) -> bool:
    """Whether every direction has its set and the user picked each reference."""
    if styles_missing(pack, offered):
        return False
    return all("reference" in record for record in load_style(pack))


def set_problems(
    item: Induction,
    allowed: dict[str, Poster],
    offered: tuple[str, ...],
    orientation: Orientation,
    counts: dict[str, int],
) -> list[str]:
    """Why a set is refused: unknown or repeated posters, another layout, or a
    trait fewer than half the set shows."""
    if unknown := [poster_id for poster_id in item.ids if poster_id not in allowed]:
        return [f"not in the library: {unknown}"]
    if len(set(item.ids)) < len(item.ids):
        return ["a poster appears twice in the set"]
    if item.direction not in offered:
        return [
            f"'{item.direction}' is not a direction offered; use one of: "
            + ", ".join(offered)
        ]
    problems = []
    members = set(item.ids)
    layouts = sorted({allowed[poster_id].layout for poster_id in item.ids})
    if layouts != [item.direction]:
        # The mixed fallback: only when the direction has too few posters, and
        # only within the poster's orientation.
        eligible = counts.get(item.direction, 0) < MIN_SET and all(
            allowed[poster_id].orientation == orientation for poster_id in item.ids
        )
        if not eligible:
            problems.append(
                f"the set mixes layouts {layouts}; keep one, `{item.direction}`, "
                "unless the library has too few of it"
            )
    needed = math.ceil(len(item.ids) / 2)
    for name, evidence in item.contract.traits():
        if outside := sorted(set(evidence) - members):
            problems.append(f"{name}: evidence {outside} is not in the set")
        shown = len(set(evidence) & members)
        if shown < needed:
            problems.append(
                f"{name}: shown by {shown} of {len(item.ids)} posters; a shared trait "
                f"needs {needed}. Drop it or name the posters that show it."
            )
    for name, choice, vocabulary in (
        ("chrome", item.contract.chrome, CHROME),
        ("titlebar", item.contract.titlebar, TITLEBAR_LOOKS),
        ("density", item.contract.density, DENSITIES),
    ):
        if choice.value not in vocabulary:
            problems.append(
                f"{name} '{choice.value}' is not one of: {', '.join(vocabulary)}"
            )
    return problems


def _style_jpeg(path: Path) -> bytes:
    from figo.utils.images import jpeg, scale_png

    return jpeg(scale_png(path.read_bytes(), max_side=STYLE_SIDE))


def prune_style(pack: PosterPack) -> None:
    """After delivery, keep only the chosen template's direction.

    Every other direction was a look the template step could have offered;
    once the poster has passed, no later step can use them, so their pictures
    and records go. Without a chosen direction nothing is removed.
    """
    direction = (pack.meta.get("template") or {}).get("direction")
    records = load_style(pack)
    if not direction or not records:
        return
    kept = [record for record in records if record["direction"] == direction]
    if len(kept) == len(records):
        return
    for record in records:
        if record["direction"] != direction:
            shutil.rmtree(pack.style_dir / record["direction"], ignore_errors=True)
    write_json_atomic(pack.style_path, kept)


def keep(pack: PosterPack, library: PosterLibrary, sets: list[Induction]) -> None:
    """Copy each direction's set and look into the pack, replacing an earlier
    choice; the user's reference picks are dropped with it."""
    folder = pack.style_dir
    shutil.rmtree(folder, ignore_errors=True)
    records = []
    for item in sorted(sets, key=lambda s: s.direction):
        members = [library.get(poster_id) for poster_id in item.ids]
        folder.mkdir(parents=True, exist_ok=True)
        direction_dir = folder / item.direction
        direction_dir.mkdir(parents=True, exist_ok=True)
        names = []
        for number, poster in enumerate(members, 1):
            name = f"{number}.jpg"
            (direction_dir / name).write_bytes(
                _style_jpeg(library.image_path(poster.id))
            )
            names.append(f"{item.direction}/{name}")
        records.append(
            {
                "direction": item.direction,
                "orientation": members[0].orientation,
                "ids": item.ids,
                "papers": [poster.paper for poster in members],
                "images": names,
                "contract": item.contract.model_dump(),
            }
        )
    write_json_atomic(pack.style_path, records)
