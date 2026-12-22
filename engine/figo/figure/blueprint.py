"""Choosing the blueprint: the user picks a candidate, or asks to edit one.

Candidates and their edits come from :mod:`figo.figure.candidates`; screening
from :mod:`figo.figure.measure`. The chosen image is copied to
``blueprint/blueprint.png``; every candidate, the chosen one too, stays in
``blueprint/candidates/`` so the pick can be compared with the rest. Its text
lines go to ``blueprint/ocr.json``.

Every step lands in ``pack.json`` (``blueprint``) before the next one starts,
so an interrupted run resumes without drawing again.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Sequence
from typing import Any

import httpx

from figo.ask import Answer, Asker, Brief, Question
from figo.figure.candidates import (
    Generate,
    candidate_file,
    edit_candidate,
    redraw_candidate,
)
from figo.figure.measure import screening_line
from figo.figure.pack import Pack
from figo.figure.spec import FigureSpec
from figo.imagegen import ImageSettings
from figo.utils.io import write_json_atomic
from figo.utils.logging import get_logger

logger = get_logger("blueprint")

#: Screening scores closer than this count as a tie, which the first layout
#: direction wins: it is the composition the user prefers (the inset one).
SCORE_TIE = 0.05


def ranked(candidates: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drawn candidates, best screening first; near ties go to the one with
    fewer lines the spec does not name, then the earlier direction, then the
    drawing order."""
    drawn = [c for c in candidates if c["image"]]
    best = max(((c.get("screening") or {}).get("score", 0) for c in drawn), default=0)

    def key(candidate: dict[str, Any]) -> tuple[bool, int, int, float]:
        screening = candidate.get("screening") or {}
        score = screening.get("score", 0)
        return (
            best - score > SCORE_TIE,
            screening.get("extra_lines", 0),
            candidate.get("direction") or 0,
            -score,
        )

    return sorted(drawn, key=key)


#: The extra option of the choice, while there is room for one: draw the
#: recommended candidate again from the same prompt and inputs.
REDRAW = "Draw the recommended one again from the same prompt"


def _question(
    options: Sequence[dict[str, Any]], round_index: int, pack: Pack
) -> Question:
    files = ", ".join(str(pack.root / c["image"]) for c in options)
    lines = [screening_line(c) for c in options]
    if len(lines) < 4:
        lines.append(REDRAW)
    return Question(
        id=f"q-blueprint-{round_index}",
        question="Which candidate becomes the blueprint? Pick one, or type feedback "
        "to edit one (e.g. 'c2: move the encoder to the left'; without a name the "
        "recommended one is edited).",
        why=f"The SVG follows the blueprint's layout and style. Images: {files}",
        options=lines,
        recommended=0,
        images=[str(pack.root / c["image"]) for c in options],
    )


def _target(
    reply: str, options: Sequence[dict[str, Any]]
) -> tuple[dict[str, Any], str]:
    """Which candidate typed feedback is about, and the feedback itself."""
    match = re.match(r"^\s*(c\d+(?:-[er]\d+)*)\s*[:,-]\s*(.+)$", reply, flags=re.DOTALL)
    if match:
        for candidate in options:
            if candidate["name"] == match.group(1):
                return candidate, match.group(2)
    return options[0], reply


def choose_blueprint(
    pack: Pack,
    spec: FigureSpec,
    settings: ImageSettings,
    asker: Asker | None,
    *,
    generate: Generate | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Let the user pick the blueprint, editing candidates on request.

    Without an asker the best-screened candidate is taken and the record says
    nobody chose. The chosen image is copied to ``blueprint/blueprint.png``.
    """
    request = {"generate": generate, "transport": transport}
    blueprint = pack.blueprint
    rounds: list[dict[str, Any]] = list(blueprint.get("rounds") or [])
    options = ranked(blueprint["candidates"])[:4]
    chosen, by = None, "default"
    while asker is not None and chosen is None:
        question = _question(options, len(rounds) + 1, pack)
        answer: Answer = asker.ask(question, accepted=Brief())
        entry = {"question": question.id, "options": [c["name"] for c in options]}
        if answer.option == len(options):  # the redraw option
            parent = options[0]
            rounds.append({**entry, "redraw": parent["name"]})
            pack.update(blueprint={**pack.blueprint, "rounds": rounds})
            logger.info("drawing %s again", parent["name"])
            record = redraw_candidate(pack, spec, settings, parent, **request)
        elif answer.option is not None or answer.answer == "done":
            index = answer.option if answer.option is not None else 0
            chosen = options[index]
            by = (
                "default"
                if answer.accepted_default or answer.answer == "done"
                else "user"
            )
            rounds.append({**entry, "chose": chosen["name"]})
            break
        else:
            parent, feedback = _target(answer.answer, options)
            rounds.append({**entry, "edit": parent["name"], "feedback": feedback})
            pack.update(blueprint={**pack.blueprint, "rounds": rounds})
            logger.info("editing %s: %s", parent["name"], feedback)
            record = edit_candidate(pack, spec, settings, parent, feedback, **request)
        if record["image"] is None:
            logger.warning("drawing failed: %s", record["error"])
            rounds[-1]["error"] = record["error"]
            continue
        # The new drawing leads, then what it was made from, then the rest.
        rest = [c for c in options if c["name"] != parent["name"]]
        options = [record, parent, *rest][:4]
        by = "user"
    if chosen is None:
        chosen = options[0]
    shutil.copyfile(pack.candidate_image(chosen["name"]), pack.blueprint_path)
    lines = candidate_file(pack, chosen["name"]).get("ocr", [])
    write_json_atomic(
        pack.blueprint_ocr_path, {"blueprint": chosen["name"], "lines": lines}
    )
    pack.update(
        blueprint={
            **pack.blueprint,
            "rounds": rounds,
            "chosen": chosen["name"],
            "chosen_by": by,
        }
    )
    logger.info("blueprint: %s (%s)", chosen["name"], by)
    return chosen
