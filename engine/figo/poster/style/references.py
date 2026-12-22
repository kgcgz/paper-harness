"""The user's reference pick: one poster per direction, or none.

After the style session has kept each direction's set and look, the user
picks the one poster of the set that is the look's reference, as the figure
task's ``choose_references`` does. The pick is stored in ``style.json`` (a
pack-relative image path, or ``null``), so a resumed run does not ask again.
The template's parts follow the shared look either way; the picture says
which of the set the user meant, and the fill session may look at it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from figo.ask import Asker, Brief, DefaultAsker, Question
from figo.poster.pack import PosterPack
from figo.poster.style import contract
from figo.utils.io import write_json_atomic

#: What the user answers to take no reference poster.
NO_REFERENCE = "None: no reference poster"


def choose_references(
    pack: PosterPack,
    asker: Asker | None,
    events: Callable[[str, Any], None] | None = None,
) -> None:
    """Let the user pick, per direction, one poster of its set, or none."""
    records = contract.load_style(pack)
    if not records:
        return
    changed = False
    for record in records:
        if "reference" in record:
            continue
        support = support_counts(record)
        best = max(range(len(record["ids"])), key=lambda n: (support[n], -n))
        images = [str((pack.style_dir / name).resolve()) for name in record["images"]]
        question = Question(
            id=f"q-reference-{record['direction'].replace('_', '-')}",
            question=f"Direction {record['direction']}: which poster is the look's "
            "reference (or none)?",
            why="The template's parts follow the shared look either way; the "
            "picture says which of the set you meant.",
            options=[
                f"{poster_id} (cited by {support[number - 1]} traits) {images[number - 1]}"
                for number, poster_id in enumerate(record["ids"], 1)
            ]
            + [NO_REFERENCE],
            recommended=best,
            images=images,
        )
        answer = (asker or DefaultAsker()).ask(question, accepted=Brief())
        picked = answer.option if answer.option is not None else best
        record["reference"] = (
            record["images"][picked] if picked < len(record["images"]) else None
        )
        changed = True
        if events is not None:
            events(
                "reference",
                {"direction": record["direction"], "image": record["reference"]},
            )
    if changed:
        write_json_atomic(pack.style_path, records)


def support_counts(record: dict[str, Any]) -> list[int]:
    """How many traits of the direction's contract cite each poster of its set."""
    style = contract.PosterStyle.model_validate(record["contract"])
    index = {poster_id: number for number, poster_id in enumerate(record["ids"])}
    counts = [0] * len(record["ids"])
    for _, evidence in style.traits():
        for poster_id in set(evidence) & set(index):
            counts[index[poster_id]] += 1
    return counts
