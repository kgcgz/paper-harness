"""The poster page from the frozen template, the agent's fragments, and the levers.

Pure: text in, text out. The template marks each card's body with a
``{{CARD:<id>}}`` slot; a fragment fills it, wrapped in a ``display: contents``
element so the card's own layout sees the fragment's blocks directly. A
fragment may use text, list, table, and figure tags, the template's classes,
and the run's figures; one that uses anything else is composed empty and its
errors are returned.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

SLOT_RE = re.compile(r"\{\{CARD:([\w-]+)\}\}")
# No scripts, styles, or links: the look belongs to the frozen template.
ALLOWED_TAGS = frozenset({
    "p", "ul", "ol", "li", "b", "strong", "i", "em", "sup", "sub", "br", "span",
    "div", "table", "thead", "tbody", "tr", "th", "td", "figure", "img",
    "figcaption", "code",
})  # fmt: skip
# data-spec-id marks the element that makes one of the spec's claims.
ALLOWED_ATTRS = frozenset({"class", "src", "alt", "colspan", "rowspan", "data-spec-id"})

# {card id: {lever: value}}, and the poster-wide levers under POSTER.
Levers = dict[str, dict[str, float]]
POSTER = "poster"


def card_ids(template: str) -> list[str]:
    return SLOT_RE.findall(template)


def template_classes(template: str) -> set[str]:
    """Every class name the template's CSS mentions."""
    styles = " ".join(re.findall(r"<style[^>]*>(.*?)</style>", template, re.DOTALL))
    return set(re.findall(r"\.([A-Za-z_][\w-]*)", styles))


def compose(
    template: str, fragments: dict[str, str], levers: Levers, figures: Path
) -> tuple[str, dict[str, list[str]]]:
    """The page, and each rejected fragment's errors.

    Args:
        figures: The run's figures folder; a fragment's images must be in it.
    """
    classes = template_classes(template)
    errors: dict[str, list[str]] = {}
    bodies: dict[str, str] = {}
    for card in card_ids(template):
        text = fragments.get(card, "")
        if problems := fragment_errors(text, classes, figures):
            errors[card] = problems
            text = ""
        scale = levers.get(card, {}).get("figure_scale")
        if scale is not None:
            # The template's own figure fitting reads this attribute.
            text = text.replace("<img ", f'<img data-fill-scale="{scale}" ')
        bodies[card] = f'<div class="figo-body">{text}</div>'
    page = SLOT_RE.sub(lambda m: bodies[m.group(1)], template)
    page = page.replace("</head>", f"<style>{lever_css(levers)}</style>\n</head>", 1)
    return page, errors


def lever_css(levers: Levers) -> str:
    rules = [".figo-body { display: contents; }"]
    scale = levers.get(POSTER, {}).get("font_scale")
    if scale is not None:
        # Set on the wrapper: display:contents still passes font-size down.
        rules.append(f".figo-body {{ font-size: {scale}em; }}")
    for card, values in levers.items():
        if card != POSTER and "gap" in values:
            rules.append(
                f'[data-section="{card}"] {{ row-gap: {values["gap"]:.1f}px !important; }}'
            )
    return "\n".join(rules)


def fragment_errors(text: str, classes: set[str], figures: Path) -> list[str]:
    """What the fragment uses that it may not, sorted; empty when it is fine."""
    parser = _Fragment(classes, figures)
    parser.feed(text)
    parser.close()
    return sorted(set(parser.errors))


class _Fragment(HTMLParser):
    def __init__(self, classes: set[str], figures: Path) -> None:
        super().__init__(convert_charrefs=True)
        self.classes = classes
        self.figures = figures
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in ALLOWED_TAGS:
            self.errors.append(f"<{tag}> is not allowed")
        for name, value in attrs:
            value = value or ""
            if name not in ALLOWED_ATTRS:
                self.errors.append(f'<{tag} {name}="..."> is not allowed')
            elif name == "class":
                unknown = [c for c in value.split() if c not in self.classes]
                if unknown:
                    self.errors.append(
                        f"class {', '.join(unknown)} is not in the template's CSS"
                    )
            elif name == "src" and (
                not value.startswith("figures/")
                or not (self.figures.parent / value).is_file()
            ):
                self.errors.append(f"image '{value}' is not one of figures/")
