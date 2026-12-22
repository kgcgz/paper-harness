"""Building the local icon library: clean every icon and let the browser judge it.

``figo icons build`` reads :data:`~figo.assets.icon_sources.SOURCES`, cleans
each icon (:func:`~figo.assets.svg_clean.clean_icon`), and keeps it only if
the clean copy looks like the original: both are rendered in Chromium, a
grid of :data:`TILE`-px tiles per page, and an icon whose tiles differ in more
than :data:`MAX_CHANGED` of their pixels, or whose clean tile is blank, is
left out with its reason. The environment judges the cleaning, as the gate
judges a figure.

The library is ``<home>/cache/icons/`` (rebuilt, never edited): one cleaned
``<set>/<name>.svg`` per icon, ``index.json`` (what search reads), and
``build.json`` (the sources, their versions, and what was left out).
"""

from __future__ import annotations

import copy as copy_module
import io
import re
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from figo.assets.icon_sources import SOURCES, Entry, read_all
from figo.assets.svg_clean import clean_icon, scope_ids, serialize
from figo.canvas.render import Renderer
from figo.canvas.svg import SVG_NS
from figo.utils.clock import now
from figo.utils.io import write_json_atomic, write_text_atomic
from figo.utils.logging import get_logger

logger = get_logger("icons")

#: Side of one icon's tile in the check renders, in CSS px.
TILE = 48
#: Tiles per side of one check page.
GRID = 16
#: A clean icon may differ from its original in at most this share of its
#: tile's pixels (anti-aliasing moves a few; a lost gradient or style, many).
MAX_CHANGED = 0.03
#: A pixel counts as changed when a channel moved by more than this (0-255).
PIXEL_STEP = 48
#: Why a clean icon is left out after the check render.
BLANK = "renders blank"
CHANGED = "cleaning changed its look"
#: Larger icons are left out: a figure does not need a 300 KB drawing.
MAX_BYTES = 300_000
#: Tags that never draw and may run or load something; stripped from
#: originals before the check render.
_UNSAFE = re.compile(
    r"<(script|foreignObject|image)\b.*?(</\1>|/>)", re.DOTALL | re.IGNORECASE
)


@dataclass(frozen=True)
class Indexed:
    """One kept icon, as ``index.json`` lists it."""

    ref: str
    set: str
    name: str
    aliases: list[str]
    category: str
    license: str
    author: str
    url: str
    #: Drawn in ``currentColor``: ``place_icon`` paints it the figure's ink.
    recolor: bool


def _unique(entries: Iterable[Entry]) -> Iterator[Entry]:
    """Entries with names unique in their set: a repeat takes its author's name."""
    seen: set[str] = set()
    for entry in entries:
        name = entry.name
        if entry.ref in seen:
            name = f"{entry.name}-{re.sub(r'[^a-z0-9]+', '-', entry.author.lower()).strip('-')}"
        n = 2
        while f"{entry.set}/{name}" in seen:
            name, n = f"{entry.name}-{n}", n + 1
        seen.add(f"{entry.set}/{name}")
        yield Entry(**{**asdict(entry), "name": name})


