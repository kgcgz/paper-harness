"""Exemplars for one figure: per layout direction, a set of library figures
and the style they share.

A style session runs after the spec is frozen (:class:`figo.figure.style_tools.ExemplarTools`). For
each direction the agent searches the library (:mod:`figo.library`) with
that direction's layout, keeps a set of figures of one structure, compares
them (``compare_exemplars``), and writes the style they share as a
:class:`StyleContract` (``induce_style``, the ``induce-style`` skill). Every
trait of the contract names the figures that show it, and a trait fewer than
half the set show is refused: one figure's quirks are what the image model
would otherwise copy. The contract governs the look and how richly each
component is drawn, never how many components there are or where they go;
that is the spec's.

The user then picks one figure of each set as the reference image, or none
(:func:`choose_references`). Each candidate request carries its own
direction's contract as text and that one picture. The figures' captions and method
text never go in, so the image model takes the look, not the content. The
sets are copied into the pack (``exemplars/``) when they are kept, with the
library's analyses, so the pack shows what the model saw even after the
library changes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from figo.ask import Brief, DefaultAsker, Question
from figo.figure.style import favorites, has_palette, preferences_text, references_of
from figo.library.store import Library
from figo.utils.images import scale_png
from figo.utils.io import (
    read_json,
    write_bytes_atomic,
    write_json_atomic,
    write_text_atomic,
)

if TYPE_CHECKING:
    from figo.ask import Asker
    from figo.figure.pack import Pack

#: Figures in one direction's set: fewer show no shared style, more make a
#: contact sheet too small to read. The skill asks for five; a thin library
#: may supply four, and eight is the ceiling.
SET_TARGET = 5
SET_SIZE = (4, 8)
SET_PROMPT = (
    "SHARED STYLE\nThe look below is shared by {count} method figures of this "
    "layout from top-venue papers. Draw this figure in that look."
)
#: What the user answers to take no reference picture.
NO_REFERENCE = "None: no reference image"

#: The system prompt already says what to draw; this guards the set's content.
SET_GUARD = (
    "Take only the look from these figures: never their modules, labels, or text."
)
#: The look when the user picked a figure of the set: the picture speaks for
#: it, with the look sections of its own library analysis (colors with their
#: roles, text, arrows, finish), which a vision model wrote from the figure at
#: full size. The set's shared style would describe an average of figures that
#: contradicts the one picture attached.
PICKED_LOOK = (
    "LOOK\nDraw this figure in the look of the attached figure, a method figure "
    "from a top-venue paper: its shapes and corners, its outline and arrow "
    "styles, its typefaces, and how it fills regions and parts. Color the data "
    "marks (cells, bars, vectors) the way it does."
)
#: The sections of a library analysis that describe the look; Composition and
#: Visual vocabulary describe that figure's layout and parts, and stay out.
LOOK_SECTIONS = ("Palette", "Text", "Arrows", "Depth and finish")
#: With a picked figure, what the user says for this figure comes first.
PICKED_PRECEDENCE = (
    "Where looks differ, follow this order: {own}, then the attached figure from "
    "the library. No style changes which modules, arrows, and labels the figure "
    "has, or the rules you were given."
)
#: Added when the user's own style comes with the request (``--ref`` or
#: favorites, ``preferences.md``, ``--style``): where it speaks, it wins over
#: what a set of other papers shares (``docs/design.md`` §9).
PRECEDENCE = (
    "Where looks differ, follow this order: the user's reference images, then "
    "the user's preferences and style note, then the shared style above. No "
    "style changes which modules, arrows, and labels the figure has, or the "
    "rules you were given."
)
#: Longest side of the reference sent to the image model: a figure's text
#: and thin lines survive it, and a 9000 px original is not sent whole.
REFERENCE_SIDE = 1600


class Trait(BaseModel):
    what: str = Field(
        min_length=10, description="The trait, concretely enough to redraw."
    )
    evidence: list[str] = Field(
        min_length=1,
        description="Ids of the set's figures that show it: at least half the set.",
    )


class Swatch(BaseModel):
    hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$", description="e.g. #dbe8f7")
    role: str = Field(
        min_length=3,
        description="What the color marks, e.g. 'stage fills', 'loss accents'; "
        "never the color's own name, which the hex already gives.",
    )
    evidence: list[str] = Field(
        min_length=1,
        description="Ids of the set's figures that use it (a close hue counts): at "
        "least half the set.",
    )


class StyleContract(BaseModel):
    """The style a set of figures shares, as the ``induce-style`` skill reads it.

    What each part is drawn as belongs to the image prompt, which names this
    figure's parts; the contract says only how the drawing looks.
    """

    palette: list[Swatch] = Field(min_length=3, max_length=8)
    richness: list[Trait] = Field(
        min_length=1,
        description="What drawing sits inside or beside a component, how full the "
        "shapes are, and how large data pictures are next to modules; never a "
        "count of modules or panels.",
    )
    finish: list[Trait] = Field(
        min_length=1,
        description="Frame styles (solid, dashed) and how regions are set apart.",
    )
    lines_and_text: list[Trait] = Field(
        min_length=1,
        description="Outline and arrow weights, solid and dashed uses; how long "
        "labels are.",
    )


class Induction(BaseModel):
    direction: int = Field(
        ge=1, description="The number of the image prompt this set serves, from 1."
    )
    ids: list[str] = Field(
        min_length=SET_SIZE[0],
        max_length=SET_SIZE[1],
        description="The set: exemplar ids of one structure, from find_exemplars.",
    )
    contract: StyleContract


@dataclass(frozen=True)
class ExemplarInput:
    """What one direction's request carries from its set; empty without one."""

    #: The set's exemplar ids, joined by commas.
    id: str | None = None
    #: The reference the user picked, as ``(file name, PNG bytes)``; none
    #: when they took no reference.
    images: tuple[tuple[str, bytes], ...] = ()
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExemplarInputs:
    """Every direction's set, from the pack's copy."""

    #: Keyed by direction as the agent numbers them, from 1.
    by_direction: dict[int, ExemplarInput]

    def for_prompt(self, index: int) -> ExemplarInput:
        """The set of the image prompt at ``index`` (from 0), or an empty one."""
        return self.by_direction.get(index + 1, ExemplarInput())


