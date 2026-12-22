"""The brief session's prompts: settle the poster with the user, then its spec."""

from __future__ import annotations

import json

from figo.poster.brief.toolkit import CANVAS_QUESTION, METHOD_QUESTION, skills
from figo.poster.pack import PosterPack
from figo.poster.spec import SECTIONS
from figo.prompt.render import Numbered, format_prompt
from figo.skills import catalog

SPEC_EXAMPLE = {
    "orientation": "portrait",
    "sections": [
        {
            "id": "key-result",
            "claims": [
                {
                    "id": "real-ls",
                    "text": "Fastest on all five least-squares data sets.",
                    "numbers": ["78.8", "541"],
                }
            ],
            "figures": ["fig3.png"],
        }
    ],
}


def prompts(pack: PosterPack, *, may_ask: bool) -> tuple[str, str]:
    """The brief session's system prompt and first message."""
    figures = sorted(p.name for p in pack.figures.glob("*.png"))
    figo_figures = [name for name in figures if name.startswith("figo-")]
    variables = {
        "pack": pack.root,
        "sections": "; ".join(f"`{k}`: {v}" for k, v in SECTIONS.items()),
        "example": json.dumps(SPEC_EXAMPLE, indent=1),
        "figures": ", ".join(figures) or "none",
        "canvas": CANVAS_QUESTION,
        "method": METHOD_QUESTION,
    }
    steps = [
        "Read the `poster-brief` skill.",
        "Read the paper (`paper_outline`, `read_paper`) and look at each figure in "
        "`figures/` with `read`; `figures/index.json` says what each one is.",
    ]
    if may_ask:
        steps += [
            "Write `notes/questions.json` and ask with `ask_user`, one call per "
            "question: `{{canvas}}` (portrait A0 or landscape) always"
            + (
                ", and `{{method}}` (which figure the Method band shows: a paper figure "
                "or one of the figo method figures)"
                if figo_figures
                else ""
            )
            + "; then only what the paper cannot answer.",
            "Summarize what the poster will say in `notes/brief.md` (with "
            "`## Assumptions`) and call `confirm_brief` until the user confirms.",
        ]
    steps += [
        "Write `poster_spec.json` and `header.json`, call `submit_spec`, and fix "
        "what it reports until it is accepted.",
        "Call `finish`.",
    ]
    system = {
        "Role": """
            You plan an academic poster of one paper with its author. You decide what
            each card says and which figure goes where; the layout and look are chosen
            later from templates, and another session writes the cards' text.
        """,
        "Files": [
            "Working directory: `{{pack}}`.",
            "`extracted/` (read-only): the paper as `paper.md` and `sections.json`.",
            "`figures/` (read-only): the paper's figures ({{figures}}); `figo-*.png` are "
            "method figures figo drew for this paper.",
            "You write `notes/`, `poster_spec.json`, and `header.json`; both of the "
            "last two are frozen once accepted.",
        ],
        "The spec": [
            "`poster_spec.json`: `orientation` and one section per card of a layout. "
            "Cards: {{sections}}. Every layout has all seven but the landscape "
            "`3col`, which has no `ablation-study`.",
            "Each section: `claims` (id, text, and `numbers` the card must show, "
            "copied exactly as `paper.md` prints them) and `figures` (file names in "
            "`figures/`, each placed once). Example:\n{{example}}",
            "`header.json`: title, authors, affiliations, contact, venue, year, "
            "venue_link, paper_url, code_url, project_url, logos (files in "
            "`figures/`), method_figure (the Method band's figure, a file in "
            "`figures/`, not also placed in a section), method_caption. Leave a "
            "field empty rather than guess a link.",
            "Every claim and number comes from the paper. Word counts are set later "
            "from the chosen template; do not write them.",
        ],
        "Workflow": Numbered(steps),
        "Output discipline": [
            "Before each tool call, state in one sentence what you observed and what "
            "you will do.",
            "End with `finish(status, summary)` and stop talking after it.",
        ],
    }
    user = {"Task": "Plan the poster in `{{pack}}`: settle it, then submit its spec."}
    return (
        "\n\n".join([format_prompt(system, variables=variables), catalog(skills())]),
        format_prompt(user, variables=variables),
    )
