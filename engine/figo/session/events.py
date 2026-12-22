"""Stage events shared by the figure, edit, and poster pipelines.

A run first announces its :func:`plan`, the stages it goes through in order;
then each stage says when it starts and ends (:func:`enter`, :func:`leave`).
Every pipeline says it the same way, so a front end can draw the run as a
chain and mark where it is. A stage event for a name outside the plan is a
step inside the current stage (the edit's rounds announce theirs).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

#: Sends one progress event to the front end (under pi, the bridge):
#: ``emit(kind, data)``. The one definition every pipeline uses.
Emit = Callable[[str, Any], None]


def plan(events: Emit | None, stages: Sequence[str], done: Iterable[str] = ()) -> None:
    """Announce the stages this run goes through, in order, before the first
    starts; ``done`` are those an earlier run of the pack finished, which this
    one skips."""
    if events is not None:
        finished = set(done)
        events(
            "plan",
            {"stages": list(stages), "done": [s for s in stages if s in finished]},
        )


def enter(events: Emit | None, stage: str) -> None:
    """Announce that ``stage`` started."""
    if events is not None:
        events("stage", {"stage": stage})


def leave(events: Emit | None, stage: str) -> None:
    """Announce that ``stage`` finished."""
    if events is not None:
        events("stage", {"stage": stage, "done": True})
