"""Run one agent session in a pack.

The runner owns everything around the planner: writing what the agent
receives (prompts and tool declarations) into the run directory, running the
planner, judging the end state with the toolkit's own verdict, and writing
the run record. It knows nothing about phases; the pipeline
(``figo.figure.pipeline``) builds the toolkit and prompts of each.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from figo.planner.base import Planner
from figo.session.history import RevisionHistory
from figo.session.run_record import RunRecord, write_run_record
from figo.tools.file_tools import FILE_TOOLS
from figo.tools.toolkit import Toolkit
from figo.utils.io import write_json_atomic, write_text_atomic
from figo.utils.logging import get_logger
from figo.utils.version import code_version

logger = get_logger("runner")


def run_session(
    *,
    phase: str,
    workdir: Path,
    history: RevisionHistory,
    run_dir: Path,
    toolkit: Toolkit,
    planner: Planner,
    system_prompt: str,
    user_message: str,
    events: Callable[[str, Any], None] | None = None,
) -> RunRecord:
    """Run a planner session and write ``result.json`` into ``run_dir``.

    ``workdir`` is where the agent works and ``history`` the revisions of its
    artifact; the record counts the revisions the session created. The caller
    owns the toolkit and the renderer behind it and closes them.
    """
    if planner.hooked_file_tools:
        # Its own Read/Write/Edit already go through the toolkit's guards.
        toolkit.remove_tools(FILE_TOOLS)
    # Keep exactly what the agent receives, for review: the rendered prompts
    # and the tool declarations as published (descriptions substituted).
    write_text_atomic(run_dir / "system_prompt.md", system_prompt)
    write_text_atomic(run_dir / "user_prompt.md", user_message)
    write_json_atomic(run_dir / "tools.json", [
        {"name": t.name, "description": t.description, "input_schema": t.input_schema}
        for t in toolkit.list_tools()
    ])  # fmt: skip
    start = history.latest()
    before = len(history)
    logger.info(
        "%s session: %s starting (%d tools)",
        phase,
        planner.name,
        len(toolkit.tool_names()),
    )
    started = time.perf_counter()
    result = planner.solve(
        system_prompt=system_prompt,
        user_message=user_message,
        toolkit=toolkit,
        events=events,
    )
    elapsed = time.perf_counter() - started
    # The environment judges the end state on its own; the agent's ``finish``
    # claim is recorded next to it, never in its place.
    final = toolkit.final_verdict()
    record = RunRecord(
        phase=phase,
        run_id=run_dir.name,
        planner=planner.name,
        # The model the agent really ran, as its backend reports it.
        model=result.stats.get("model"),
        pack=str(workdir),
        elapsed_s=round(elapsed, 2),
        agent_finish=result.finish_result,
        agent_error=result.error,
        verdict=final.to_dict(limit=50) if final is not None else None,
        gate_refusals=toolkit.gate_refusals,
        claims=list(toolkit.claims),
        revisions={
            "baseline": start.index if start is not None else None,
            "final": final.revision if final is not None else None,
            "created": len(history) - before,
            "total": len(history),
        },
        tool_calls=dict(toolkit.tool_counts),
        planner_stats=result.stats,
        code=code_version(),
    )
    write_run_record(run_dir / "result.json", record)
    if events is not None:
        events(
            "session",
            {
                "phase": phase,
                "planner": planner.name,
                "elapsed_s": record.elapsed_s,
                "agent": (result.finish_result or {}).get("status"),
                "agent_error": result.error,
                "gate_passed": (final.passed if final is not None else None),
                "gate_refusals": record.gate_refusals,
                "cost_usd": result.stats.get("total_cost_usd"),
            },
        )
    logger.info(
        "%s session ended after %.0f s: gate %s, agent %s",
        phase,
        elapsed,
        "passed" if final is None or final.passed else "failed",
        (result.finish_result or {}).get("status", "did not finish"),
    )
    return record
