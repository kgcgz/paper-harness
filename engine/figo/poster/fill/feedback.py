"""The fill loop's feedback (design §18.7): one round, and what the agent sees of it.

A round measures the fragments as they are when it starts, so the state it
records is exactly what it measured even while the agent's writes land (pi
runs one response's calls in parallel). It then lets the harness close small
gaps itself (autofit: a card's block gap, within bounds, taken back when it
does not help), judges the page, and warns about cards that oscillate.

The report names every off-band card with how much to add or cut (and about
how many lines that is), where its blank space sits, and its fragment, so the
agent can edit without reopening files. Pictures are cut on demand from the
round's full-resolution render.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from figo.poster import limits
from figo.poster.compile import compose
from figo.poster.gate import judge
from figo.poster.measure import CardFill, PosterRender, render_poster
from figo.poster.pack import PosterPack


@dataclass
class FillRound:
    index: int
    cards: list[CardFill]
    findings: list[str]
    #: Fragments composed empty for using what they may not, by card.
    rejected: dict[str, list[str]]
    #: What autofit changed (or took back), by card.
    autofit: dict[str, str] = field(default_factory=dict)
    oscillation: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.findings and not self.rejected


def run_round(run: PosterPack, renderer: Any) -> FillRound:
    fragments = run.fragments()
    measured, rejected = _measure(run, fragments, renderer)
    gaps = autofit(measured.cards)
    notes = {card: note for card, (_, note) in gaps.items()}
    if gaps:
        before = {c.id: c for c in measured.cards}
        run.set_levers({card: {"gap": gap} for card, (gap, _) in gaps.items()})
        measured, rejected = _measure(run, fragments, renderer)
        # A gap that left a blank band, or moved nothing (a card sized by its
        # content grows with it), is taken back: such a card needs content.
        undo = [
            c.id for c in measured.cards
            if c.id in gaps and (c.voids or abs(c.need_px) > abs(before[c.id].need_px) / 2)
        ]  # fmt: skip
        if undo:
            run.set_levers({card: {"gap": before[card].row_gap} for card in undo})
            for card in undo:
                notes[card] += (
                    " — taken back: it left a blank band inside the card, or had no "
                    "effect (the card grows with its content); fill it with content"
                )
            measured, rejected = _measure(run, fragments, renderer)
    findings = judge(run.page, measured.cards, run.spec(), fragments)
    history = run.record({
        "round": len(run.history()) + 1,
        "need": {c.id: round(c.need_px, 1) for c in measured.cards},
        "side": {c.id: side(c) for c in measured.cards},
        "state": run.state(fragments),
    })  # fmt: skip
    index = len(history)
    run.save_revision(
        index, fragments, measured.png, [_summary(c) for c in measured.cards]
    )
    return FillRound(
        index, measured.cards, findings, rejected, notes, oscillation(history)
    )


def _measure(
    run: PosterPack, fragments: dict[str, str], renderer: Any
) -> tuple[PosterRender, dict[str, list[str]]]:
    page, rejected = compose(run.template, fragments, run.levers(), run.figures)
    run.page.write_text(page, encoding="utf-8")
    return render_poster(renderer, run.page), rejected


def autofit(cards: list[CardFill]) -> dict[str, tuple[float, str]]:
    """The block gap that would close each card's small gap to the FULL band.

    Only within AUTOFIT_MAX_PX and the gap lever's range; a larger gap is the
    agent's to fill with content. Returns (gap, note) by card.
    """
    low, high = limits.CARD_LEVERS["gap"]
    out = {}
    for c in cards:
        inked = [b for b in c.blocks if b["bottom"] is not None]
        if not c.need_px or abs(c.need_px) > limits.AUTOFIT_MAX_PX or len(inked) < 2:
            continue
        count = len(c.blocks) - 1
        gap = round(min(high, max(low, c.row_gap + c.need_px / count)), 1)
        if abs(gap - c.row_gap) >= 0.5:
            out[c.id] = (gap, f"card '{c.id}': gap {c.row_gap:.0f} → {gap:.0f} px "
                              f"({(gap - c.row_gap) * count:+.0f} px over {count} gaps)")  # fmt: skip
    return out


def side(card: CardFill) -> int:
    """Below the FULL band (-1), in it (0), or past it (1)."""
    return {"FULL": 0, "SPARSE": -1, "EMPTY": -1}.get(card.verdict, 1)


def oscillation(history: list[dict[str, Any]]) -> list[str]:
    """Cards whose recent edits cross the FULL band or stop approaching it.

    Only rounds in which the card itself changed count: a card nobody touched
    has not failed to approach. A card back in the band needs no warning.
    """
    out = []
    for card in history[-1]["need"]:
        changed = [
            (h["need"][card], h["side"][card])
            for i, h in enumerate(history)
            if i == 0 or h["state"].get(card) != history[i - 1]["state"].get(card)
        ]
        recent = changed[-limits.OSCILLATION_WINDOW :]
        if len(recent) < 2 or recent[-1][1] == 0:
            continue
        trail = " → ".join(f"{need:+.0f} px" for need, _ in recent)
        pairs = list(pairwise(recent))
        crossings = [(a, b) for a, b in pairs if a[1] * b[1] < 0]
        # One overshoot on the way in from far is convergence, not oscillation:
        # flag a crossing that left the card farther off than before, or two.
        if len(crossings) >= 2 or any(abs(b[0]) >= abs(a[0]) for a, b in crossings):
            out.append(
                f"card '{card}' crossed the FULL band over its last edits ({trail}): "
                f"your edits move it more than the band is wide; use a lever or a "
                f"smaller edit"
            )
        elif len(recent) == limits.OSCILLATION_WINDOW and all(
            abs(b[0]) >= abs(a[0]) - 1 for a, b in pairs
        ):
            out.append(
                f"card '{card}' has not moved toward the FULL band over its last "
                f"{len(recent)} edits ({trail})"
            )
    return out


def _summary(c: CardFill) -> dict[str, Any]:
    """What a revision keeps of a card's measurement, for a person reading it."""
    return {
        "id": c.id, "verdict": c.verdict, "slack_px": round(c.slack_px, 1),
        "need_px": round(c.need_px, 1), "card": [c.card.x, c.card.y, c.card.w, c.card.h],
        "line_px": c.line_px, "row_gap": c.row_gap, "figure_fill": c.figure_fill,
        "voids": [round(gap) for _, _, gap in c.voids], "clipped": c.clipped,
        "min_font": c.min_font,
    }  # fmt: skip


