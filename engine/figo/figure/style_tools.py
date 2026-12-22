"""The style toolkit: the environment of the style session.

The session runs after the spec is frozen and before the image models draw.
For each layout direction the agent picks a set of library figures of one
structure and writes the style they share (:class:`ExemplarTools`);
the candidates of that direction then carry it. The agent reads the pack but
writes nothing itself: ``induce_style`` copies the sets into ``exemplars/``.
The verdict passes once every direction has its set, so the session cannot end
without one (``Toolkit.stop_decision``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from figo.figure.exemplars import Induction, keep, styles_missing
from figo.figure.pack import Pack
from figo.figure.prompts import phase_skills
from figo.figure.style import look_violations
from figo.figure.web_tools import WebTools
from figo.library.search import search, search_pool
from figo.library.sheet import contact_sheet
from figo.library.store import Exemplar, Library
from figo.library.taxonomy import Structure, Topic
from figo.skills import SkillTools
from figo.tools.base import ToolResult, iter_tools, tool, tool_error
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict
from figo.utils.images import scale_png

#: Longest side of an exemplar shown to the agent: its palette and drawing
#: stay readable, and the image stays within what a model takes in one block.
VIEW_SIDE = 1600


def _set_problems(item: Induction, allowed: Mapping[str, Exemplar]) -> list[str]:
    """Why a set is refused: unknown or repeated figures, mixed structures, a
    trait fewer than half of it show, or a trait asking for a look the figure
    excludes."""
    if unknown := [i for i in item.ids if i not in allowed]:
        return [f"not in the library: {unknown}"]
    if len(set(item.ids)) < len(item.ids):
        return ["a figure appears twice in the set"]
    problems = []
    structures = sorted({allowed[i].structure for i in item.ids})
    if len(structures) > 1:
        problems.append(f"the set mixes structures {structures}; keep one")
    members = set(item.ids)
    # A trait is shared when at least half the set shows it: 3 of 6, 2 of 4.
    needed = math.ceil(len(item.ids) / 2)
    contract = item.contract
    traits = [(f"palette {s.hex}", s.evidence) for s in contract.palette] + [
        (f"{name} {t.what[:40]!r}", t.evidence)
        for name, group in (
            ("richness", contract.richness),
            ("finish", contract.finish),
            ("lines_and_text", contract.lines_and_text),
        )
        for t in group
    ]
    for name, evidence in traits:
        if outside := sorted(set(evidence) - members):
            problems.append(f"{name}: evidence {outside} is not in the set")
        shown = len(set(evidence) & members)
        if shown < needed:
            problems.append(
                f"{name}: shown by {shown} of {len(item.ids)} figures; a shared trait "
                f"needs {needed}. Drop it or name the figures that show it."
            )
    # The image model is told the figure is white, flat, and straight-arrowed;
    # a contract asking otherwise would contradict it in the same request.
    texts = [(f"palette {s.hex}", s.role) for s in contract.palette] + [
        (f"{name} {t.what[:40]!r}", t.what)
        for name, group in (
            ("richness", contract.richness),
            ("finish", contract.finish),
            ("lines_and_text", contract.lines_and_text),
        )
        for t in group
    ]
    for name, text in texts:
        if found := look_violations(text):
            problems.append(
                f"{name}: asks for {', '.join(found)}, which the figure excludes "
                "(flat fills, square corners, straight or right-angle arrows). "
                "Rewrite it without that look, or drop it."
            )
    return problems


class ExemplarTools:
    """The style session's tools: ``find_exemplars``, ``view_exemplar``,
    ``compare_exemplars``, and ``induce_style``."""

    def __init__(
        self,
        pack: Pack,
        library: Library,
        *,
        own_paper: str,
        directions: int,
    ) -> None:
        self._pack = pack
        self._library = library
        #: The paper being drawn: its own figure must never come back.
        self._own = own_paper
        self._directions = directions

    @tool(readonly=True)
    def find_exemplars(
        self, query: str, topic: Topic | None = None, structure: Structure | None = None
    ) -> ToolResult:
        """Search the library of other papers' method figures; returns a numbered contact sheet and the list. Search once per layout direction, with its layout as the structure.

        Args:
            query: What the figure shows (the method, its parts, its data), and the look you want.
            topic: The topic to prefer.
            structure: The layout of the direction you search for.
        """
        found = search(
            self._library,
            query,
            topic=topic,
            structure=structure,
            exclude_papers=[self._own],
        )
        listed: list[dict[str, Any]] = [
            {
                "number": number,
                "id": e.id,
                "caption": e.caption[:200],
                "structure": e.structure,
            }
            for number, e in enumerate(found, 1)
        ]
        images = [contact_sheet(self._library, found)] if found else []
        return ToolResult(data={"exemplars": listed}, images=images)

    @tool(readonly=True)
    def view_exemplar(self, id: str) -> ToolResult:
        """Open one exemplar at full size, to read its structure and look before keeping it.

        Args:
            id: An exemplar id from find_exemplars.
        """
        exemplar = self._allowed().get(id)
        if exemplar is None:
            return tool_error("unknown_exemplar", f"not in the library: {id}")
        image = scale_png(self._library.image_path(id).read_bytes(), max_side=VIEW_SIDE)
        return ToolResult(
            data={
                "id": id,
                "structure": exemplar.structure,
                "caption": exemplar.caption,
                "analysis": exemplar.analysis,
            },
            images=[image],
        )

    @tool(readonly=True)
    def compare_exemplars(self, ids: list[str]) -> ToolResult:
        """Show several exemplars side by side with their analyses, to see what they share.

        Args:
            ids: Exemplar ids from find_exemplars.
        """
        allowed = self._allowed()
        if unknown := [i for i in ids if i not in allowed]:
            return tool_error("unknown_exemplar", f"not in the library: {unknown}")
        chosen = [allowed[i] for i in ids]
        return ToolResult(
            data={
                "exemplars": [
                    {
                        "number": number,
                        "id": e.id,
                        "structure": e.structure,
                        "analysis": e.analysis,
                    }
                    for number, e in enumerate(chosen, 1)
                ]
            },
            images=[contact_sheet(self._library, chosen, columns=3)] if chosen else [],
        )

    @tool
    def induce_style(self, sets: list[Induction]) -> ToolResult:
        """Keep each direction's set of exemplars and the style they share. Every trait names the figures that show it; one fewer than half the set shows is refused. Calling again replaces the whole choice. Each set holds `direction`, `ids`, `contract` (palette, richness, finish, lines_and_text). The user picks the reference picture afterwards.

        Args:
            sets: One per direction.
        """
        if problem := self._direction_problem([s.direction for s in sets]):
            return tool_error("no_such_direction", problem)
        allowed = self._allowed()
        problems = []
        for item in sets:
            problems += [
                f"direction {item.direction}: {p}" for p in _set_problems(item, allowed)
            ]
        if problems:
            return tool_error("not_shared", "\n".join(problems))
        keep(self._pack, self._library, sets)
        return ToolResult(data={"kept": {s.direction: s.ids for s in sets}})

    def problems(self) -> list[str]:
        """What keeps the style session from finishing: a direction without its set."""
        missing = styles_missing(self._pack, self._directions)
        return (
            [
                f"direction(s) {', '.join(map(str, missing))} have no style: keep a set "
                "for each with induce_style"
            ]
            if missing
            else []
        )

    def _direction_problem(self, directions: list[int]) -> str | None:
        if len(set(directions)) < len(directions):
            return "one per direction"
        if beyond := [d for d in directions if d > self._directions]:
            return f"directions run from 1 to {self._directions}, not {beyond}"
        return None

    def _allowed(self) -> dict[str, Exemplar]:
        """What this session may open and keep: the same pool the search draws from."""
        return {e.id: e for e in search_pool(self._library, exclude_papers=[self._own])}


class StyleTools(Toolkit):
    """Tools and judgement for choosing each direction's set and its style."""

    def __init__(
        self,
        *,
        pack: Pack,
        library: Library,
        own_paper: str,
        directions: int,
        trace_path: Path | None = None,
        events: Callable[[str, Any], None] | None = None,
    ) -> None:
        # Read only: the agent's one output is induce_style's copy.
        access = FileAccess(base_dir=pack.root, read_roots=(pack.root,), write_roots=())
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.pack = pack
        self.style = ExemplarTools(
            pack, library, own_paper=own_paper, directions=directions
        )
        self.add_tools(iter_tools(SkillTools(phase_skills("style"))))
        self.add_tools(iter_tools(WebTools(pack)))
        self.add_tools(iter_tools(self.style))

    def verdict(self) -> Verdict:
        """Passes once every direction has its set."""
        findings = [
            {"check": "style", "severity": "error", "message": problem}
            for problem in self.style.problems()
        ]
        return Verdict(
            passed=not findings,
            counts={"error": len(findings), "warning": 0, "info": 0},
            findings=findings,
        )
