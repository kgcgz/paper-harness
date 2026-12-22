"""The fill session's prompts: the page, the cards, and the gate."""

from __future__ import annotations

import re
from typing import Any

from figo.poster import limits
from figo.poster.compile import ALLOWED_TAGS, template_classes
from figo.poster.fill.toolkit import skills
from figo.poster.pack import PosterPack
from figo.prompt.render import Numbered, format_prompt
from figo.skills import catalog

# Template classes that are chrome or state, not something a fragment uses.
_INTERNAL_CLASS = re.compile(r"(figo|dbg|debug|listen|pv\d|is-|has-)")


def prompts(run: PosterPack) -> tuple[str, str]:
    """The fill session's system prompt and first message."""
    classes = sorted(
        c for c in template_classes(run.template) if not _INTERNAL_CLASS.match(c)
    )
    look = _look(run)
    variables = {
        "run": run.root, "cards": ", ".join(run.cards), "rounds": limits.FILL_ROUNDS,
        "classes": ", ".join(classes), "tags": ", ".join(sorted(ALLOWED_TAGS)),
        "figures": ", ".join(sorted(p.name for p in run.figures.glob("*.png"))),
        "look": look["text"], "direction": look["direction"],
        "count": look["count"], "reference": look["reference"],
    }  # fmt: skip
    system = {
        "Role": """
            You fill an academic poster with the paper's content. The layout, the look,
            and what each card must say are settled; you write each card's text so every
            card is filled to its bottom, nothing overflows, and every agreed claim is
            made in the paper's own numbers.
        """,
        "Run": [
            "Working directory: `{{run}}`.",
            "`paper.md` (read-only): the paper's text. Every statement on a card comes "
            "from it; to grow a card, take more from it, never write what it does not say.",
            "`poster_spec.json` (read-only): each card's claims (with the numbers they "
            "must show), figures, word range, and bullet limit. Read it first.",
            "`cards/<id>.html`: one HTML fragment per card ({{cards}}); the only files "
            "you write. Tags: {{tags}}. Attributes: class (from the template's CSS: "
            "{{classes}}), src and alt on images (`figures/` only: {{figures}}), colspan, "
            "rowspan, data-spec-id. No style attributes, scripts, or links.",
            'Mark the element that makes each claim with `data-spec-id="<claim id>"`.',
            "The template, the levers file, and `revisions/` are the harness's.",
        ],
        "Look": [
            "The look was induced from {{count}} real posters of the `{{direction}}` "
            "layout and the template already carries it: {{look}} Write to it — how "
            "much each card says, what leads a bullet — but change no style, and take "
            "no words, figures, or findings from a poster.",
            "Reference poster: `{{reference}}`; `read` it when a choice of text is "
            "unclear."
            if look["reference"]
            else "The look was induced from {{count}} real posters of the `{{direction}}` "
            "layout and the template already carries it: {{look}} Write to it, but "
            "change no style.",
        ]
        if look["text"]
        else None,
        "Feedback": [
            "After every write to a card, the harness composes the poster, measures it in "
            "the browser, and answers with a report: each card FULL or how many px of "
            "content to add or cut (and about how many lines that is), where its blank "
            "space sits, the spec's findings, and whether a card is oscillating. Small "
            "gaps it closes itself (autofit) and says so.",
            "Cards in one row share its height, and rows share the page: filling one "
            "card moves the others. Edit every off-band card in each pass.",
            "`view` shows a card or the whole poster; `render` measures again; "
            "`set_lever` adjusts continuously when a text edit would overshoot: a card's "
            "gap or figure_scale, or the poster's font_scale (one text size for every "
            "card); `restore_revision` goes back.",
        ],
        "The gate": [
            "Done when every card is FULL (no overflow, no hidden text, little blank at "
            "its bottom, no blank band inside), every claim, number, and figure of the "
            "spec is on its card, word counts and bullets are within the spec, and no "
            "text is too small.",
            "Once the gate passes, a reviewer reads the cards against `paper.md` and lists "
            "statements the paper does not support; rewrite them and stop again.",
            "`finish`, and ending your turn, are refused while findings remain, up to "
            "five times; after {{rounds}} measurements the poster goes to the user as it "
            "is, with its findings.",
        ],
        "Workflow": Numbered(
            [
                "Read `poster_spec.json` and the `poster-fill` and `poster-writing` skills.",
                "Call `render(whole_poster=True)` to see where you start.",
                "Write every card that needs it, then read the report; repeat.",
                "Call `finish` when the gate passes.",
            ]
        ),
        "Output discipline": [
            "Before each tool call, state in one sentence what you observed and what you "
            "will do.",
            "Write a card whole with `write`; keep claims faithful to the paper.",
            "End with `finish(status, summary)` and stop talking after it.",
        ],
    }
    user = {"Task": "Fill the poster in `{{run}}` until the gate passes."}
    return (
        "\n\n".join([format_prompt(system, variables=variables), catalog(skills())]),
        format_prompt(user, variables=variables),
    )


def _look(run: PosterPack) -> dict[str, Any]:
    """The chosen direction's induced look, for the prompt; empty without one."""
    from figo.poster.style.contract import load_style
    from figo.poster.style.parts import look

    records = load_style(run)
    direction = (run.meta.get("template") or {}).get("direction")
    record = next((r for r in records if r["direction"] == direction), None)
    if record is None:
        return {"text": "", "direction": "", "count": 0, "reference": None}
    return {
        "text": look(records, direction),
        "direction": direction,
        "count": len(record["ids"]),
        "reference": record.get("reference"),
    }
