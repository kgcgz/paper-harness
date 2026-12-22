"""The poster template parts, and the page they compose (design §18.3 step 5).

A page is four parts, composed once when a run is created and frozen there:

    layouts/<orientation>/<layout>.html    the grid, the card slots, the measure hooks
    styles/<style>.css                     the cards' chrome: border, fill, heading rule
    titlebars/<orientation>/<titlebar>.html the header, with its placeholders
    a theme from THEMES                    the accent its :root block names

A landscape page also takes a scan block (``scan/``); a portrait page carries
its QR tiles in the titlebar instead. Editing a part never changes a run: the
composed page lives in the run's ``template.html``.

The parts come from Reel's paper2poster (github.com/microsoft/ResearchStudio,
MIT) with
figo's changes; ``templates/README.md`` lists them. This module is the one place
that knows which parts exist and how they fit together.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from figo.poster import limits
from figo.poster.compile import SLOT_RE
from figo.poster.limits import FIGURE_MIN_FILL

PARTS = Path(__file__).resolve().parent / "templates"

#: Orientations, by the part folders they read and the pages they print.
ORIENTATIONS = ("portrait", "landscape")

#: Layout parts: the orientation they belong to and the grid they draw. The
#: portrait ``full`` is Reel's Method hero band; the landscape ``3col`` holds
#: figures in wide columns and carries no scan block.
LAYOUTS = {
    "portrait-full": "portrait",
    "portrait-half": "portrait",
    "landscape-full": "landscape",
    "landscape-half": "landscape",
    "landscape-3col": "landscape",
}

#: Card styles. ``underline`` and ``double-rule`` draw horizontal rules that
#: read as section dividers in the portrait's narrow columns, so portrait leaves
#: them out (Reel's PORTRAIT_EXCLUDED_STYLES).
STYLES = (
    "double-rule",
    "elevated",
    "framed",
    "left-bar",
    "legend-frame",
    "neo-brutal",
    "simple",
    "solid",
    "tag",
    "tinted",
    "underline",
)
PORTRAIT_EXCLUDED_STYLES = ("double-rule", "underline")

TITLEBARS = {
    "portrait": ("pv1", "pv2", "pv3", "pv4", "pv5", "pv6", "pv7"),
    "landscape": ("v1", "v2", "v3", "v4", "v5", "v6", "v7"),
}
#: Titlebars that carry no institution names or logos: the only ones a poster
#: without logos may use, so no logo zone is left blank.
UNBRANDED_TITLEBARS = ("v6", "v7", "pv6", "pv7")

#: Scan blocks (landscape only): the QR tiles and their caption. ``3col`` has no
#: room for one.
SCANS = ("aside", "banner", "chips", "contact", "directory", "hero", "twin")

#: The accent each theme names, and its pale tint. Neutrals (text, muted, paper)
#: stay the layout's; the callout red stays for every theme, so "this is the
#: number" reads the same on all of them. Every accent is dark enough that white
#: titlebar text keeps 4.5:1 contrast (Reel's apply_theme.py).
THEMES = {
    "blue": ("#1d3a87", "#e8edf7"),
    "burgundy": ("#8f2437", "#f6e7ea"),
    "green": ("#2d5f3e", "#e6f0ea"),
    "mono": ("#34373b", "#eeeff1"),
    "plum": ("#7d2860", "#f4e6ef"),
    "purple": ("#4b2e83", "#ece7f4"),
    "rust": ("#a2521c", "#f6ece1"),
    "slate": ("#33415e", "#e9ecf3"),
    "teal": ("#0f6070", "#e2eff1"),
}

#: The parts a layout must carry exactly once; the composer fills them.
_HOOKS = ("{{STYLE_CSS}}", "{{HEADER}}", "{{SCAN_SECTION}}")
_ACCENT = re.compile(r"(--accent:\s*)#[0-9a-fA-F]{3,6}")
_ACCENT_SOFT = re.compile(r"(--accent-soft:\s*)#[0-9a-fA-F]{3,6}")


def orientation_of(layout: str) -> str:
    try:
        return LAYOUTS[layout]
    except KeyError:
        raise ValueError(
            f"no layout '{layout}'; layouts: {', '.join(LAYOUTS)}"
        ) from None


def styles(orientation: str) -> tuple[str, ...]:
    """The styles an orientation may use."""
    if orientation == "portrait":
        return tuple(s for s in STYLES if s not in PORTRAIT_EXCLUDED_STYLES)
    return STYLES


def page(
    *,
    layout: str,
    style: str,
    titlebar: str,
    theme: str,
    scan: str | None = None,
) -> str:
    """The page these parts make, ready for :meth:`PosterPack.lay_out` to fill in.

    Raises:
        ValueError: If a part does not exist, belongs to the other orientation,
            or the argument is not one of the parts (a scan block on a portrait
            page included).
    """
    orientation = orientation_of(layout)
    if style not in styles(orientation):
        raise ValueError(
            f"no style '{style}' for {orientation}; styles: "
            f"{', '.join(styles(orientation))}"
        )
    if titlebar not in TITLEBARS[orientation]:
        raise ValueError(
            f"no titlebar '{titlebar}' for {orientation}; titlebars: "
            f"{', '.join(TITLEBARS[orientation])}"
        )
    if theme not in THEMES:
        raise ValueError(f"no theme '{theme}'; themes: {', '.join(THEMES)}")
    if orientation == "portrait":
        if scan is not None:
            raise ValueError(
                "a portrait page has no scan block; its QR tiles are the titlebar's"
            )
    elif scan is not None and scan not in SCANS:
        raise ValueError(f"no scan block '{scan}'; blocks: {', '.join(SCANS)}")

    page = _layout_text(layout)
    pieces = {
        "{{STYLE_CSS}}": _read(PARTS / "styles" / f"{style}.css"),
        "{{HEADER}}": _read(PARTS / "titlebars" / orientation / f"{titlebar}.html"),
    }
    if scan is not None:
        pieces["{{SCAN_SECTION}}"] = _read(PARTS / "scan" / f"{scan}.html")
    for hook in _HOOKS:
        if hook not in page:
            continue
        if hook not in pieces:
            raise ValueError(
                f"layout {layout} needs {hook}, which this page does not pass"
            )
        if page.count(hook) != 1:
            raise ValueError(f"layout {layout} carries {hook} {page.count(hook)} times")
        page = page.replace(hook, pieces[hook], 1)
    for hook in _HOOKS:
        if hook in page:
            raise ValueError(f"layout {layout} still carries {hook} after composition")
    page = page.replace("{{FIG_MIN_RATIO}}", f"{FIGURE_MIN_FILL:g}")
    accent, accent_soft = THEMES[theme]
    page = _ACCENT_SOFT.sub(rf"\g<1>{accent_soft}", page, count=1)
    return _ACCENT.sub(rf"\g<1>{accent}", page, count=1)


def cards(layout: str) -> list[str]:
    """The card ids a layout has a slot for, in page order."""
    return SLOT_RE.findall(_layout_text(layout))


@dataclass(frozen=True)
class Parts:
    """One combination of parts: what :func:`page` composes.

    ``direction`` is the library layout whose induced look the combination
    follows, when there is one; ``note`` says why a preferred part fell back.
    Neither reaches the page.
    """

    layout: str
    style: str
    titlebar: str
    theme: str
    scan: str | None = None
    direction: str | None = None
    note: str = ""

    def page(self) -> str:
        return page(
            layout=self.layout,
            style=self.style,
            titlebar=self.titlebar,
            theme=self.theme,
            scan=self.scan,
        )

    def label(self) -> str:
        scan = f" · scan {self.scan}" if self.scan else ""
        look = f" · look {self.direction}" if self.direction else ""
        note = f" · {self.note}" if self.note else ""
        return (
            f"{self.layout} · {self.style} · {self.titlebar} · {self.theme}"
            f"{scan}{look}{note}"
        )


def candidates(
    orientation: str,
    sections: set[str],
    *,
    wide_method: bool,
    logos: bool,
    seed: int,
    count: int = 4,
    prefer: dict[str, dict[str, Any]] | None = None,
) -> list[Parts]:
    """``count`` different combinations a poster with these sections can use.

    A layout qualifies when it has a card for exactly the spec's sections. The
    portrait ``full`` puts the Method figure in a full-width band, so it needs a
    wide one (aspect at least WIDE_METHOD_ASPECT); a poster without logos takes
    only the titlebars without a logo zone. Layouts are spread over the set
    first; style, titlebar, theme, and scan block are drawn from ``seed``, so a
    round's set is the same on every run and the next round's differs.

    Args:
        prefer: Per template layout, the parts an induced look prefers:
            ``direction``, ``styles``, ``themes``, ``titlebars``
            (:func:`figo.poster.style.parts.preferences`). A list that is empty
            or matches nothing falls back to every part, and ``note`` says so.

    Raises:
        ValueError: If no layout of the orientation fits the sections.
    """
    layouts = [
        name for name, o in LAYOUTS.items()
        if o == orientation and set(cards(name)) == sections
        and (wide_method or name != "portrait-full")
    ]  # fmt: skip
    if not layouts:
        raise ValueError(
            f"no {orientation} layout has exactly the cards {', '.join(sorted(sections))}"
        )
    titlebars = [t for t in TITLEBARS[orientation] if logos or t in UNBRANDED_TITLEBARS]
    rng = random.Random(seed)
    out: list[Parts] = []
    # A layout may follow more than one induced look (``half``: columns or
    # rows); cycle through them so each is offered.
    seen: dict[str, int] = {}
    # An induced look can leave fewer distinct combinations than ``count``:
    # stop trying rather than spin, and show the ones there are.
    for _ in range(count * 50):
        if len(out) >= count:
            break
        layout = layouts[len(out) % len(layouts)]
        scan = None
        if orientation == "landscape" and "{{SCAN_SECTION}}" in _layout_text(layout):
            scan = rng.choice(SCANS)
        options = ((prefer or {}).get(layout) or {}).get("options") or [{}]
        wanted = options[seen.get(layout, 0) % len(options)]
        seen[layout] = seen.get(layout, 0) + 1
        style_pool = [s for s in wanted.get("styles", []) if s in styles(orientation)]
        theme_pool = [t for t in wanted.get("themes", []) if t in THEMES]
        titlebar_pool = [t for t in wanted.get("titlebars", []) if t in titlebars]
        note = ""
        if wanted and not (style_pool and theme_pool and titlebar_pool):
            note = "no library match"
        parts = Parts(
            layout=layout,
            style=rng.choice(style_pool or styles(orientation)),
            titlebar=rng.choice(titlebar_pool or titlebars),
            theme=rng.choice(theme_pool or sorted(THEMES)),
            scan=scan,
            direction=wanted.get("direction"),
            note=note,
        )
        if parts not in out:
            out.append(parts)
    return out


def capacity(card_w: float, free_h: float, line_px: float) -> tuple[int, int]:
    """The word range a card's text area holds (design §18.8): its width by the
    height left after the heading and figure, in words of the card's body text.

    Args:
        card_w: The card's padding box width, CSS px.
        free_h: Its height left for text, CSS px.
        line_px: One line of its body text, CSS px.
    """
    words = max(0.0, card_w * free_h) / (limits.WORD_AREA_LINES2 * line_px**2)
    low, high = limits.CAPACITY_WORDS
    return round(words * low), max(round(words * high), 1)


def _layout_text(layout: str) -> str:
    return _read(
        PARTS / "layouts" / orientation_of(layout) / f"{layout.split('-', 1)[1]}.html"
    )


def _read(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"no template part at {path}")
    return path.read_text(encoding="utf-8")
