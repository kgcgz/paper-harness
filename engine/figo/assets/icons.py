"""Vector icons: searched in one folder, shown as a sheet, placed recolored.

A run's icons are the checkout's ``icons/`` folder (``<home>/icons``):

- the curated icons, ``<set>/<name>.svg`` with ``index.json`` (concept, search
  words, license, author), copied there by ``figo icons curate`` from the
  hand-picked list ``concepts.json`` (:mod:`figo.assets.icon_curate`);
- any other ``<set>/<name>.svg`` the user puts there, ranked first.

The catalog the curated icons are picked from (``figo icons build``,
:mod:`figo.assets.icon_build`) has the same layout under ``<home>/cache/icons``.

Search needs no network. :meth:`IconLibrary.search` ranks icons whose name,
aliases, category, or set hold every query word; :meth:`IconLibrary.sheet`
draws the hits as a numbered grid, so the agent picks by looking.

Icons are untrusted input: :func:`icon_element` cleans each one again
(:func:`~figo.assets.svg_clean.clean_icon`), prefixes its ids with the placed
element's, and paints ``currentColor`` the figure's ink.
"""

from __future__ import annotations

import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

from figo.assets.icon_sources import SOURCES
from figo.assets.svg_clean import clean_icon, scope_ids, serialize
from figo.canvas.svg import SVG_NS
from figo.utils.config import home_dir
from figo.utils.io import read_json

if TYPE_CHECKING:
    from figo.canvas.render import Renderer

NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
#: Icons a search returns, and so the sheet shows.
LIMIT = 24
#: The sheet: columns, and each cell's icon and label size in CSS px.
SHEET_COLUMNS = 6
SHEET_ICON = 72
SHEET_CELL = 110
#: The user's own icons rank before the curated sets, in this order.
SET_ORDER = {source.name: n for n, source in enumerate(SOURCES, start=1)}


@dataclass(frozen=True)
class Icon:
    """One icon of the library or the user's folder."""

    ref: str
    category: str = ""
    license: str = ""
    author: str = ""
    url: str = ""
    #: Drawn in ``currentColor``, so placing it paints it the figure's ink.
    recolor: bool = True
    aliases: tuple[str, ...] = ()

    @property
    def set(self) -> str:
        return self.ref.split("/", 1)[0]

    @property
    def name(self) -> str:
        return self.ref.split("/", 1)[1]


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _stem(word: str) -> str:
    """Plural and singular alike: ``cells`` finds ``cell``."""
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def icons_dir() -> Path:
    """The icons a run searches: user's FIGO_HOME/icons if present, else bundled CHECKOUT/icons."""
    from figo.utils.config import CHECKOUT

    custom = home_dir() / "icons"
    return custom if custom.is_dir() else (CHECKOUT / "icons")


def catalog_dir() -> Path:
    """Where ``figo icons build`` puts the catalog: rebuilt, never committed."""
    return home_dir() / "cache" / "icons"


