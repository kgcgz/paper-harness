"""The curated icons: the ones AI method figures use, picked by hand.

``icons/concepts.json`` (committed) lists concepts that recur in AI method
figures, counted from the reviewed exemplar library's analyses (frozen and
trainable parts, documents, databases, robots, GPUs, brand logos, cells, ...),
each with its search words and the icons picked for it from the built catalog
(``figo icons build``; :mod:`figo.assets.icon_build`), recolorable line icons
first. ``figo icons curate`` copies those icons into ``icons/`` beside the
list, with an ``index.json`` in the catalog's format (the concept as the
category, its words as aliases). A run searches that folder
(:meth:`figo.assets.icons.IconLibrary.default`), so it needs no build and no
network, and every hit is one a person chose.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from figo.utils.io import read_json, write_json_atomic

LIST = "concepts.json"


def curate(catalog: Path, out: Path) -> dict[str, Any]:
    """Copy the icons ``out/concepts.json`` lists from ``catalog`` into ``out``.

    Icons a previous curation copied and the list no longer names are removed;
    the user's own icons in ``out`` (not in its index) stay.

    Raises:
        ValueError: If a listed icon is not in the catalog, or listed twice.
    """
    concepts = read_json(out / LIST)
    index = {row["ref"]: row for row in read_json(catalog / "index.json")}
    rows, missing = [], []
    for concept in concepts:
        for ref in concept["icons"]:
            if (row := index.get(ref)) is None:
                missing.append(ref)
                continue
            rows.append({**row, "category": concept["concept"],
                         "aliases": [*concept["words"], *row["aliases"]]})  # fmt: skip
    if missing:
        raise ValueError(f"not in the icon catalog: {missing}; run `figo icons build`")
    refs = [r["ref"] for r in rows]
    if twice := sorted({r for r in refs if refs.count(r) > 1}):
        raise ValueError(f"listed under more than one concept: {twice}")
    previous = out / "index.json"
    for row in read_json(previous) if previous.is_file() else []:
        if row["ref"] not in refs:
            (out / f"{row['ref']}.svg").unlink(missing_ok=True)
    for ref in refs:
        target = out / f"{ref}.svg"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(catalog / f"{ref}.svg", target)
    write_json_atomic(previous, rows)
    return {"concepts": len(concepts), "icons": len(rows)}


def concept_list(concepts: list[dict[str, Any]]) -> str:
    """The concepts as the draw session's ``place-icons`` skill lists them:
    each with its search words and its icons, one table."""
    rows = [
        f"| {c['concept']} | {', '.join(c['words'])} | {', '.join(c['icons'])} |"
        for c in concepts
    ]
    return "\n".join([
        "# Icon concepts",
        "",
        "Written by `figo icons curate` from `icons/concepts.json`; do not edit.",
        "Search with a concept's words; its icons are what the sheet shows.",
        "",
        "| Concept | Search words | Icons |",
        "|---|---|---|",
        *rows,
        "",
    ])  # fmt: skip
