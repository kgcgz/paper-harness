"""``figo icons``: search the curated icons, build the catalog, curate from it."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

from figo.cli import output
from figo.cli.catalog import Action, Arg
from figo.cli.output import show, table

HELP = {"icons": "icons: search the curated set, build the catalog, curate"}
ACTIONS = (
    Action("icons", "search", ("icons", "search"),
           "curated icons for some words, as a numbered sheet",
           (Arg("query", "Which words? (e.g. database, frozen, robot)", many=True),
            Arg("--catalog", "Search the whole built catalog instead?", flag=True,
                required=False))),
    Action("icons", "build", ("icons", "build"),
           "download the pinned icon sets into the catalog and check each icon",
           level="confirm", effect="downloads about 260 MB and renders every icon "
           "(a few minutes); replaces cache/icons", background=True),
    Action("icons", "curate", ("icons", "curate"),
           "copy the icons icons/concepts.json lists from the catalog into icons/",
           level="confirm", effect="rewrites icons/ (your own icons there stay)"),
)  # fmt: skip


def register(commands: Any) -> None:
    icons = commands.add_parser(
        "icons", help="the icon library: build the catalog, curate from it, search"
    )
    steps = icons.add_subparsers(dest="action", required=True)
    steps.add_parser(
        "build",
        help="download the pinned sets, clean each icon, keep those that render alike",
    )
    steps.add_parser(
        "curate",
        help="copy the icons icons/concepts.json lists from the catalog into icons/",
    )
    searched = steps.add_parser(
        "search", help="curated icons matching some words, as a run finds them"
    )
    searched.add_argument("query", nargs="+")
    searched.add_argument(
        "--catalog", action="store_true", help="search the whole built catalog"
    )
    searched.add_argument(
        "--sheet", type=Path, help="write the numbered sheet the agent sees"
    )
    icons.set_defaults(handler=_icons)


def _icons(args: argparse.Namespace) -> int:
    from figo.assets.icons import IconLibrary
    from figo.canvas.render import open_renderer

    if args.action == "build":
        from figo.assets.icon_build import build

        with open_renderer() as renderer:
            manifest = build(IconLibrary.catalog().root, renderer)
        rows = [{"set": s, "kept": n} for s, n in manifest["kept"].items()]
        left = [{"reason": r, "icons": n} for r, n in manifest["left_out"].items()]
        show(f"{table(rows, ['set', 'kept'])}\n\nLeft out:\n\n{table(left, ['reason', 'icons'])}",
             manifest)  # fmt: skip
        return 0
    if args.action == "curate":
        from figo.assets.icon_curate import curate

        library = IconLibrary.default()
        done = curate(IconLibrary.catalog().root, library.root)
        _write_concepts(library.root)
        show(
            f"Curated {done['icons']} icons for {done['concepts']} concepts into icons/.",
            done,
        )
        return 0
    query = " ".join(args.query)
    library = IconLibrary.catalog() if args.catalog else IconLibrary.default()
    hits = library.search(query)
    if not hits:
        show(f"No icon matches {query!r}; try other or fewer words.", [])
        return 1
    rows = [{"n": n, "icon": i.ref, "concept": i.category, "license": i.license}
            for n, i in enumerate(hits, start=1)]  # fmt: skip
    sheet = args.sheet or (_sheet_path(query) if output.JSON else None)
    images = []
    if sheet is not None:
        with open_renderer() as renderer:
            png = library.sheet(hits, renderer)
        if png is not None:
            sheet.parent.mkdir(parents=True, exist_ok=True)
            sheet.write_bytes(png)
            images.append(sheet)
    show(table(rows, ["n", "icon", "concept", "license"]), rows, images=images)
    return 0


def _write_concepts(icons: Path) -> None:
    """Give the draw session's ``place-icons`` skill the concept list it searches by."""
    from figo.assets.icon_curate import LIST, concept_list
    from figo.skills import SHARED_DIR as SKILLS_DIR
    from figo.utils.io import read_json, write_text_atomic

    out = SKILLS_DIR / "place-icons" / "references" / "concepts.md"
    write_text_atomic(out, concept_list(read_json(icons / LIST)))


def _sheet_path(query: str) -> Path:
    """Where pi's sheet for ``query`` goes: one file per query, so an earlier
    note in the session keeps its own picture."""
    from figo.utils.config import cache_dir

    name = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-") or "icons"
    return cache_dir() / "sheets" / f"icons-{name}.png"
