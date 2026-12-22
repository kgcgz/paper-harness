"""Screening a drawn candidate: the text OCR reads, measured against the spec.

Screening annotates, it never discards: a candidate the image model drew with
a made-up module or a stray caption still reaches the user, who needs to know
what the text says before picking it. The spec is frozen, so its labels are
the measure a candidate's text is held to.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from figo.figure.spec import FigureSpec
from figo.ocr import TextBox, words

#: Two OCR lines whose boxes share more than this fraction of the smaller one
#: are reported as crowded.
CROWDED_OVERLAP = 0.15
#: Letters an OCR line needs before it can count as extra text.
MIN_EXTRA_LETTERS = 3


def screen(lines: Sequence[TextBox], spec: FigureSpec) -> dict[str, Any]:
    """Compare a candidate's text with the spec's labels.

    A label counts as ``found`` when all its words occur in the OCR text,
    ``partial`` when at least half do (often a misspelling or a missing
    line), and ``missing`` otherwise. Formulas are not compared (see
    :func:`figo.ocr.words`). ``score`` is the found share, partial
    labels counting half.

    An OCR line is ``extra`` when fewer than half its words occur in any
    spec text (labels, group titles, edge labels, the title): text the
    blueprint carries that the spec does not, which the draw session would
    have to drop.
    """
    seen: dict[str, int] = {}
    for line in lines:
        for word in words(line.text):
            seen[word] = seen.get(word, 0) + 1
    labels = [(c.id, c.label) for c in spec.components] + [
        (g.id, g.label) for g in spec.groups
    ]
    found, partial, missing = [], [], []
    for item_id, label in labels:
        wanted = words(label)
        if not wanted:
            found.append(item_id)  # a pure formula: nothing to compare
            continue
        share = sum(1 for word in wanted if word in seen) / len(wanted)
        if share == 1:
            found.append(item_id)
        elif share >= 0.5:
            partial.append(item_id)
        else:
            missing.append(item_id)
    crowded = []
    for i, first in enumerate(lines):
        crowded.extend(
            [first.text, second.text]
            for second in lines[i + 1 :]
            if first.box.overlap_ratio(second.box) > CROWDED_OVERLAP
        )
    known = {word for text in spec.texts() for word in words(text)}
    extra = []
    for line in lines:
        said = words(line.text)
        # Lines of one or two letters are OCR reading a glyph or an arrowhead.
        if sum(len(w) for w in said if not w.isdigit()) < MIN_EXTRA_LETTERS:
            continue
        if sum(1 for w in said if w in known) < len(said) / 2:
            extra.append(line.text)
    total = len(labels) or 1
    return {
        "score": round((len(found) + 0.5 * len(partial)) / total, 3),
        "labels": len(labels),
        "found": found,
        "partial": partial,
        "missing": missing,
        "crowded": crowded[:10],
        "extra": extra[:10],
        "extra_lines": len(extra),
        "text_lines": len(lines),
    }


def screening_line(candidate: dict[str, Any]) -> str:
    """One line about a candidate, for the question and the report."""
    screening = candidate.get("screening") or {}
    what = f"{candidate['name']}: {candidate['model']}"
    if candidate.get("redraw_of"):
        what += f", redraw of {candidate['redraw_of']}"
    elif candidate.get("feedback"):
        what += f", edit of {candidate['parent']}"
    else:
        what += f", direction {candidate['direction'] + 1}"
    if not screening:
        return what
    text = f"{what}; labels {len(screening['found'])}/{screening['labels']} found"
    if screening["partial"]:
        text += f", {len(screening['partial'])} misspelled or partial"
    if screening["missing"]:
        text += f", missing {', '.join(screening['missing'][:4])}"
    if screening["crowded"]:
        text += f", {len(screening['crowded'])} crowded text pair(s)"
    if screening.get("extra_lines"):
        text += f", {screening['extra_lines']} line(s) not in the spec"
    return text
