"""The run record: one JSON file per agent session that separates claims from verdicts.

``agent_finish`` is what the agent claimed. ``verdict`` is the environment's
deterministic judgement at the end of the session. Report the verdict (plus
the user's decision, stored in the pack), never the claim.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from figo.utils.io import write_json_atomic


@dataclass
class RunRecord:
    """Everything needed to review one agent session."""

    #: ``spec`` or ``draw``.
    phase: str
    #: Name of the run directory under ``.figo/runs/``.
    run_id: str
    planner: str
    model: str | None
    pack: str
    elapsed_s: float
    #: The accepted ``finish`` call (``status``, ``summary``): the agent's claim.
    agent_finish: dict[str, Any] | None
    #: Why the planner stopped abnormally, e.g. an SDK error.
    agent_error: str | None
    #: The environment's judgement when the session ended (``Verdict.to_dict``).
    verdict: dict[str, Any] | None
    #: Times the gate sent the agent back to work.
    gate_refusals: int = 0
    #: Each time the agent said it was done, in order (``Toolkit.claims``):
    #: how (``finish`` or ``turn_end``), the revision judged, whether the gate
    #: passed, and what followed (``refused``, ``critique``, ``stopped``).
    claims: list[dict[str, Any]] = field(default_factory=list)
    #: ``baseline`` (the latest revision when the session started), ``final``
    #: (the judged one), revisions ``created`` during the session, and ``total``.
    revisions: dict[str, Any] = field(default_factory=dict)
    #: Calls per harness tool, as counted by the toolkit.
    tool_calls: dict[str, int] = field(default_factory=dict)
    #: Backend-specific statistics, e.g. turns, token usage, and cost.
    planner_stats: dict[str, Any] = field(default_factory=dict)
    #: The figo commit that ran the session (``utils.version.code_version``).
    code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def write_run_record(path: Path, record: RunRecord) -> Path:
    """Write ``record`` as JSON atomically."""
    return write_json_atomic(path, record.to_dict())
