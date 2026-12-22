"""The figure spec: what the figure shows, frozen before drawing starts.

The agent writes ``figure_spec.json`` after reading the inputs and submits it;
the harness validates it with :class:`FigureSpec`, records its hash, and makes
it read-only. The draw session must cover it, and the gate checks that it does
(``figo.vector.gate``):

* every component is a node whose SVG ``id`` is the component's ``id`` and
  whose label (``ph-label``, else its own text) is the component's label;
* every relation is an edge with ``ph-from`` and ``ph-to`` naming the
  relation's endpoints;
* every group exists with its title;
* the canvas has the spec's aspect ratio.

Labels may contain inline math in ``$...$`` delimiters (e.g. ``"Output $\\hat{y}$"``
or ``"$\\mathcal{L}_{total}$"``). Formulas are decided in the spec session and
frozen; the gate checks each is rendered; the draw agent cannot add formulas.

Keying components by SVG ID makes coverage exact: a component is either drawn
under its ID or missing, whatever its visible text says.

The spec holds the content only. The structure (which group holds which
component, which group zooms into a module) depends on the drawing, so the
frozen layout decides it once the blueprint is chosen
(:mod:`figo.vector.structure`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from figo.fonts.texrender import extract_formulas

#: Accepted aspect ratios (width / height): from 1:3 to 3:1.
MIN_ASPECT, MAX_ASPECT = 1 / 3, 3.0


class Strict(BaseModel):
    # Unknown keys are errors, so a misspelled field cannot vanish silently.
    model_config = ConfigDict(extra="forbid")


class Component(Strict):
    """One box of the figure: a module, an input, an output, or an operation."""

    id: str = Field(
        pattern=r"^node-[a-z0-9][a-z0-9-]*$",
        description="SVG id of the node, e.g. 'node-encoder'.",
    )
    label: str = Field(
        min_length=1, description="Canonical label; the node's ph-label."
    )
    kind: Literal["input", "output", "module", "operation", "data", "loss", "other"] = (
        "module"
    )
    ref: str = Field(
        min_length=1,
        description="Where it comes from: a section id, 'sketch', or the idea's words.",
    )
    note: str = Field(
        "", description="Visual hints: icon, shape, emphasis, math symbols."
    )


class Relation(Strict):
    """One arrow between two components or groups."""

    source: str = Field(description="Id of the component or group the arrow leaves.")
    target: str = Field(description="Id of the component or group the arrow enters.")
    label: str = ""
    kind: Literal["flow", "feedback", "optional"] = "flow"
    ref: str = Field(min_length=1)


class Group(Strict):
    """A named stage or module; the layout decides its frame and members."""

    id: str = Field(pattern=r"^group-[a-z0-9][a-z0-9-]*$")
    label: str = Field(min_length=1)
    ref: str = Field(min_length=1)


class FigureSpec(Strict):
    """Everything the figure must show, and the prompts its candidates are drawn from."""

    title: str = Field(min_length=1, description="What the figure shows, in one line.")
    reading_direction: Literal[
        "left-to-right", "top-to-bottom", "right-to-left", "bottom-to-top", "radial"
    ]
    aspect_ratio: float = Field(
        ge=MIN_ASPECT, le=MAX_ASPECT, description="Canvas width / height."
    )
    components: list[Component] = Field(min_length=1)
    relations: list[Relation] = Field(default_factory=list)
    groups: list[Group] = Field(default_factory=list)
    sketch: str = Field(
        "", description="Where the sketch came from, empty without one."
    )
    sketch_differences: list[str] = Field(
        default_factory=list,
        description="Where the sketch and the paper disagree; the figure follows the sketch.",
    )
    image_prompts: list[Annotated[str, Field(min_length=40)]] = Field(
        min_length=1,
        description="Prompts for the image model, one per layout direction; the "
        "candidates drawn from them are what the user picks the blueprint from.",
    )

    @model_validator(mode="after")
    def _references_resolve(self) -> FigureSpec:
        ids = [c.id for c in self.components] + [g.id for g in self.groups]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"ids must be unique: {duplicates}")
        known = set(ids)
        for relation in self.relations:
            for end in (relation.source, relation.target):
                if end not in known:
                    raise ValueError(
                        f"relation {relation.source} -> {relation.target}: {end!r} is not a spec id"
                    )
        return self

    def texts(self) -> list[str]:
        """Every text the spec names for the figure: its title, the component and
        group labels, and the relation labels that are set."""
        return [
            self.title,
            *(c.label for c in self.components),
            *(g.label for g in self.groups),
            *(r.label for r in self.relations if r.label),
        ]

    def canvas(self, width: int) -> tuple[int, int]:
        """Canvas size in SVG units for a given width, with the spec's aspect ratio."""
        return width, max(1, round(width / self.aspect_ratio))


def load_spec(path: Path) -> FigureSpec:
    """Read and validate a spec file.

    Raises:
        ValueError: With every problem listed, if the file is not a valid spec.
    """
    return load_model(path, FigureSpec)


def load_model[M: BaseModel](path: Path, model: type[M], *, missing: str = "") -> M:
    """Read a JSON file and validate it against ``model``.

    Raises:
        ValueError: If the file is missing (with ``missing`` as a hint), is not
            JSON, or does not validate; validation lists every problem.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"{path.name} does not exist{missing}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path.name} is not valid JSON: {exc}") from exc
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ValueError(describe_errors(exc)) from exc


def describe_errors(exc: ValidationError) -> str:
    """Validation errors as ``field.path: message`` lines the agent can act on."""
    lines = []
    for error in exc.errors(include_url=False):
        location = ".".join(str(part) for part in error["loc"]) or "spec"
        lines.append(f"{location}: {error['msg']}")
    return "\n".join(lines)


def spec_markdown(spec: FigureSpec) -> str:
    """The spec as Markdown tables, for prompts and the report."""
    lines = [
        f"**{spec.title}** — reading direction {spec.reading_direction}, "
        f"aspect ratio {spec.aspect_ratio:.2f}:1",
        "",
        "| Component | Label | Kind | From | Note |",
        "|---|---|---|---|---|",
    ]
    # The label is the exact text ph-label must carry, so the note
    # gets its own column instead of sharing the label's cell.
    lines.extend(
        f"| `{c.id}` | {table_cell(c.label)} | {c.kind} | "
        f"{table_cell(c.ref)} | {table_cell(c.note)} |"
        for c in spec.components
    )
    if spec.relations:
        lines += ["", "| Relation | Label | Kind | From |", "|---|---|---|---|"]
        for r in spec.relations:
            lines.append(
                f"| `{r.source}` → `{r.target}` | {table_cell(r.label)} | {r.kind} | {table_cell(r.ref)} |"
            )
    if spec.groups:
        lines += ["", "| Group | Label | From |", "|---|---|---|"]
        for g in spec.groups:
            lines.append(f"| `{g.id}` | {table_cell(g.label)} | {table_cell(g.ref)} |")
    return "\n".join(lines)


def table_cell(text: str) -> str:
    """Keep a value inside one Markdown table cell."""
    return re.sub(r"\s+", " ", text).replace("|", "\\|")


def extract_spec_formulas(spec: FigureSpec) -> dict[str, list[str]]:
    """Extract all ``$...$`` formulas from component and relation labels.

    Returns:
        A dict keyed by component/relation ID, with LaTeX source (without delimiters).
    """
    labels = {c.id: c.label for c in spec.components} | {
        f"{r.source}->{r.target}": r.label for r in spec.relations if r.label
    }
    found = {owner: extract_formulas(label) for owner, label in labels.items()}
    return {owner: formulas for owner, formulas in found.items() if formulas}
