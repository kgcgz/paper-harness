"""The plan of one edit: what the user wants, as the agent understood it.

``rounds/N/plan.json`` holds it. The harness writes ``request``, the user's
words; the agent fills the rest in its plan session
(:mod:`figo.edit.revise.session`); the image is drawn from it once the user
confirmed it (:mod:`figo.edit.revise.pipeline`). :func:`plan_problems` lists what keeps
a plan from being drawn.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from figo.canvas.geometry import BBox
from figo.ocr import TextBox, words


class Change(BaseModel):
    """One region of the image and what changes in it."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^c[0-9]+$", description="c1, c2, ... in order.")
    target: str = Field(
        min_length=1,
        description="The element, in English, named as the figure names it.",
    )
    region: list[float] = Field(
        min_length=4,
        max_length=4,
        description="[x, y, w, h] in image pixels: the element whole, nothing beside it.",
    )
    edit: str = Field(
        min_length=1,
        description="What changes, in concrete English for the image model: "
        "colors as hex, sizes against the element, positions, the style of what is added.",
    )
    new_text: list[str] = Field(
        default_factory=list, description="Text the edit writes, exactly."
    )
    keep: list[str] = Field(
        default_factory=list,
        description="Text in the region that must stay exactly as it is.",
    )

    @property
    def box(self) -> BBox:
        return BBox.from_list(self.region)


class Plan(BaseModel):
    """``plan.json``: the user's request, the agent's restatement, and the changes."""

    model_config = ConfigDict(extra="forbid")

    request: str = Field(description="The user's words; written by the harness.")
    summary: str = Field(
        default="",
        description="What will change, in English, with every "
        "detail you settled that the user did not say.",
    )
    style: str = Field(
        default="",
        description="The figure's look in English, for the image model: shapes, "
        "fills, outlines, line weights, fonts, icon style.",
    )
    changes: list[Change] = Field(default_factory=list)

    @property
    def regions(self) -> list[BBox]:
        return [c.box for c in self.changes]

    @property
    def labels(self) -> list[str]:
        return [c.id for c in self.changes]


def load_plan(path: Path) -> Plan:
    """Read and validate ``plan.json``.

    Raises:
        ValueError: If the file is missing or does not match :class:`Plan`.
    """
    try:
        return Plan.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"no plan at {path}") from exc
    except ValidationError as exc:
        raise ValueError(
            "\n".join(
                f"- {'.'.join(map(str, e['loc'])) or 'plan'}: {e['msg']}"
                for e in exc.errors(include_url=False, include_context=False)
            )
        ) from exc


#: Characters of scripts other than Latin that mark text as not English:
#: CJK, kana, hangul, and the full-width forms (。，：).
FOREIGN = re.compile(r"[　-ヿ㐀-鿿가-힯＀-￯]")


def not_english(fields: dict[str, str]) -> list[str]:
    """Problems for the fields written in another language than English."""
    return [
        f"{name}: write it in English (it holds {found.group()!r})"
        for name, text in fields.items()
        if (found := FOREIGN.search(text))
    ]


def plan_problems(
    plan: Plan, request: str, size: tuple[int, int], lines: Sequence[TextBox]
) -> list[str]:
    """What keeps ``plan`` from being drawn, each naming the change and the amount."""
    problems = []
    if plan.request != request:
        problems.append("request: keep the user's words as the harness wrote them")
    if not plan.summary.strip():
        problems.append("summary: restate the edit for the user")
    problems += not_english({"summary": plan.summary, "style": plan.style})
    for change in plan.changes:
        problems += not_english(
            {f"{change.id}.target": change.target, f"{change.id}.edit": change.edit}
        )
    if not plan.changes:
        problems.append("changes: list at least one change")
    if plan.labels != [f"c{n}" for n in range(1, len(plan.changes) + 1)]:
        problems.append(f"changes: number them c1, c2, ... in order, not {plan.labels}")
    seen = {w for line in lines for w in words(line.text)}
    for change in plan.changes:
        problems += _change_problems(change, size, seen)
    return problems


def _change_problems(
    change: Change, size: tuple[int, int], seen: set[str]
) -> list[str]:
    """What is wrong with one change's region and kept text."""
    box, (width, height) = change.box, size
    if box.w < 1 or box.h < 1:
        return [f"{change.id}: the region {change.region} has no area"]
    over = {
        "left": -box.x,
        "top": -box.y,
        "right": box.x2 - width,
        "bottom": box.y2 - height,
    }
    problems = [
        f"{change.id}: the region reaches {amount:.0f} px past the "
        f"image's {side} edge ({width} x {height})"
        for side, amount in over.items()
        if amount > 0.5
    ]
    # A kept text must be in the figure; the text check holds the edit to it.
    problems += [
        f"{change.id}: keep names {text!r}, which the figure's text does not show"
        for text in change.keep
        if not set(words(text)) <= seen
    ]
    return problems
