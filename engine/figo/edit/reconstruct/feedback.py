"""Residual rounds: where the reconstruction still looks unlike the original,
told to the agent once the gate has passed.

The gate holds the figure to the original within fixed tolerances; past them,
the render can still differ: a thin line missed, a fill a shade off, a small
icon left out. When the agent wants to stop with the gate passed,
:class:`Residual` compares the latest render with the original
(:func:`figo.canvas.regions.compare`) and, while regions remain, sends back
the :data:`REGIONS_PER_ROUND` largest for it to compare and fix. The original
stays the standard; nothing here changes it.

Rounds end when no region remains, after :data:`MAX_RESIDUAL_ROUNDS` sent
rounds, when a round left the residual share less than :data:`MIN_PROGRESS`
lower than the one before (the rest is font shape and texture the agent
cannot match), or when the agent stops again on the revision it was told
about (it judged every region noise). Every round, sent or stopping, lands in
``pack.json`` (``residual_rounds``) with the revision and its residual share,
so a run shows how far the rounds took the figure.
"""

from __future__ import annotations

from typing import Any

from figo.canvas.regions import Difference, compare
from figo.figure.pack import Pack

#: Rounds of regions sent per figure: each costs the agent a compare-and-fix
#: pass, and past three the remaining regions are mostly the font's shape.
MAX_RESIDUAL_ROUNDS = 3
#: Regions one round lists, the largest first.
REGIONS_PER_ROUND = 3
#: Relative drop of the residual share a sent round must buy for another one.
MIN_PROGRESS = 0.1


class Residual:
    """The residual rounds of one reconstruction pack; a figure toolkit's critic."""

    def __init__(self, pack: Pack, canvas: tuple[int, int]) -> None:
        self._pack = pack
        self._canvas = canvas

    @property
    def rounds(self) -> list[dict[str, Any]]:
        return list(self._pack.meta.get("residual_rounds") or [])

    def __call__(self, render: bytes, revision: int) -> str | None:
        """The next round's message, or ``None`` to let the agent stop."""
        rounds = self.rounds
        if rounds and rounds[-1]["revision"] == revision:
            return None  # stopped again unchanged: it judged the regions noise
        found = compare(self._pack.blueprint_path.read_bytes(), render, self._canvas)
        regions = found.regions[:REGIONS_PER_ROUND]
        sent = [entry for entry in rounds if entry["regions"]]
        stop = None
        if not regions:
            stop = "clean"
        elif len(sent) >= MAX_RESIDUAL_ROUNDS:
            stop = "rounds"
        elif sent and found.share > sent[-1]["share"] * (1 - MIN_PROGRESS):
            stop = "no_progress"
        entry: dict[str, Any] = {
            "revision": revision,
            "share": round(found.share, 4),
            "regions": [] if stop else [_record(d) for d in regions],
        }
        if stop:
            entry["stop"] = stop
        self._pack.update(residual_rounds=[*rounds, entry])
        if stop:
            return None
        return message(regions, len(sent) + 1, found.share)


def _record(difference: Difference) -> dict[str, Any]:
    return {
        "kind": difference.kind,
        "blueprint": [round(v) for v in difference.blueprint.to_list()],
    }


def message(regions: list[Difference], index: int, share: float) -> str:
    """What one round tells the agent: the regions, and how to work them."""
    listed = "\n".join(f"{n}. {d.describe()}" for n, d in enumerate(regions, 1))
    return (
        f"The gate passed. Residual round {index} of {MAX_RESIDUAL_ROUNDS}: the "
        f"render still differs from the original over {share:.1%} of the figure, "
        f"largest first:\n{listed}\n"
        "Open each with compare_region([x, y, w, h]). Fix a real difference with "
        "numbers from measure_region; leave one that is only the font's shape or "
        "the original's texture. Then finish again."
    )
