"""What an induced poster style picks from the template parts.

The poster's look is frozen as a :class:`~figo.poster.style.contract.PosterStyle`;
the template step has to turn it into combinations of the parts figo has. This
module is that translation, and the only place that knows it:

- a palette picks the theme whose accent is closest to its swatches;
- the card chrome picks the styles that draw it;
- the titlebar look picks the branded (``band``) or unbranded (``light``)
  titlebars;
- every template layout names the library layouts whose posters resemble it,
  so a direction's look guides the layouts it fits.

Nothing here invents a part: a look that matches none falls back to the full
set in :func:`figo.poster.templates.candidates`, and the preview says so.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from figo.poster import templates
from figo.poster.style.contract import PosterStyle

#: Template layout -> the library layouts whose posters it resembles, best
#: first. A direction's style guides the first of these that has one.
DIRECTION_LAYOUTS = {
    "portrait-full": ("hero_band",),
    "portrait-half": ("columns", "rows"),
    "landscape-full": ("hero_band", "wide_center"),
    "landscape-half": ("columns", "rows"),
    "landscape-3col": ("columns",),
}

#: Card chrome -> the styles that draw it.
CHROME_STYLES = {
    "bordered": ("framed", "legend-frame"),
    "filled": ("solid", "tinted"),
    "elevated": ("elevated",),
    "left-bar": ("left-bar",),
    "tag": ("tag",),
    "plain": ("simple",),
    "bold": ("neo-brutal",),
    "rule": ("underline", "double-rule"),
}

#: Titlebar look -> the titlebars that give it.
_TITLEBAR_IDS = {
    "portrait": {"band": ("pv1", "pv2", "pv3", "pv4", "pv5"), "light": ("pv6", "pv7")},
    "landscape": {"band": ("v1", "v2", "v3", "v4", "v5"), "light": ("v6", "v7")},
}


def preferences(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each template layout's preferred parts, keyed by the template layout.

    A layout often has more than one direction that resembles it (``half``
    can follow ``columns`` or ``rows``); its ``options`` list them in order,
    and :func:`figo.poster.templates.candidates` cycles through them, so every
    induced look a run kept can reach a candidate. A direction that maps to no
    layout is ignored.
    """
    by_direction = {record["direction"]: record for record in records}
    out: dict[str, dict[str, Any]] = {}
    for layout, family in DIRECTION_LAYOUTS.items():
        options = [
            _preferred(layout, by_direction[direction])
            for direction in family
            if direction in by_direction
        ]
        if options:
            out[layout] = {"options": options}
    return out


def _preferred(layout: str, record: Mapping[str, Any]) -> dict[str, Any]:
    orientation = templates.orientation_of(layout)
    contract = record["contract"]
    styles = [
        name
        for name in CHROME_STYLES[contract["chrome"]["value"]]
        if name in templates.styles(orientation)
    ]
    looks = _TITLEBAR_IDS[orientation]
    return {
        "direction": record["direction"],
        "styles": styles,
        "themes": [theme_for(contract["palette"])],
        "titlebars": list(looks[contract["titlebar"]["value"]]),
    }


def theme_for(palette: list[dict[str, str]]) -> str:
    """The theme whose accent is closest to the palette's swatches."""
    hexes = [_rgb(swatch["hex"]) for swatch in palette]
    return min(
        templates.THEMES,
        key=lambda name: min(
            _distance(hue, _rgb(templates.THEMES[name][0])) for hue in hexes
        ),
    )


def look(records: list[dict[str, Any]], direction: str | None) -> str:
    """The chosen direction's look, as one line for the fill prompt; "" without one."""
    record = next((r for r in records if r["direction"] == direction), None)
    return PosterStyle.model_validate(record["contract"]).summary() if record else ""


def _rgb(hexa: str) -> tuple[int, int, int]:
    value = hexa.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b, strict=True)) ** 0.5
