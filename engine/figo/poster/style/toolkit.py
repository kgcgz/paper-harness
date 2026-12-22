"""The poster style session's tools: find posters, look at them, induce the look.

The session searches the poster library per library layout (a "direction"),
keeps 2 to 8 posters of one layout, and writes the look they share with
``induce_style``, which copies the set into the pack's ``style/``. It writes
nothing else: the files are read-only to the agent, and the template step
reads the style. The verdict passes only when every direction the library
offers for the poster's orientation has its set.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from figo.library.posters import Orientation, Poster, PosterLibrary, search, sheet
from figo.library.search import normal_title
from figo.poster import SKILLS
from figo.poster.pack import PosterPack
from figo.poster.style import contract
from figo.poster.style.contract import Induction
from figo.skills import SkillTools, phase_skills
from figo.tools.base import ToolResult, iter_tools, tool, tool_error
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict
from figo.utils.images import scale_png

PHASE = "poster-style"
#: Longest side of a poster shown to the agent: its layout and text stay readable.
VIEW_SIDE = 1600


def skills() -> list[Any]:
    return phase_skills(SKILLS, PHASE)


class StyleTools(Toolkit):
    """The library searches, views, and the look's induction."""

    def __init__(
        self,
        pack: PosterPack,
        library: PosterLibrary,
        *,
        own_paper: str,
        orientation: Orientation,
        trace_path: Path | None = None,
        events: Callable[[str, Any], None] | None = None,
    ) -> None:
        # Read only: the agent's one output is induce_style's copy.
        access = FileAccess(base_dir=pack.root, read_roots=(pack.root,), write_roots=())
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.pack = pack
        self.library = library
        self.orientation: Orientation = orientation
        self._own = own_paper
        #: The directions this orientation's library offers (>= 2 posters each).
        self.offered = contract.directions(library, orientation)
        self._counts = {
            layout: sum(1 for p in self._pool() if p.layout == layout)
            for layout in contract.DIRECTIONS[orientation]
        }
        self.add_tools(iter_tools(SkillTools(skills())))
        self.add_tool(self.find_posters)
        self.add_tool(self.view_poster)
        self.add_tool(self.compare_posters)
        self.add_tool(self.induce_style)

    def _pool(self) -> list[Poster]:
        """What this session may use: kept, labeled, this orientation, not the
        paper's own poster."""
        own = normal_title(self._own)
        return [
            poster
            for poster in self.library.usable()
            if poster.layout
            and poster.orientation == self.orientation
            and normal_title(poster.paper) != own
        ]

    def _allowed(self) -> dict[str, Poster]:
        return {poster.id: poster for poster in self._pool()}

    @tool(readonly=True)
    def find_posters(
        self, query: str, layout: str | None = None, topic: str | None = None
    ) -> ToolResult:
        """Search the poster library of real conference posters; returns a numbered contact sheet and the list. Search once per direction, with that layout.

        Args:
            query: What the poster is about (the paper's title and its claims), and the look wanted.
            layout: The direction's library layout; leave empty to search all layouts.
            topic: One topic id to prefer.
        """
        if layout is not None and layout not in self.offered:
            return tool_error(
                "no_such_direction",
                f"not a direction this poster has: {layout}; directions: "
                + (", ".join(self.offered) or "none"),
            )
        found = search(
            self.library,
            query,
            orientation=self.orientation,
            layout=layout,
            topic=topic,
            exclude_papers=[self._own],
        )
        listed = [
            {
                "number": number,
                "id": poster.id,
                "paper": poster.paper[:120],
                "layout": poster.layout,
                "columns": poster.columns,
                "topics": poster.topics,
                "analysis": poster.analysis[:400],
            }
            for number, poster in enumerate(found, 1)
        ]
        images = [sheet(self.library, found)] if found else []
        result: dict[str, Any] = {"posters": listed}
        if not found:
            result["note"] = "nothing matched; try another query or drop the topic"
        return ToolResult(data=result, images=images)

    @tool(readonly=True)
    def view_poster(self, id: str) -> ToolResult:
        """Open one poster at full size, with its analysis, before keeping it.

        Args:
            id: A poster id from find_posters.
        """
        poster = self._allowed().get(id)
        if poster is None:
            return tool_error("unknown_poster", f"not in the library: {id}")
        image = scale_png(self.library.image_path(id).read_bytes(), max_side=VIEW_SIDE)
        return ToolResult(
            data={
                "id": poster.id,
                "paper": poster.paper,
                "layout": poster.layout,
                "columns": poster.columns,
                "topics": poster.topics,
                "analysis": poster.analysis,
            },
            images=[image],
        )

    @tool(readonly=True)
    def compare_posters(self, ids: list[str]) -> ToolResult:
        """Show several posters side by side with their analyses, to see what they share.

        Args:
            ids: Poster ids from find_posters.
        """
        allowed = self._allowed()
        if unknown := [poster_id for poster_id in ids if poster_id not in allowed]:
            return tool_error("unknown_poster", f"not in the library: {unknown}")
        chosen = [allowed[poster_id] for poster_id in ids]
        return ToolResult(
            data={
                "posters": [
                    {
                        "number": number,
                        "id": poster.id,
                        "layout": poster.layout,
                        "columns": poster.columns,
                        "analysis": poster.analysis,
                    }
                    for number, poster in enumerate(chosen, 1)
                ]
            },
            images=[sheet(self.library, chosen)] if chosen else [],
        )

    # Stateful: it copies the sets into the pack.
    @tool
    def induce_style(self, sets: list[Induction]) -> ToolResult:
        """Keep each direction's set of posters and the look they share. Every trait names the posters that show it; one fewer than half the set shows is refused. Calling again replaces the whole choice.

        Args:
            sets: One per direction: `direction`, `ids`, and `contract` (palette swatches, chrome, titlebar, density, figures).
        """
        if not sets:
            return tool_error("not_shared", "keep a set for every offered direction")
        if len({item.direction for item in sets}) < len(sets):
            return tool_error("not_shared", "one set per direction")
        allowed = self._allowed()
        problems = []
        for item in sets:
            problems += [
                f"{item.direction}: {problem}"
                for problem in contract.set_problems(
                    item, allowed, self.offered, self.orientation, self._counts
                )
            ]
        if problems:
            return tool_error("not_shared", "\n".join(problems))
        contract.keep(self.pack, self.library, sets)
        return ToolResult(data={"kept": {item.direction: item.ids for item in sets}})

    def verdict(self) -> Verdict:
        """Passes once every offered direction has its set."""
        missing = contract.styles_missing(self.pack, self.offered)
        findings = (
            [
                {
                    "check": "style",
                    "severity": "error",
                    "message": "Direction "
                    + ", ".join(missing)
                    + " has no set and look; keep one with induce_style.",
                }
            ]
            if missing
            else []
        )
        return Verdict(
            passed=not findings,
            counts={"error": len(findings), "warning": 0, "info": 0},
            findings=findings,
        )
