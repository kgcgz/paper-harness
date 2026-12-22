"""Markdown files that start with flat YAML front matter.

Skills use this shape::

    ---
    name: value
    metadata:
      key: value
    ---
    body

A small reader and writer, so the core needs no YAML library: ``key: value``
lines, indented ones (under ``metadata:``) read as top-level keys, values as
strings with surrounding quotes stripped. What the writer emits is valid YAML.
"""

from __future__ import annotations

from collections.abc import Mapping

FENCE = "---"


def split(text: str) -> tuple[dict[str, str], str]:
    """The front matter's fields and the body after it; ``({}, text)`` without any."""
    if not text.startswith(FENCE):
        return {}, text
    _, header, body = text.split(FENCE, 2)
    fields = {}
    for line in header.splitlines():
        key, sep, value = line.strip().partition(":")
        if sep and value.strip():
            fields[key.strip()] = value.strip().strip("\"'")
    return fields, body.lstrip("\n")


def join(fields: Mapping[str, str], body: str) -> str:
    """A file of ``fields`` as front matter, then ``body``."""
    header = "\n".join(f"{key}: {value}" for key, value in fields.items())
    return f"{FENCE}\n{header}\n{FENCE}\n\n{body.strip()}\n"
