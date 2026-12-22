"""The frozen poster spec (design §18.3, §18.5).

``poster_spec.json`` is written once, confirmed by the user, and never changed
in the fill loop. Per section (a card of the template, by the same id) it
holds the claims to make, the figures to show, and a capacity contract::

    {"sections": [
      {"id": "problem",
       "claims": [{"id": "train-memory", "text": "...", "numbers": ["O(L×T)"]}],
       "figures": ["fig2.png"],
       "words": [60, 140],
       "bullets_max": 4}
    ]}

A card shows a claim by marking the element that makes it with
``data-spec-id="<claim id>"``; every number the claim lists must appear in that
element's text, verbatim. Words count the card's visible text, captions
included. The geometry checks (fill, clipping) say whether a card fits; these
say whether it says what was agreed, no less and not padded past its range.

The brief session writes the spec without word ranges: they depend on the
card's area, so the harness adds them once the user picks a template
(:func:`figo.poster.templates.capacity`). The same session writes
``header.json`` (:class:`Header`), what the titlebar and the Method band show.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from pydantic import BaseModel, ConfigDict, Field

from figo.poster.templates import ORIENTATIONS

if TYPE_CHECKING:
    from figo.library.posters import Orientation

#: The cards every layout offers, by id, and what each one says. A layout may
#: lack one (the landscape 3col has no Ablation card); the template step offers
#: only layouts that have a card for every section the spec fills.
SECTIONS = {
    "problem": "the gap or difficulty the paper addresses",
    "motivation": "why the paper's idea should close it",
    "method": "how the method works; beside the Method band's figure",
    "key-result": "the main evidence, usually with a results figure",
    "ablation-study": "what each part contributes, or another comparison the paper makes",
    "headline-numbers": "two to four numbers a reader remembers",
    "takeaway": "one closing statement",
}


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    numbers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Section:
    id: str
    claims: tuple[Claim, ...]
    figures: tuple[str, ...]
    #: Set by the harness from the chosen template's card; ``None`` before.
    words: tuple[int, int] | None = None
    bullets_max: int | None = None


@dataclass(frozen=True)
class PosterSpec:
    sections: tuple[Section, ...]
    orientation: Orientation | None = None

    def section(self, card: str) -> Section | None:
        return next((s for s in self.sections if s.id == card), None)


def load_spec(path: Path) -> PosterSpec:
    """Read and validate ``poster_spec.json``.

    Raises:
        ValueError: If a field is missing or malformed, or an id repeats.
    """
    raw = json.loads(path.read_text(encoding="utf-8"))
    sections = []
    seen: set[str] = set()
    for item in raw.get("sections", []):
        claims = tuple(
            Claim(c["id"], c["text"], tuple(c.get("numbers", ())))
            for c in item.get("claims", [])
        )
        for key in [item["id"], *(c.id for c in claims)]:
            if key in seen:
                raise ValueError(f"id '{key}' appears twice in the poster spec")
            seen.add(key)
        words = item.get("words")
        if words is not None:
            low, high = words
            if not 0 <= low <= high:
                raise ValueError(f"section '{item['id']}': words must be [low, high]")
            words = (int(low), int(high))
        sections.append(
            Section(
                id=item["id"],
                claims=claims,
                figures=tuple(item.get("figures", ())),
                words=words,
                bullets_max=item.get("bullets_max"),
            )
        )
    if not sections:
        raise ValueError("the poster spec has no sections")
    orientation = raw.get("orientation")
    if orientation is not None and orientation not in ORIENTATIONS:
        raise ValueError(f"orientation must be one of {', '.join(ORIENTATIONS)}")
    return PosterSpec(tuple(sections), cast("Orientation | None", orientation))


class Header(BaseModel):
    """``header.json``: what the titlebar and the Method band show.

    Links become QR tiles; a logo is a file in ``figures/``; the method figure
    is the file in ``figures/`` the user chose for the Method band.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, description="The paper's title, as printed.")
    authors: str = Field(
        min_length=1,
        description="Author names, comma-separated; <sup>1</sup> marks may link them "
        "to affiliations.",
    )
    affiliations: str = Field("", description="Affiliations, with their <sup> marks.")
    contact: str = Field("", description="A contact e-mail, if the paper gives one.")
    venue: str = Field("", description="The venue's short name, e.g. 'NeurIPS'.")
    year: str = Field("", description="The venue's year, e.g. '2022'.")
    venue_link: str = Field("", description="The venue's or paper's page.")
    paper_url: str = Field("", description="The paper's link: its QR tile.")
    code_url: str = Field("", description="The code's link: its QR tile.")
    project_url: str = Field("", description="A project page, if there is one.")
    logos: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Institution logos, as file names in figures/.",
    )
    method_figure: str = Field(
        min_length=1, description="The Method band's figure: a file name in figures/."
    )
    method_caption: str = Field(min_length=1, description="Its caption.")


def load_header(path: Path) -> Header:
    """Raises:
    ValueError: If ``header.json`` is missing or malformed."""
    if not path.is_file():
        raise ValueError(f"no {path.name}; write it first")
    return Header.model_validate_json(path.read_text(encoding="utf-8"))


_TAG = re.compile(r"<[^>]+>")


def placeholders(header: Header, qr: dict[str, str]) -> dict[str, str]:
    """The template's ``{{NAME}}`` values from the header.

    Args:
        qr: The QR tiles already written, ``figures/qr-<name>.png``, by link
            field (``paper_url``, ``code_url``).
    """
    logos = [f"figures/{name}" for name in header.logos]
    values = {
        "TITLE": header.title,
        "AUTHORS": header.authors,
        "AUTHORS_PLAIN": _TAG.sub("", header.authors),
        "AUTHOR_LEGEND": header.affiliations,
        "CONTACT": header.contact,
        "VENUE_NAME": header.venue,
        "VENUE_YEAR": header.year,
        "VENUE_TAG": "",
        "VENUE_LINK": header.venue_link or header.paper_url,
        "VENUE_LOGO": "",
        "URL_PAPER": _display(header.paper_url),
        "URL_PROJECT": _display(header.project_url),
        "QR_PAPER": qr.get("paper_url", ""),
        "QR_CODE": qr.get("code_url", ""),
        # The titlebars with header QR slots; the landscape scan block holds them.
        "HDR_QR_PAPER": "",
        "HDR_QR_CODE": "",
        "METHOD_FIGURE": f"figures/{header.method_figure}",
        "METHOD_CAPTION": header.method_caption,
    }
    for index in range(6):
        values[f"LOGO_{index + 1}"] = logos[index] if index < len(logos) else ""
    return values


def _display(url: str) -> str:
    """A link as printed: no scheme, no trailing slash."""
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


def unsupported_numbers(spec: PosterSpec, paper_text: str) -> list[str]:
    """Claim numbers the paper's text does not contain, as findings.

    Markdown emphasis and spacing are ignored on both sides: a table cell
    ``3_._00`` reads as ``3.00``.
    """
    plain = _plain(paper_text)
    return [
        f"section '{section.id}', claim '{claim.id}': the paper's text has no "
        f"'{number}'; quote numbers exactly as paper.md prints them"
        for section in spec.sections
        for claim in section.claims
        for number in claim.numbers
        if _plain(number) not in plain
    ]


def _plain(text: str) -> str:
    return re.sub(r"[\s*_`]+", "", text)
