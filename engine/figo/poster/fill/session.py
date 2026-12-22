"""The fill phase as an agent session: running it with a planner."""

from __future__ import annotations

import time
from typing import Any

from figo.poster.fill.prompts import prompts
from figo.poster.fill.toolkit import PHASE, PosterToolkit
from figo.poster.pack import PosterPack
from figo.session.events import enter, leave


def fill_session(
    run: PosterPack, renderer: Any, *, events: Any = None
) -> dict[str, Any]:
    """Run the fill phase on ``run``; its outcome, also kept in the session folder."""
    from figo.planner.base import build_planner
    from figo.planner.pi import PiPlanner
    from figo.tools.file_tools import FILE_TOOLS
    from figo.utils.io import write_json_atomic, write_text_atomic

    folder = run.new_session_dir("fill")
    toolkit = PosterToolkit(
        run, renderer, consult=PiPlanner.consultant(),
        trace_path=folder / "trace.jsonl", events=events,
    )  # fmt: skip
    agent = build_planner(cwd=run.root, run_dir=folder, phase=PHASE)
    if agent.hooked_file_tools:
        toolkit.remove_tools(FILE_TOOLS)
    system, user = prompts(run)
    write_text_atomic(folder / "system_prompt.md", system)
    write_text_atomic(folder / "user_prompt.md", user)
    started = time.perf_counter()
    enter(events, "fill")
    try:
        result = agent.solve(
            system_prompt=system, user_message=user, toolkit=toolkit, events=events
        )
    finally:
        leave(events, "fill")
    final = toolkit.final_verdict()
    outcome = {
        "run": str(run.root),
        "passed": final.passed,
        "findings": [f["message"] for f in final.findings],
        "rounds": toolkit.rounds,
        "gate_refusals": toolkit.gate_refusals,
        "faithfulness": toolkit.faithfulness.rounds(),
        "agent_finish": result.finish_result,
        "agent_error": result.error,
        "elapsed_s": round(time.perf_counter() - started, 1),
        "tool_calls": dict(toolkit.tool_counts),
        "planner_stats": result.stats,
        "session": str(folder),
    }
    write_json_atomic(folder / "result.json", outcome)
    run.record_session("fill", outcome)
    return outcome
