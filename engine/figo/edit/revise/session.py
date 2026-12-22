"""The plan session of one edit round: its runner (``docs/edit.md``)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from figo.ask import Asker
from figo.edit import Emit
from figo.edit.pack import EditPack
from figo.edit.revise import PHASE
from figo.edit.revise.plan import Plan, load_plan
from figo.edit.revise.plan_tools import PlanTools
from figo.edit.revise.prompts import prompts


class Planner(Protocol):
    """Plans one round: the confirmed plan, or ``None`` when the user cancelled
    or none was confirmed.

    Args:
        round_dir: The round's folder.
        request: The user's request.
        history: The kept edits' summaries.
        image: The failed drawing to replan from, or ``None``.
        failed: How the drawing failed.
    """

    def __call__(
        self,
        round_dir: Path,
        request: str,
        history: Sequence[str],
        image: Path | None = None,
        failed: str = "",
    ) -> Plan | None: ...


def plan_session(
    pack: EditPack, asker: Asker, *, events: Emit | None = None
) -> Planner:
    """A :data:`Planner` that runs the plan as a pi agent session."""

    def plan(
        round_dir: Path,
        request: str,
        history: Sequence[str],
        image: Path | None = None,
        failed: str = "",
    ) -> Plan | None:
        from figo.ocr import read_text
        from figo.planner.base import build_planner
        from figo.session.runner import run_session

        # Replanning looks at the failed drawing; a first plan at the image.
        shown = image or pack.current
        lines = read_text(shown.read_bytes())
        run_dir = pack.state_dir / "runs" / f"round{round_dir.name}-plan"
        run_dir.mkdir(parents=True, exist_ok=True)
        toolkit = PlanTools(
            root=pack.root, round_dir=round_dir, image=shown, request=request,
            lines=lines, asker=asker, before=pack.current if image else None,
            trace_path=run_dir / "trace.jsonl", events=events,
        )  # fmt: skip
        system, user = prompts(
            round_dir=pack.relative(round_dir), image=pack.relative(shown),
            size=toolkit.size, request=request, lines=lines, history=history,
            failed=failed,
        )  # fmt: skip
        record = run_session(
            phase=PHASE, workdir=pack.root, history=pack.history, run_dir=run_dir,
            toolkit=toolkit,
            planner=build_planner(cwd=pack.root, run_dir=run_dir, phase=PHASE),
            system_prompt=system, user_message=user, events=events,
        )  # fmt: skip
        passed = record.verdict is not None and record.verdict["passed"]
        if not passed or toolkit.cancelled:
            return None
        return load_plan(toolkit.plan_path)

    return plan
