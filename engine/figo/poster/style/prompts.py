"""The poster style session's prompts: a set per direction, and the look they share."""

from __future__ import annotations

from figo.library.taxonomy import TOPICS
from figo.poster import templates
from figo.poster.pack import PosterPack
from figo.poster.spec import PosterSpec
from figo.poster.style.contract import (
    CHROME,
    DENSITIES,
    DIRECTIONS,
    TITLEBAR_LOOKS,
)
from figo.poster.style.toolkit import skills
from figo.prompt.render import Numbered, format_prompt
from figo.skills import catalog


def prompts(
    pack: PosterPack, spec: PosterSpec, offered: tuple[str, ...]
) -> tuple[str, str]:
    """The style session's system prompt and first message."""
    orientations = DIRECTIONS[spec.orientation or "portrait"]
    variables = {
        "pack": pack.root,
        "orientation": spec.orientation,
        "directions": ", ".join(f"`{d}`" for d in orientations),
        "offered": ", ".join(f"`{d}`" for d in offered) or "none",
        "chrome": "; ".join(f"`{k}`: {v}" for k, v in CHROME.items()),
        "titlebars": "; ".join(f"`{k}`: {v}" for k, v in TITLEBAR_LOOKS.items()),
        "densities": "; ".join(f"`{k}`: {v}" for k, v in DENSITIES.items()),
        "themes": "; ".join(
            f"`{name}` ({accent})" for name, (accent, _) in templates.THEMES.items()
        ),
        "styles": ", ".join(f"`{s}`" for s in templates.STYLES),
        "topics": "; ".join(f"`{k}`: {v}" for k, v in TOPICS.items()),
        "spec": _spec_text(pack, spec),
    }
    system = {
        "Role": """
            You choose the look of an academic poster from a library of real
            conference posters, before its layout is picked. For each layout
            direction you keep a set of posters of that layout and read the look
            they share; the template step then offers only the parts that carry it.
        """,
        "The library": [
            "`find_posters(query, layout, topic)` searches other papers' conference "
            "posters and returns a numbered contact sheet; `view_poster(id)` opens "
            "one full size with its analysis; `compare_posters(ids)` shows several "
            "side by side. The paper being drawn is never in the results.",
            "The poster's orientation is `{{orientation}}`; its directions are "
            "{{directions}}. The library has enough posters for: {{offered}}. Keep "
            "one set per offered direction.",
            "Topics: {{topics}}.",
        ],
        "The set": [
            "One set is 2 to 8 posters of one layout (usually 5), from the "
            "shortlist after looking at them. A trait fewer than half of the set "
            "show is refused: one poster's quirk is not a shared look.",
            "When a direction has too few posters, the set may mix layouts of the "
            "same orientation, and the look has to say so.",
        ],
        "The look": [
            "`induce_style` takes, per direction, the set's ids and a contract in "
            "these parts' vocabulary; the template step can only choose among the "
            "parts figo has, so a contract in other words is useless.",
            "Chrome: {{chrome}}.",
            "Titlebar: {{titlebars}}.",
            "Text density: {{densities}}.",
            "Palette: one to six swatches, each a hex and what it marks, with the "
            "posters that use it. The theme closest to the swatches is offered: "
            "{{themes}}. The template styles are {{styles}}.",
            "`figures`: one sentence on where the method figure and its caption sit, "
            "and what runs along the bottom.",
            "Every swatch and choice names the posters of the set that show it. Take "
            "the look only: never a poster's words, findings, or figures.",
        ],
        "The poster": ["Task, orientation, and claims:\n{{spec}}"],
        "Workflow": Numbered(
            [
                "Read the `poster-style` skill.",
                "For each offered direction, `find_posters` with that layout and a "
                "query about this paper, look at the contact sheet, and "
                "`compare_posters` the best few.",
                "Call `induce_style` once with every direction's set and look; fix "
                "what it reports until accepted.",
                "Call `finish`.",
            ]
        ),
        "Output discipline": [
            "Before each tool call, state in one sentence what you observed and what "
            "you will do.",
            "End with `finish(status, summary)` and stop talking after it.",
        ],
    }
    user = {"Task": "Choose the look for the poster in `{{pack}}`, per direction."}
    return (
        "\n\n".join([format_prompt(system, variables=variables), catalog(skills())]),
        format_prompt(user, variables=variables),
    )


def _spec_text(pack: PosterPack, spec: PosterSpec) -> str:
    """The spec, short: what the poster is about, for the searches."""
    lines = [f"Title: {pack.paper().title}", f"Orientation: {spec.orientation}"]
    for section in spec.sections:
        claims = "; ".join(claim.text for claim in section.claims)
        lines.append(f"- {section.id}: {claims}")
    return "\n".join(lines)
