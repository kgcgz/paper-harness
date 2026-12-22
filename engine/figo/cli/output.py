"""What a command shows: Markdown for a person, one JSON object for pi.

Handlers report through :func:`show` and never print. In a terminal the
Markdown is printed as it is; with ``figo --json`` (how the pi extension runs
commands) one JSON object goes to stdout: ``markdown``, the structured
``data``, and ``images`` (paths) for the extension to lay out in the session.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

#: Set by ``main`` from ``--json``: the process writes one JSON object.
JSON = False


def show(markdown: str, data: Any = None, images: Sequence[Path] = ()) -> None:
    """Report a command's outcome."""
    if JSON:
        print(json.dumps(
            {"markdown": markdown, "data": data, "images": [str(p) for p in images]},
            ensure_ascii=False, default=str,
        ))  # fmt: skip
        return
    print(markdown)
    for image in images:
        print(f"image: {image}")


def table(rows: Iterable[Mapping[str, Any]], columns: Sequence[str]) -> str:
    """``rows`` as a Markdown table of ``columns``; ``-`` for a missing cell."""

    def cell(value: Any) -> str:
        if value is None or value == "" or value == []:
            return "-"
        if isinstance(value, float):
            return f"{value:g}"
        if isinstance(value, (list, tuple)):
            return ", ".join(map(str, value))
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += [
        "| " + " | ".join(cell(row.get(c)) for c in columns) + " |" for row in rows
    ]
    return "\n".join(lines)


def fields(values: Mapping[str, Any]) -> str:
    """``values`` as a Markdown list, ``key: value`` per line."""
    return "\n".join(
        f"- {key}: {value}" for key, value in values.items() if value is not None
    )