def report(result: FillRound, fragments: dict[str, str]) -> str:
    lines = [
        f"# Round {result.index} of {limits.FILL_ROUNDS}",
        "GATE PASSED" if result.passed else f"gate: {len(result.findings)} findings",
    ]
    if result.autofit:
        lines += ["", "## Autofit (done by the harness)"]
        lines += [f"- {note}" for note in result.autofit.values()]
    for card, errors in result.rejected.items():
        lines += ["", f"## cards/{card}.html was rejected (composed empty)"]
        lines += [f"- {e}" for e in errors]
    if result.findings:
        lines += ["", "## Findings", *(f"- {f}" for f in result.findings)]
    if result.oscillation:
        lines += ["", "## Oscillation", *(f"- {o}" for o in result.oscillation)]
    lines += ["", "## Cards"]
    for c in result.cards:
        state = f"{c.verdict}, {c.slack_px:.0f} px blank"
        if not needs_attention(c):
            lines.append(f"- {c.id}: {state}")
            continue
        need = c.need_px
        lines += [
            "",
            f"### {c.id}: {state}, {'add' if need > 0 else 'cut'} {abs(need):.0f} px "
            f"(≈ {abs(need) / c.line_px:.1f} lines of {c.line_px:.0f} px; FULL leaves "
            f"≤ {c.full_slack_px:.0f} px; gap {c.row_gap:.0f} px)",
        ]
        if last := c.last_block:
            lines.append(
                f"{c.padding.y2 - last['bottom']:.0f} px between the bottom of "
                f'<{last["element"]}> "{last["text"]}" and the card\'s bottom padding'
            )
        if text := fragments.get(c.id, "").strip():
            lines += [f"cards/{c.id}.html:", "```html", text, "```"]
    return "\n".join(lines)


def needs_attention(card: CardFill) -> bool:
    """Off the FULL band, or hiding or spreading content: shown with its picture."""
    return card.verdict != "FULL" or bool(card.clipped) or bool(card.voids)


def poster_view(png: bytes) -> bytes:
    """The whole poster, its long edge at FULL_VIEW_LONG_EDGE px."""
    image = _open(png)
    scale = min(1.0, limits.FULL_VIEW_LONG_EDGE / max(image.size))
    return _png(image.resize((round(image.width * scale), round(image.height * scale))))


def card_view(
    png: bytes, card: CardFill, width: int | None = limits.CARD_VIEW_WIDTH
) -> bytes:
    """One card, at most ``width`` px wide (full resolution with ``None``)."""
    box = tuple(
        round(v) for v in (card.card.x, card.card.y, card.card.x2, card.card.y2)
    )
    crop = _open(png).crop(box)
    if width and crop.width > width:
        crop = crop.resize((width, round(crop.height * width / crop.width)))
    return _png(crop)


def region_view(png: bytes, target: str) -> bytes:
    """A box ``x,y,w,h`` of the canvas at full resolution.

    Raises:
        ValueError: If ``target`` is not four integers.
    """
    if not re.fullmatch(r"\d+,\d+,\d+,\d+", target):
        raise ValueError(f"not a box x,y,w,h: {target}")
    x, y, w, h = (int(v) for v in target.split(","))
    return _png(_open(png).crop((x, y, x + w, y + h)))


def _open(png: bytes) -> Any:
    from PIL import Image

    return Image.open(io.BytesIO(png)).convert("RGB")


def _png(image: Any) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
