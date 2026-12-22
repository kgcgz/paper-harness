"""The fill phase's tools and gate over one poster run (design §18.7).

The agent writes ``cards/<id>.html`` with its own file tools; the write is
measured (:func:`figo.poster.fill.run_round`, once per change however many
writes one response made) and the report comes back with it. Its tools here:
``render``, ``set_lever``, ``view``, ``restore_revision``, ``read_skill``, and
``finish``. Everything but ``cards/`` is read-only.

The gate is the latest round's findings: the agent may not stop while any
remain, up to the base toolkit's refusals or until the round budget is spent.
Once it passes, the faithfulness review (:mod:`figo.poster.fill.review`) reads
the cards against the paper before the agent may stop.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from figo.poster import SKILLS, limits
from figo.poster.fill.feedback import (
    FillRound,
    card_view,
    needs_attention,
    poster_view,
    region_view,
    report,
    run_round,
)
from figo.poster.fill.review import Consult, Faithfulness
from figo.poster.pack import PosterPack
from figo.skills import SkillTools, phase_skills
from figo.tools.base import ToolResult, tool, tool_error
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict

PHASE = "poster-fill"


def skills() -> list[Any]:
    return phase_skills(SKILLS, PHASE)


class PosterToolkit(Toolkit):
    def __init__(
        self,
        run: PosterPack,
        renderer: Any,
        *,
        consult: Consult | None = None,
        trace_path: Path | None = None,
        events: Any = None,
    ) -> None:
        access = FileAccess(base_dir=run.root, read_roots=(run.root,),
                            write_roots=(run.cards_dir,))  # fmt: skip
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.run = run
        self.renderer = renderer
        self.latest: FillRound | None = None
        self.faithfulness = Faithfulness(run, consult)
        self.add_tools([self.render, self.set_lever, self.view, self.restore_revision])
        self.add_tool(SkillTools(skills()).read_skill)

    @property
    def rounds(self) -> int:
        return len(self.run.history())

    # -- rounds ---------------------------------------------------------

    def _measure(self) -> FillRound:
        self.latest = run_round(self.run, self.renderer)
        return self.latest

    def _current(self) -> FillRound:
        """The latest round, or a new one if a fragment or lever changed since."""
        if self.latest is None or self.run.changed():
            return self._measure()
        return self.latest

    def _png(self, result: FillRound) -> bytes:
        return (self.run.revision(result.index) / "poster.png").read_bytes()

    def _answer(self, result: FillRound, *, whole_poster: bool = False) -> ToolResult:
        """The report, with pictures of the cards it names (and the poster)."""
        png = self._png(result)
        images = [poster_view(png)] if whole_poster else []
        images += [card_view(png, c) for c in result.cards if needs_attention(c)]
        return ToolResult(data={"feedback": report(result, self.run.fragments())},
                          images=images)  # fmt: skip

    # -- tools ----------------------------------------------------------

    @tool
    def render(self, whole_poster: bool = False) -> ToolResult:
        """Measure the poster as it is now: the gate's findings, each off-band card's fragment and picture.

        Args:
            whole_poster: Also return a picture of the whole poster (long edge 2576 px).
        """
        return self._answer(self._measure(), whole_poster=whole_poster)

    @tool
    def set_lever(self, target: str, lever: str, value: float) -> ToolResult:
        """Set a lever, then measure. A card's: gap (px between its blocks, 0-60), figure_scale (its figure, 0.8-1.0). The poster's: font_scale (every card's text size, 0.9-1.1).

        Args:
            target: A card's id, as in the report, or 'poster' for font_scale.
            lever: gap or figure_scale for a card; font_scale for 'poster'.
            value: Within the lever's range.
        """
        try:
            self.run.set_lever(target, lever, value)
        except ValueError as exc:
            return tool_error("bad_lever", str(exc))
        return self._answer(self._measure())

    @tool(readonly=True)
    def view(self, target: str) -> ToolResult:
        """A picture from the latest measurement: 'poster' (whole, long edge 2576 px), a card id (full resolution), or a box 'x,y,w,h' in canvas px.

        Args:
            target: 'poster', a card id, or 'x,y,w,h'.
        """
        if self.latest is None:
            return tool_error("not_measured", "nothing measured yet; call render")
        png = self._png(self.latest)
        cards = {c.id: c for c in self.latest.cards}
        try:
            if target == "poster":
                image = poster_view(png)
            elif target in cards:
                image = card_view(png, cards[target], width=None)
            else:
                image = region_view(png, target)
        except ValueError as exc:
            return tool_error("bad_target", f"{exc}; cards: {', '.join(cards)}")
        return ToolResult(
            data={"view": target, "round": self.latest.index}, images=[image]
        )

    @tool
    def restore_revision(self, revision: int) -> ToolResult:
        """Make an earlier round's fragments and levers current again, then measure.

        Args:
            revision: The round number, as in the report's heading.
        """
        try:
            self.run.restore(revision)
        except ValueError as exc:
            return tool_error("bad_revision", str(exc))
        return self._answer(self._measure())

    # -- hooks ----------------------------------------------------------

    def _is_card(self, path: str | Path) -> bool:
        path = Path(path)
        path = path if path.is_absolute() else self.run.root / path
        return path.resolve().parent == self.run.cards_dir

    def observe(self, *, command: dict[str, Any], result: ToolResult) -> ToolResult:
        """A card written with the harness's own file tool (planners without file
        tools of their own) is measured as pi's writes are in ``after_edit``."""
        written = command["tool"] == "write_text_file" and not result.is_error
        if written and self._is_card(command["arguments"].get("path", "")):
            result.data["feedback"] = report(self._current(), self.run.fragments())
        return result

    def after_edit(self, path: Path) -> str | None:
        if not self._is_card(path):
            return None
        with self._lock.write():
            result = self._current()
        shown = [c.id for c in result.cards if needs_attention(c)]
        hint = f"\n\n(Pictures of {', '.join(shown)}: call `view` with a card id.)"
        return report(result, self.run.fragments()) + (hint if shown else "")

    def verdict(self) -> Verdict:
        result = self._current()
        messages = [
            *(f"cards/{card}.html: {e}" for card, errors in result.rejected.items()
              for e in errors),
            *result.findings,
        ]  # fmt: skip
        verdict = Verdict(
            passed=not messages,
            counts={"error": len(messages)},
            findings=[
                {"check": "poster", "severity": "error", "message": m} for m in messages
            ],
            revision=result.index,
        )
        if self._events is not None:
            self._events("gate", verdict.to_dict(limit=10), revision=result.index)
        return verdict

    def final_verdict(self) -> Verdict:
        return self.verdict()

    def critique(self) -> str | None:
        return self.faithfulness.critique()

    def stop_decision(self) -> tuple[bool, Verdict | None]:
        """The base protocol; a spent round budget also lets the agent stop, and
        the poster goes to the user with its findings (design §18.3)."""
        may_stop, verdict = super().stop_decision()
        return may_stop or self.rounds >= limits.FILL_ROUNDS, verdict