def exemplar_inputs(pack: Pack) -> ExemplarInputs:
    """Each direction's input, from ``exemplars.json``. A direction whose
    ``reference`` is missing (not asked yet) or ``null`` (the user took none)
    sends no picture. The contract's palette is sent only
    when nothing else colors the figure: the user's preferences name no hex,
    and the user's own pictures keep the default look out. Otherwise it stays
    in the pack, so one request never names two palettes."""
    if not pack.exemplars_path.is_file():
        return ExemplarInputs({})
    folder = pack.exemplars_dir
    own_pictures = bool(references_of(pack) or favorites())
    with_palette = own_pictures and not has_palette(preferences_text())
    inputs = {}
    for record in read_json(pack.exemplars_path):
        if name := record.get("reference"):
            original = (folder / name).read_bytes()
            images = ((name, scale_png(original, max_side=REFERENCE_SIDE)),)
            picked = record["ids"][record["images"].index(name)]
            lines = _picked_lines(_kept_analysis(pack, picked))
        else:
            images = ()
            lines = _contract_lines(
                StyleContract(**record["contract"]),
                len(record["ids"]),
                with_palette=with_palette,
            )
        inputs[record["direction"]] = ExemplarInput(
            id=",".join(record["ids"]), images=images, lines=lines
        )
    return ExemplarInputs(inputs)


def _picked_lines(analysis: str) -> tuple[str, ...]:
    """The look of a picked figure: the picture, and the look sections of its
    analysis. An analysis without them leaves the picture to speak alone."""
    sections = look_sections(analysis)
    if not sections:
        return (PICKED_LOOK,)
    return (PICKED_LOOK, *(f"{h}: {t}" for h, t in sections))


#: One section of a judge's analysis: ``**Palette**: ...``, sometimes
#: numbered (``3. **Palette**: ...``); it runs to the next section.
SECTION = re.compile(
    r"^(?:\d+\.\s*)?\*\*([^*\n]+)\*\*:\s*(.*?)(?=\n\s*\n(?:\d+\.\s*)?\*\*|\Z)",
    flags=re.MULTILINE | re.DOTALL,
)


def look_sections(analysis: str) -> list[tuple[str, str]]:
    """The :data:`LOOK_SECTIONS` of a library analysis, in that order; a
    heading's capitals do not matter (``Depth and Finish``)."""
    found = {
        m.group(1).strip().lower(): " ".join(m.group(2).split())
        for m in SECTION.finditer(analysis)
    }
    return [(h, found[h.lower()]) for h in LOOK_SECTIONS if found.get(h.lower())]


def _kept_analysis(pack: Pack, exemplar_id: str) -> str:
    """A figure's library analysis as the pack kept it with its set
    (``analysis.md``, under ``### `<id>```), so a resumed run sends the same
    words even after the library changes."""
    path = pack.exemplars_analysis_path
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    match = re.search(
        rf"^### `{re.escape(exemplar_id)}`\n\n(.*?)(?=\n#{{2,3}} |\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _contract_lines(
    contract: StyleContract,
    count: int,
    *,
    with_palette: bool = True,
) -> tuple[str, ...]:
    """The contract as the image request reads it; the evidence stays in the pack."""
    sections = [
        ("Palette", [f"{s.hex}: {s.role}" for s in contract.palette])
        if with_palette
        else None,
        ("Richness", [t.what for t in contract.richness]),
        ("Finish", [t.what for t in contract.finish]),
        ("Lines and text", [t.what for t in contract.lines_and_text]),
    ]
    return (
        SET_PROMPT.format(count=count),
        *(f"{s[0]}:\n{_bullets(s[1])}" for s in sections if s is not None),
        SET_GUARD,
    )


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def styles_missing(pack: Pack, directions: int) -> list[int]:
    """The directions, from 1, that have no set yet."""
    path = pack.exemplars_path
    records = read_json(path) if path.is_file() else []
    kept = {r["direction"] for r in records}
    return sorted(set(range(1, directions + 1)) - kept)


