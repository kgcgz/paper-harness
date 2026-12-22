"""Finding the exemplars or posters that fit a new figure or poster.

Text first, then the labels. BM25 scores each exemplar's caption and method
text against the query (the new figure's summary); exemplars of the asked
topic come first, and only when there are too few does the search widen to
the whole library; a matching structure adds a bonus, since a figure's
composition is what an exemplar mostly lends. The ranking is
a shortlist: an agent looks at the pictures (:mod:`figo.library.sheet`) and picks.

BM25 needs no model and no network; a vector search can replace
:func:`search` behind the same signature.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable

from figo.library.store import Exemplar, Library

#: BM25 parameters: term saturation and length normalization (the usual values).
K1, B = 1.5, 0.75
#: Score added for the asked structure, as a share of the best text score.
STRUCTURE_BONUS = 0.5
#: Fewest exemplars of the asked topic before the search widens to all.
MIN_IN_TOPIC = 6
#: Words too common in method text to tell figures apart.
STOP = {
    "the",
    "a",
    "an",
    "of",
    "and",
    "or",
    "to",
    "in",
    "on",
    "for",
    "with",
    "by",
    "from",
    "is",
    "are",
    "we",
    "our",
    "this",
    "that",
    "as",
    "at",
    "be",
    "it",
    "its",
    "which",
    "each",
    "into",
    "using",
    "use",
    "used",
    "via",
    "over",
    "then",
    "than",
    "can",
    "figure",
    "fig",
    "method",
    "model",
    "section",
}


def search_pool(
    library: Library, *, exclude_papers: Iterable[str] = ()
) -> list[Exemplar]:
    """The figures a session may use: reviewed and kept, none from the excluded
    papers (the paper being drawn, so a run never copies its own figure)."""
    excluded = {normal_title(title) for title in exclude_papers if title}
    return [e for e in library.usable() if normal_title(e.paper) not in excluded]


def search(
    library: Library,
    query: str,
    *,
    topic: str | None = None,
    structure: str | None = None,
    exclude_papers: Iterable[str] = (),
    limit: int = 12,
) -> list[Exemplar]:
    """The ``limit`` exemplars that best fit ``query``.

    Args:
        topic: Prefer exemplars with this topic (primary or secondary).
        structure: Rank exemplars with this structure higher.
        exclude_papers: Titles whose figures must not come back: the paper
            being drawn, so a run never copies its own figure.
    """
    pool = search_pool(library, exclude_papers=exclude_papers)
    if topic:
        in_topic = [e for e in pool if topic in e.topics]
        pool = in_topic if len(in_topic) >= MIN_IN_TOPIC else pool
    # The analysis says how a figure is drawn, so a query may ask for a look
    # ("pale cards with shadows") as well as for a method.
    documents = [tokens(f"{e.caption} {e.text} {e.analysis}") for e in pool]
    scores = bm25(tokens(query), documents)
    best = max(scores, default=0.0) or 1.0
    ranked = sorted(
        zip(pool, scores, strict=True),
        key=lambda item: (
            -(
                item[1]
                + (
                    STRUCTURE_BONUS * best
                    if structure and item[0].structure == structure
                    else 0.0
                )
            )
        ),
    )
    text = [exemplar for exemplar, _ in ranked]
    return text[:limit]


def bm25(query: list[str], documents: list[list[str]]) -> list[float]:
    if not documents:
        return []
    average = sum(map(len, documents)) / len(documents) or 1.0
    frequency = Counter(word for doc in documents for word in set(doc))
    count = len(documents)
    scores = []
    for doc in documents:
        terms = Counter(doc)
        score = 0.0
        for word in set(query):
            if word not in terms:
                continue
            idf = math.log(
                1 + (count - frequency[word] + 0.5) / (frequency[word] + 0.5)
            )
            tf = terms[word]
            score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * len(doc) / average))
        scores.append(score)
    return scores


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9-]+", text.lower()) if w not in STOP]


def normal_title(title: str) -> str:
    """A title compared ignoring case, punctuation, and a ``.pdf`` suffix."""
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\.pdf$", "", title.lower())).strip()
