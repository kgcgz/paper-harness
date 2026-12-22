"""The brief session's tools: settle the poster with the user, then write its spec.

The agent reads the paper and its figures, asks the user what only they know
(``ask_user``, ``confirm_brief``: :mod:`figo.tools.brief_tools`), writes
``poster_spec.json`` and ``header.json``, and submits them. ``submit_spec``
checks them against the paper and the pack, then freezes both: their hash
goes into ``pack.json`` and the files become read-only to the agent. The
session's verdict passes once they are frozen.

What ``submit_spec`` holds the spec to:

- its sections are exactly the cards of a layout of its orientation;
- every section makes at least one claim, and every claim number is printed
  in the paper's text (:func:`figo.poster.spec.unsupported_numbers`);
- every figure named exists in ``figures/``, is placed once, and is not also
  the Method band's figure;
- with an asker, the canvas question (``q-canvas``) was answered, and so was
  the Method figure question (``q-method-figure``) when the project has a figo
  method figure to offer; the user may end the questions before either.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from figo.ask import Asker, load_questions
from figo.poster import SKILLS, templates
from figo.poster.pack import PosterPack
from figo.poster.spec import (
    SECTIONS,
    PosterSpec,
    load_header,
    load_spec,
    unsupported_numbers,
)
from figo.skills import SkillTools, phase_skills
from figo.sources.paper import Paper, PaperTools
from figo.tools.base import ToolResult, iter_tools, tool, tool_error
from figo.tools.brief_tools import BriefTools
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict

PHASE = "poster-brief"
#: Questions the harness requires by id (see the module docstring).
CANVAS_QUESTION = "q-canvas"
METHOD_QUESTION = "q-method-figure"


def skills() -> list[Any]:
    return phase_skills(SKILLS, PHASE)


class BriefToolkit(Toolkit):
    def __init__(
        self,
        pack: PosterPack,
        paper: Paper,
        *,
        asker: Asker | None = None,
        trace_path: Path | None = None,
        events: Callable[[str, Any], None] | None = None,
    ) -> None:
        access = FileAccess(
            base_dir=pack.root,
            # extracted/ may link into a paper project; reads follow it there.
            read_roots=(pack.root, pack.extracted_dir.resolve()),
            write_roots=(pack.root,),
            protected=pack.brief_protected,
        )
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.pack = pack
        self.briefing = (
            BriefTools(pack, asker, subject="poster") if asker is not None else None
        )
        self.add_tools(iter_tools(PaperTools(paper)))
        self.add_tool(SkillTools(skills()).read_skill)
        self.add_tool(self.submit_spec)
        if self.briefing is not None:
            self.add_tools(iter_tools(self.briefing))

    # Stateful: freezing changes what the agent may write.
    @tool
    def submit_spec(self) -> ToolResult:
        """Validate poster_spec.json and header.json and freeze both. Fix every reported problem and submit again; once accepted, both are read-only."""
        if self.pack.spec_frozen:
            return tool_error("spec_frozen", "The spec is already frozen. Call finish.")
        try:
            spec = load_spec(self.pack.spec_path)
            header = load_header(self.pack.header_path)
        except (ValueError, KeyError) as exc:
            return tool_error("invalid_spec", f"{type(exc).__name__}: {exc}")
        problems = self._section_problems(spec)
        paper = (self.pack.extracted_dir / "paper.md").read_text(encoding="utf-8")
        problems += unsupported_numbers(spec, paper)
        placed = [name for section in spec.sections for name in section.figures]
        for name in sorted({*placed, header.method_figure, *header.logos}):
            if not (self.pack.figures / name).is_file():
                problems.append(f"figures/{name} does not exist")
        problems += [f"{name} is placed in more than one section"
                     for name in sorted({n for n in placed if placed.count(n) > 1})]  # fmt: skip
        if header.method_figure in placed:
            problems.append(
                f"{header.method_figure} is the Method band's figure; do not also "
                "place it in a section"
            )
        problems += self._question_problems()
        if self.briefing is not None:
            problems += self.briefing.problems()
        if problems:
            return tool_error("invalid_spec", "\n".join(problems))
        digest = self.pack.freeze_spec(by="agent")
        return ToolResult(data={"frozen": True, "sha256": digest,
                                "sections": [s.id for s in spec.sections]})  # fmt: skip

    def _section_problems(self, spec: PosterSpec) -> list[str]:
        if spec.orientation is None:
            return ["orientation: set 'portrait' or 'landscape', as the user chose"]
        ids = {section.id for section in spec.sections}
        problems = [f"section '{s}' is not a card; cards: {', '.join(SECTIONS)}"
                    for s in sorted(ids - set(SECTIONS))]  # fmt: skip
        fits = [
            name for name, orientation in templates.LAYOUTS.items()
            if orientation == spec.orientation and set(templates.cards(name)) == ids
        ]  # fmt: skip
        if not fits:
            options = {
                name: templates.cards(name) for name, orientation in templates.LAYOUTS.items()
                if orientation == spec.orientation
            }  # fmt: skip
            problems.append(
                f"no {spec.orientation} layout has exactly these sections; write the "
                "cards of one of: "
                + "; ".join(
                    f"{name}: {', '.join(cards)}" for name, cards in options.items()
                )
            )
        problems += [f"section '{s.id}' makes no claim; give it at least one"
                     for s in spec.sections if not s.claims]  # fmt: skip
        return problems

    def _question_problems(self) -> list[str]:
        """The canvas, and the Method figure when there is a figo one to offer,
        are the user's to choose (design §18.3 step 2)."""
        if self.briefing is None:
            return []
        brief = self.briefing.brief
        if brief.finished_by == "user":
            return []
        required = [CANVAS_QUESTION]
        if any(self.pack.figures.glob("figo-*.png")):
            required.append(METHOD_QUESTION)
        try:
            asked = {q.id for q in load_questions(self.pack.questions_path).questions}
        except ValueError:
            asked = set()
        return [
            f"Ask '{qid}' (write it in notes/questions.json, then ask_user) before "
            "submitting: it is the user's choice."
            for qid in required
            if qid not in asked or brief.answered(qid) is None
        ]

    def verdict(self) -> Verdict:
        """Passes once the spec and header are frozen."""
        findings = []
        if not self.pack.spec_frozen:
            findings.append({
                "check": "spec", "severity": "error",
                "message": "Write poster_spec.json and header.json and call "
                           "submit_spec until it is accepted.",
            })  # fmt: skip
        return Verdict(
            passed=not findings,
            counts={"error": len(findings), "warning": 0, "info": 0},
            findings=findings,
        )