def _tile(svg: ET.Element, slot: int, prefix: str) -> ET.Element:
    """``svg`` as a nested tile at grid ``slot``, its ids prefixed."""
    copy = copy_module.deepcopy(svg)
    scope_ids(copy, f"{prefix}{slot}")
    copy.attrib.update(
        x=str(slot % GRID * TILE), y=str(slot // GRID * TILE),
        width=str(TILE), height=str(TILE),
    )  # fmt: skip
    return copy


def _page(tiles: list[ET.Element]) -> str:
    side = GRID * TILE
    root = ET.Element(f"{{{SVG_NS}}}svg", width=str(side), height=str(side),
                      viewBox=f"0 0 {side} {side}")  # fmt: skip
    ET.SubElement(
        root, f"{{{SVG_NS}}}rect", width="100%", height="100%", fill="#ffffff"
    )
    root.extend(tiles)
    return serialize(root)


def _render(renderer: Renderer, page: str, scratch: Path) -> Any:
    from PIL import Image

    output = renderer.render_svg(page, base_dir=scratch, rasterize=True)
    if output.error is not None or output.png is None:
        raise RuntimeError(f"the check render failed: {output.error}")
    return Image.open(io.BytesIO(output.png)).convert("RGB")


def _changed(original: Any, clean: Any, slot: int) -> tuple[float, bool]:
    """The share of changed pixels in a tile, and whether the clean tile is blank."""
    import numpy as np

    x, y = slot % GRID * TILE, slot // GRID * TILE
    box = (x, y, x + TILE, y + TILE)
    a = np.asarray(original.crop(box), dtype=np.int16)
    b = np.asarray(clean.crop(box), dtype=np.int16)
    moved = (np.abs(a - b).max(axis=2) > PIXEL_STEP).mean()
    blank = bool((b.min(axis=2) > 250).all())
    return float(moved), blank


def check(
    renderer: Renderer, pairs: list[tuple[ET.Element, ET.Element]], scratch: Path
) -> list[str | None]:
    """For each (original, clean) pair, why the clean icon is rejected, or ``None``.

    An original with a ``<style>`` sheet renders on a page of its own: CSS in
    one inline SVG applies to the whole page, so it would paint its neighbors.
    """
    verdicts: list[str | None] = [None] * len(pairs)
    shared = [i for i, (o, _) in enumerate(pairs) if not any(
        e.tag == f"{{{SVG_NS}}}style" for e in o.iter())]  # fmt: skip
    alone = [i for i in range(len(pairs)) if i not in set(shared)]
    batches = [shared[k : k + GRID * GRID] for k in range(0, len(shared), GRID * GRID)]
    batches += [[i] for i in alone]
    for batch in batches:
        original = _render(
            renderer,
            _page([_tile(pairs[i][0], s, "o") for s, i in enumerate(batch)]),
            scratch,
        )
        clean = _render(
            renderer,
            _page([_tile(pairs[i][1], s, "c") for s, i in enumerate(batch)]),
            scratch,
        )
        for slot, i in enumerate(batch):
            moved, blank = _changed(original, clean, slot)
            if blank:
                verdicts[i] = BLANK
            elif moved > MAX_CHANGED:
                verdicts[i] = f"{CHANGED} ({moved:.0%} of its pixels)"
    return verdicts


def _original(entry: Entry) -> ET.Element:
    root = ET.fromstring(_UNSAFE.sub("", entry.svg))
    if "viewBox" not in root.attrib:
        # The clean copy got one from width and height; the original needs the
        # same to scale into its tile alike.
        clean = clean_icon(entry.svg)
        root.set("viewBox", clean.get("viewBox", ""))
    return root


def build(
    root: Path, renderer: Renderer, entries: Iterable[Entry] | None = None
) -> dict[str, Any]:
    """Build the library into ``root``, replacing what was there; returns
    ``build.json``'s content. ``entries`` defaults to every source."""
    staging = root.with_name(root.name + ".building")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    kept: list[Indexed] = []
    left_out: Counter[str] = Counter()
    examples: dict[str, str] = {}
    pending: list[tuple[Entry, ET.Element, ET.Element]] = []

    def leave_out(entry: Entry, reason: str, detail: str) -> None:
        left_out[f"{entry.set}: {reason}"] += 1
        examples.setdefault(f"{entry.set}: {reason}", f"{entry.ref}: {detail}")

    def flush() -> None:
        verdicts = check(renderer, [(o, c) for _, o, c in pending], staging)
        for (entry, _, clean), why in zip(pending, verdicts, strict=True):
            if why is not None:
                leave_out(entry, why.split(" (")[0], why)
                continue
            write_text_atomic(
                staging / entry.set / f"{entry.name}.svg", serialize(clean)
            )
            kept.append(Indexed(
                entry.ref, entry.set, entry.name, list(entry.aliases), entry.category,
                entry.license, entry.author, entry.url,
                recolor="currentColor" in entry.svg,
            ))  # fmt: skip
        pending.clear()

    for entry in _unique(entries if entries is not None else read_all()):
        if len(entry.svg) > MAX_BYTES:
            leave_out(entry, "too large", f"{len(entry.svg)} bytes")
            continue
        try:
            # Cleaning first: it parses, and names what is wrong in a few words.
            clean = clean_icon(entry.svg)
            pending.append((entry, _original(entry), clean))
        except (ValueError, ET.ParseError) as exc:
            leave_out(entry, str(exc).split(":")[0], str(exc))
        if len(pending) >= GRID * GRID * 4:
            flush()
    if pending:
        flush()
    manifest = {
        "built_at": now(),
        "sources": [asdict(s) for s in SOURCES],
        "kept": Counter(i.set for i in kept),
        "left_out": dict(left_out),
        "examples": examples,
    }
    write_json_atomic(staging / "index.json", [asdict(i) for i in kept])
    write_json_atomic(staging / "build.json", manifest)
    # Swap the finished library in; search never sees a half-built one.
    shutil.rmtree(root, ignore_errors=True)
    staging.rename(root)
    logger.info("icon library: %d kept, %d left out", len(kept), sum(left_out.values()))
    return manifest
