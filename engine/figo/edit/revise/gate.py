"""The gate of one edited image, held to its confirmed plan (``docs/edit.md``).

Two rule checks, then the judge:

- **shift**: the model redrew the figure where it was. A small move is
  corrected before pasting back (:func:`figo.edit.revise.paste.align`); only a move
  past :data:`MAX_SHIFT` of the image's long side fails, since the model then
  redrew something else than this figure. Nothing outside the regions is
  checked: pasting back takes only the regions, so it cannot change.
- **text**, per change: the texts it keeps are still in its region, the texts
  it writes are there, and no other line of the region is lost unless the
  change's edit names it.
- **judge**: a fresh session of pi's model sees before and after with the
  regions marked and says, change by change, whether it was done.

The judge is the one check a model makes: whether an edit "did what was
planned" has no rule. It runs only when the rules pass, so it can never
excuse a rule's failure. Every finding names the change and the amount.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from figo.edit.revise import paste
from figo.edit.revise.plan import Change, Plan
from figo.ocr import TextBox, read_text, words
from figo.planner.base import Consult

#: How far, as a share of the image's long side, the model may have moved the
#: figure: a move up to it is corrected, past it the edit fails.
MAX_SHIFT = 0.02


@dataclass(frozen=True)
class Finding:
    """One reason an edited image is not offered as passing."""

    check: str
    message: str


def gate(
    consult: Consult, plan: Plan, before: Any, after: Any, shift: tuple[float, float]
) -> list[Finding]:
    """The findings on one pasted edit: the rules, then the judge if they pass.

    ``before`` is the version's image, ``after`` the edit pasted into it, and
    ``shift`` how far the model had moved the figure (:func:`paste.shift`).
    """
    findings = shift_findings(*shift, before.size)
    for change in plan.changes:
        findings += text_findings(
            change,
            read_text(paste.crop(before, change.box)),
            read_text(paste.crop(after, change.box)),
        )
    if findings:
        return findings
    marked = [
        paste.marked(image, plan.regions, plan.labels) for image in (before, after)
    ]
    try:
        return judge(consult, plan, *marked)
    except Exception as exc:  # the bridge or the answer; either fails closed
        return [Finding("judge", f"the judge gave no verdict: {exc}")]


def shift_findings(dx: float, dy: float, size: tuple[int, int]) -> list[Finding]:
    limit = MAX_SHIFT * max(size)
    if max(abs(dx), abs(dy)) <= limit:
        return []
    # Rounded first, and + 0.0 turns a -0.0 into 0.0, so the sign means something.
    dx, dy = round(dx, 1) + 0.0, round(dy, 1) + 0.0
    return [
        Finding(
            "shift",
            f"the image model moved the figure by ({dx:+.1f}, {dy:+.1f}) px; "
            f"at most {limit:.0f} px ({MAX_SHIFT:.0%} of its long side) is corrected",
        )
    ]


def text_findings(
    change: Change, before: Sequence[TextBox], after: Sequence[TextBox]
) -> list[Finding]:
    """What one change lost or failed to write, from its region's text before and after."""
    found = {w for line in after for w in words(line.text)}
    named = set(words(change.edit)) | {w for t in change.new_text for w in words(t)}
    findings = []
    lost = [t for t in change.keep if not set(words(t)) <= found]
    for line in before:
        own = set(words(line.text))
        # A line the edit names may change; any other line must survive.
        if own and not own & named and not own <= found and line.text not in lost:
            lost.append(line.text)
    findings += [Finding("text", f"{change.id}: the text '{t}' is gone") for t in lost]
    findings += [
        Finding("text", f"{change.id}: the text '{t}' was not written")
        for t in change.new_text
        if words(t) and not set(words(t)) <= found
    ]
    # Check that kept text did not move significantly. 5% of the region height
    # is generous for small repaint jitter but catches a label pushed to a new place.
    region_h = change.box.h if change.box.h > 0 else 1
    for line in before:
        if not any(set(words(k)) <= set(words(line.text)) for k in change.keep):
            continue
        after_match = next(
            (a for a in after if set(words(line.text)) <= set(words(a.text))),
            None,
        )
        if after_match is None:
            continue  # already caught by the lost-text check above
        dy = abs(after_match.box.cy - line.box.cy) / region_h
        if dy > 0.05:
            findings.append(
                Finding(
                    "text",
                    f"{change.id}: the text '{line.text}' moved by "
                    f"{dy:.0%} of the region height",
                )
            )
    return findings


JUDGE_PROMPT = """\
You check one edit of a figure. `before.png` is the figure before the edit,
`after.png` after it; the red boxes, numbered, mark the only regions the edit
could change. The edit was planned change by change:

{changes}

For each change, was it done inside its box, keeping what it should keep
there (text, shapes, arrows, the figure's style)? Answer with one JSON object
and nothing else, e.g.
{{"changes": [{{"id": "c1", "done": true, "problem": ""}},
             {{"id": "c2", "done": false, "problem": "The flame icon is outside the Encoder box."}}]}}
Each problem is one sentence that names the element and what is wrong.
"""


def judge(consult: Consult, plan: Plan, before: bytes, after: bytes) -> list[Finding]:
    """The judge's findings on one edit, one per change not done.

    ``before`` and ``after`` are PNGs with the regions marked and numbered.

    Raises:
        ValueError: If the answer holds no verdict.
    """
    listed = "\n".join(f"{c.id}. {c.target}: {c.edit}" for c in plan.changes)
    answer = consult(
        JUDGE_PROMPT.format(changes=listed), {"before.png": before, "after.png": after}
    )
    verdicts = parse_verdicts(answer)
    findings = []
    for change in plan.changes:
        done, problem = verdicts.get(change.id, (False, "the judge did not answer it"))
        if not done:
            findings.append(Finding("judge", f"{change.id}: {problem or 'not done'}"))
    return findings


def parse_verdicts(text: str) -> dict[str, tuple[bool, str]]:
    """``{id: (done, problem)}`` from the judge's answer: its last JSON object
    with a ``changes`` list.

    Raises:
        ValueError: If the answer holds no such object.
    """
    decoder = json.JSONDecoder()
    for start in reversed([i for i, char in enumerate(text) if char == "{"]):
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("changes"), list):
            return {
                str(item.get("id")): (
                    item.get("done") is True,
                    str(item.get("problem") or "").strip(),
                )
                for item in value["changes"]
                if isinstance(item, dict)
            }
    raise ValueError(f"the judge's answer holds no verdict: {text[:200]!r}")
