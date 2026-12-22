"""The faithfulness review: statements on the cards that the paper does not support.

The gate measures geometry and the spec's claims; it cannot tell a sentence
the paper makes from one written to fill a card. Once the gate passes, a
fresh model session reads the paper's text (``paper.md``) and every card's
text and lists the unsupported statements; the agent rewrites them and stops
again. At most MAX_REVIEWS reviews, each of a state not reviewed before; the
rounds are kept in ``faithfulness.json`` (the harness's, not the agent's).
"""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Callable, Mapping
from typing import Any

from figo.poster.pack import PosterPack

logger = logging.getLogger(__name__)

# pi's ``consult``: a question about a few named files, answered as text.
Consult = Callable[..., str]

MAX_REVIEWS = 2

PROMPT = """\
You check an academic poster against the paper it presents. `paper.md` is the
paper's text; `cards.md` is the text of every poster card, under its card id.

List every statement on the cards that the paper does not support: a fact, a
number, a comparison, a cause, or a consequence the paper does not state or
that contradicts it. Shortening, rephrasing, and choosing what to stress are
fine; judge content, not wording.

Answer with one line per unsupported statement:
- <card id>: "<the statement, quoted from cards.md>" -- <what the paper says instead, or: not in the paper>
If every statement is supported, answer exactly: NONE
"""


def cards_text(fragments: Mapping[str, str]) -> str:
    """Each card's text without markup, under its id: what a reader sees."""
    parts = []
    for card, fragment in fragments.items():
        text = re.sub(r"</(p|li|tr|figcaption|div)>|<br\s*/?>", "\n", fragment)
        text = re.sub(r"</t[dh]>", " | ", text)
        text = html.unescape(re.sub(r"<[^>]+>", "", text))
        lines = [" ".join(line.split()) for line in text.splitlines()]
        parts.append(f"## {card}\n\n" + "\n".join(line for line in lines if line))
    return "\n\n".join(parts) + "\n"


def unsupported(answer: str) -> list[str]:
    """The reviewer's listed statements; none for NONE or an answer without a list."""
    return [line[2:].strip() for line in answer.splitlines() if line.startswith("- ")]


class Faithfulness:
    def __init__(self, run: PosterPack, consult: Consult | None) -> None:
        self.run = run
        self.consult = consult

    def rounds(self) -> list[dict[str, Any]]:
        return self.run.faithfulness()

    def critique(self) -> str | None:
        """The agent's next message, or ``None`` to let it stop: no paper or
        reviewer, the reviews used up, this state reviewed already, or nothing
        unsupported."""
        paper = self.run.root / "paper.md"
        if self.consult is None or not paper.is_file():
            return None
        rounds = self.rounds()
        fragments = self.run.fragments()
        state = self.run.state(fragments)
        if len(rounds) >= MAX_REVIEWS or (rounds and rounds[-1]["state"] == state):
            return None
        entry: dict[str, Any] = {"state": state, "unsupported": []}
        try:
            answer = self.consult(
                PROMPT,
                {"paper.md": paper.read_bytes(),
                 "cards.md": cards_text(fragments).encode("utf-8")},
                title="Faithfulness review",
            )  # fmt: skip
        except Exception as exc:  # advice only: a failed review lets the agent stop
            logger.warning("faithfulness review failed: %s", exc, exc_info=True)
            entry["error"] = f"{type(exc).__name__}: {exc}"
        else:
            entry["unsupported"] = unsupported(answer)
        rounds.append(entry)
        self.run.save_faithfulness(rounds)
        if not entry["unsupported"]:
            return None
        return (
            f"The faithfulness review (review {len(rounds)} of {MAX_REVIEWS}) found "
            "statements the paper does not support. Replace each with what `paper.md` "
            "says, or with other content from it, keep every card FULL, then stop "
            "again:\n" + "\n".join(f"- {s}" for s in entry["unsupported"])
        )