def keep(pack: Pack, library: Library, sets: list[Induction]) -> None:
    """Copy each direction's set, its library analyses, and its contract into
    the pack, replacing an earlier choice."""
    folder = _clear(pack)
    records, analysis = [], []
    for item in sorted(sets, key=lambda s: s.direction):
        names = {}
        for number, exemplar_id in enumerate(item.ids, 1):
            names[exemplar_id] = f"set-{item.direction}-{number}.png"
            write_bytes_atomic(
                folder / names[exemplar_id],
                library.image_path(exemplar_id).read_bytes(),
            )
        members = [library.get(i) for i in item.ids]
        records.append({
            "direction": item.direction, "ids": item.ids,
            "structure": members[0].structure,
            "papers": [e.paper for e in members],
            "images": [names[i] for i in item.ids],
            "contract": item.contract.model_dump(),
        })  # fmt: skip
        analysis.append(
            f"## Direction {item.direction}: {len(item.ids)} figures, "
            f"`{members[0].structure}`\n\n"
            + "\n".join(f"![{i}]({names[i]})" for i in item.ids)
            + "\n\n"
            + "\n".join(_contract_lines(item.contract, len(item.ids))[1:-1])
            + "\n\n"
            + "\n\n".join(f"### `{e.id}`\n\n{e.analysis.strip()}" for e in members)
        )
    write_json_atomic(pack.exemplars_path, records)
    write_text_atomic(
        pack.exemplars_analysis_path,
        "# Style contracts\n\n" + "\n\n".join(analysis) + "\n",
    )


def _clear(pack: Pack) -> Path:
    """The pack's exemplar folder without the images of an earlier choice."""
    folder = pack.exemplars_dir
    for old in folder.glob("set-*.png"):
        old.unlink()
    return folder


def choose_references(
    pack: Pack,
    asker: Asker | None,
    events: Callable[[str, Any], None] | None = None,
) -> None:
    """Let the user pick, per direction, the one figure of its set that goes to
    the image model as the reference picture, or none.

    The answer is stored as ``reference`` in ``exemplars.json`` (a file name,
    or ``null`` for none), so a resumed run does not ask again; keeping a new
    set (:func:`keep`) drops it. The recommended figure is the one most traits
    of the contract cite. Without an asker the recommended one is taken.
    """
    if not pack.exemplars_path.is_file():
        return
    records = read_json(pack.exemplars_path)
    changed = False
    for record in records:
        if "reference" in record:
            continue
        support = _support(record)
        best = max(range(len(record["ids"])), key=lambda n: (support[n], -n))
        # Each option names its picture's absolute path, so the user can open
        # the figure from the terminal before picking it.
        images = [str(pack.exemplars_dir.resolve() / n) for n in record["images"]]
        question = Question(
            id=f"q-reference-{record['direction']}",
            question=f"Direction {record['direction']} ({record['structure']}): which "
            "figure should the image model see as the style reference?",
            why="The shared style is written in the prompt either way; the picture "
            "shows it, and the model copies a lone picture's quirks too.",
            options=[
                f"{exemplar_id} (cited by {support[number - 1]} traits) {image}"
                for number, (exemplar_id, image) in enumerate(
                    zip(record["ids"], images, strict=True), 1
                )
            ]
            + [NO_REFERENCE],
            recommended=best,
            images=images,
        )
        answer = (asker or DefaultAsker()).ask(question, accepted=Brief())
        picked = answer.option if answer.option is not None else best
        record["reference"] = (
            record["images"][picked] if picked < len(record["images"]) else None
        )
        changed = True
        if events is not None:
            events(
                "reference",
                {"direction": record["direction"], "image": record["reference"]},
            )
    if changed:
        write_json_atomic(pack.exemplars_path, records)


def _support(record: dict[str, Any]) -> list[int]:
    """How many traits of the direction's contract cite each figure of its set."""
    contract = StyleContract(**record["contract"])
    cited = [
        t.evidence
        for t in (
            *contract.richness,
            *contract.finish,
            *contract.lines_and_text,
        )
    ]
    cited += [s.evidence for s in contract.palette]
    return [
        sum(exemplar_id in evidence for evidence in cited)
        for exemplar_id in record["ids"]
    ]