class IconLibrary:
    """Icons by ``<set>/<name>`` in one folder: those its ``index.json`` lists,
    and any other ``<set>/<name>.svg`` there (the user's own)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def default(cls) -> IconLibrary:
        """What a run searches: ``<home>/icons``."""
        return cls(icons_dir())

    @classmethod
    def catalog(cls) -> IconLibrary:
        """The whole built catalog, to curate from (``figo icons build``)."""
        return cls(catalog_dir())

    @cached_property
    def icons(self) -> dict[str, Icon]:
        """Every icon, the user's own first; read once."""
        indexed: dict[str, Icon] = {}
        index = self.root / "index.json"
        if index.is_file():
            for row in read_json(index):
                indexed[row["ref"]] = Icon(
                    row["ref"], row["category"], row["license"], row["author"],
                    row["url"], row["recolor"], tuple(row["aliases"]),
                )  # fmt: skip
        own = {
            ref: Icon(ref, license="yours", url=str(path))
            for path in sorted(self.root.glob("*/*.svg"))
            if (ref := f"{path.parent.name}/{path.stem}") not in indexed
        }
        return {**own, **indexed}

    @property
    def built(self) -> bool:
        """Whether the folder has its index (``figo icons curate`` or ``build``)."""
        return (self.root / "index.json").is_file()

    def search(self, query: str, limit: int = LIMIT) -> list[Icon]:
        """Icons matching every word of ``query``, best first.

        A word matches the start of a word of the icon's name (scored highest),
        an alias, its category, or its set. Ties go to the user's icons, then
        the sets in :data:`SET_ORDER` (recolorable lines first), then the
        shorter name.
        """
        wanted = [_stem(w) for w in _words(query)]
        if not wanted:
            return []
        hits = []
        for icon in self.icons.values():
            name = [_stem(w) for w in _words(icon.name)]
            other = [
                _stem(w)
                for w in _words(" ".join((*icon.aliases, icon.category, icon.set)))
            ]
            score = 0
            for word in wanted:
                if word in name:
                    score += 3
                elif any(w.startswith(word) for w in name):
                    score += 2
                elif any(w.startswith(word) for w in other):
                    score += 1
                else:
                    break
            else:
                order = SET_ORDER.get(icon.set, 0)
                hits.append((-score, order, len(icon.name), icon.ref, icon))
        return [hit[-1] for hit in sorted(hits)[:limit]]

    def svg(self, ref: str) -> tuple[str, Icon]:
        """The icon's SVG text and its record.

        Raises:
            ValueError: If ``ref`` is malformed or no such icon exists.
        """
        icon_set, _, name = ref.partition("/")
        if not NAME.fullmatch(icon_set) or not NAME.fullmatch(name):
            raise ValueError(f"an icon is <set>/<name>, e.g. mdi/database: {ref!r}")
        icon = self.icons.get(ref)
        path = self.root / icon_set / f"{name}.svg"
        if icon is not None and path.is_file():
            return path.read_text(encoding="utf-8"), icon
        raise ValueError(f"no icon {ref}; find one with find_icons")

    def sheet(self, icons: list[Icon], renderer: Renderer) -> bytes | None:
        """The icons as a numbered grid (PNG), in order; ``None`` if it cannot render."""
        if not icons:
            return None
        rows = -(-len(icons) // SHEET_COLUMNS)
        width, height = SHEET_COLUMNS * SHEET_CELL, rows * SHEET_CELL
        root = ET.Element(f"{{{SVG_NS}}}svg", width=str(width), height=str(height),
                          viewBox=f"0 0 {width} {height}")  # fmt: skip
        ET.SubElement(
            root, f"{{{SVG_NS}}}rect", width="100%", height="100%", fill="#ffffff"
        )
        pad = (SHEET_CELL - SHEET_ICON) / 2
        for n, icon in enumerate(icons):
            x, y = n % SHEET_COLUMNS * SHEET_CELL, n // SHEET_COLUMNS * SHEET_CELL
            try:
                text, _ = self.svg(icon.ref)
                drawn = ET.fromstring(icon_element(
                    text, element_id=f"s{n}", source=icon.ref,
                    box=(x + pad, y + 6, SHEET_ICON, SHEET_ICON), color="#1f2937",
                ))  # fmt: skip
            except ValueError:
                continue
            root.append(drawn)
            label = ET.SubElement(root, f"{{{SVG_NS}}}text", x=str(x + SHEET_CELL / 2),
                                  y=str(y + SHEET_CELL - 12), fill="#b91c1c")  # fmt: skip
            label.attrib.update({"font-size": "16", "font-family": "sans-serif",
                                 "text-anchor": "middle", "font-weight": "bold"})  # fmt: skip
            label.text = str(n + 1)
        # The renderer writes the page into base_dir; the sheet has no files of its own.
        with tempfile.TemporaryDirectory() as scratch:
            output = renderer.render_svg(
                serialize(root), base_dir=Path(scratch), rasterize=True
            )
        return output.png if output.error is None else None


def icon_element(
    svg: str,
    *,
    element_id: str,
    source: str,
    box: tuple[float, float, float, float],
    color: str,
) -> str:
    """The icon as a nested ``<svg>`` filling ``box`` (x, y, w, h in canvas
    units), ``currentColor`` painted ``color``, its ids prefixed with
    ``element_id``, and ``ph-source`` naming where it came from.

    Raises:
        ValueError: If ``svg`` is not an SVG document or draws nothing.
    """
    clean = clean_icon(svg)
    scope_ids(clean, element_id)
    for element in clean.iter():
        for key, value in element.attrib.items():
            if value == "currentColor":
                element.set(key, color)
    x, y, width, height = box
    # Only the icon's own drawing attributes stay on the root; its placement
    # replaces any size it was saved with.
    for key in ("x", "y", "width", "height", "id"):
        clean.attrib.pop(key, None)
    clean.attrib.update(
        id=element_id, x=f"{x:g}", y=f"{y:g}", width=f"{width:g}", height=f"{height:g}"
    )
    clean.set("ph-source", source)
    return serialize(clean)
