"""The brief phase as an agent session: running it with a planner."""

from __future__ import annotations

import time
from typing import Any

from figo.ask import Asker
from figo.poster.brief.prompts import prompts
from figo.poster.brief.toolkit import PHASE, BriefToolkit
from figo.poster.pack import PosterPack
from figo.session.events import enter, leave
from figo.sources.paper import Paper


def brief_session(
    pack: PosterPack, paper: Paper, *, asker: Asker | None, events: Any = None
) -> dict[str, Any]:
    """Run the brief phase on ``pack``; its outcome, also kept in the session folder."""
    from figo.planner.base import build_planner
    from figo.tools.file_tools import FILE_TOOLS
    from figo.utils.io import write_json_atomic, write_text_atomic

    folder = pack.new_session_dir("brief")
    toolkit = BriefToolkit(
        pack, paper, asker=asker, trace_path=folder / "trace.jsonl", events=events
    )
    agent = build_planner(cwd=pack.root, run_dir=folder, phase=PHASE)
    if agent.hooked_file_tools:
        toolkit.remove_tools(FILE_TOOLS)
    system, user = prompts(pack, may_ask=asker is not None)
    write_text_atomic(folder / "system_prompt.md", system)
    write_text_atomic(folder / "user_prompt.md", user)
    started = time.perf_counter()
    enter(events, "brief")
    try:
        result = agent.solve(
            system_prompt=system, user_message=user, toolkit=toolkit, events=events
        )
    finally:
        leave(events, "brief")
        toolkit.close()
    outcome = {
        "pack": str(pack.root),
        "frozen": pack.spec_frozen,
        "agent_finish": result.finish_result,
        "agent_error": result.error,
        "elapsed_s": round(time.perf_counter() - started, 1),
        "tool_calls": dict(toolkit.tool_counts),
        "planner_stats": result.stats,
        "session": str(folder),
    }
    write_json_atomic(folder / "result.json", outcome)
    pack.record_session("brief", outcome)
    return outcome
