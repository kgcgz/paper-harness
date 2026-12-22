"""The poster style phase as an agent session: running it with a planner."""

from __future__ import annotations

import time
from typing import Any

from figo.library.posters import PosterLibrary
from figo.poster.pack import PosterPack
from figo.poster.spec import load_spec
from figo.poster.style.contract import load_style
from figo.poster.style.prompts import prompts
from figo.poster.style.toolkit import PHASE, StyleTools
from figo.session.events import enter, leave


def style_session(
    pack: PosterPack, library: PosterLibrary, *, events: Any = None
) -> dict[str, Any]:
    """Run the style phase on ``pack``; its outcome, also kept in the session folder.

    The spec must be frozen: its orientation picks the directions. The session
    writes only through ``induce_style``, which copies the sets into the pack.
    """
    from figo.planner.base import build_planner
    from figo.tools.file_tools import FILE_TOOLS
    from figo.utils.io import write_json_atomic, write_text_atomic

    spec = load_spec(pack.spec_path)
    assert spec.orientation is not None  # submit_spec requires it
    folder = pack.new_session_dir("style")
    toolkit = StyleTools(
        pack,
        library,
        own_paper=pack.paper().title,
        orientation=spec.orientation,
        trace_path=folder / "trace.jsonl",
        events=events,
    )
    agent = build_planner(cwd=pack.root, run_dir=folder, phase=PHASE)
    if agent.hooked_file_tools:
        toolkit.remove_tools(FILE_TOOLS)
    system, user = prompts(pack, spec, toolkit.offered)
    write_text_atomic(folder / "system_prompt.md", system)
    write_text_atomic(folder / "user_prompt.md", user)
    started = time.perf_counter()
    enter(events, "style")
    try:
        result = agent.solve(
            system_prompt=system, user_message=user, toolkit=toolkit, events=events
        )
    finally:
        leave(events, "style")
    outcome = {
        "pack": str(pack.root),
        "directions": list(toolkit.offered),
        "kept": {
            record["direction"]: len(record["ids"]) for record in load_style(pack)
        },
        "agent_finish": result.finish_result,
        "agent_error": result.error,
        "elapsed_s": round(time.perf_counter() - started, 1),
        "tool_calls": dict(toolkit.tool_counts),
        "planner_stats": result.stats,
        "session": str(folder),
    }
    write_json_atomic(folder / "result.json", outcome)
    pack.record_session("style", outcome)
    return outcome
