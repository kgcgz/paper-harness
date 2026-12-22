"""Python-defined prompt trees rendered to Markdown.

Prompts are nested Python values: strings, lists (bullets), ``Numbered``
lists, and mappings (titled sections). Keeping prompts in code lets tasks
assemble them from run variables, and keeps ``{{variables}}`` checked:
rendering fails on unknown placeholders.
"""

from __future__ import annotations

import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from figo.utils.placeholders import substitute_text


@dataclass(frozen=True)
class Numbered:
    """Render items as a numbered list."""

    items: tuple[Any, ...]

    def __init__(self, items: Sequence[Any]) -> None:
        object.__setattr__(self, "items", tuple(items))


#: A prompt tree: text, a mapping of titled sections, a bullet sequence, a
#: ``Numbered`` list, or ``None`` for a part that is left out.
PromptNode = str | Mapping[str, Any] | Sequence[Any] | Numbered | None


def format_prompt(
    prompt: PromptNode, *, variables: Mapping[str, object] | None = None
) -> str:
    """Render a prompt tree; unknown ``{{placeholders}}`` raise ``KeyError``.

    Strings are dedented and stripped. Mapping keys become section headings,
    starting at ``##`` and getting deeper with nesting (``######`` at most).
    Parts that render empty, ``None`` included, are dropped together with their
    headings, so optional parts need no special casing. Variable values are
    converted with ``str``.
    """
    values = {key: str(value) for key, value in (variables or {}).items()}
    return _render(prompt, values, depth=0).strip() + "\n"


def _render(node: Any, variables: Mapping[str, str], *, depth: int) -> str:
    if node is None:
        return ""
    if isinstance(node, str):
        return substitute_text(textwrap.dedent(node).strip(), variables, strict=True)
    if isinstance(node, Numbered):
        return _render_list(node.items, variables, depth=depth, ordered=True)
    if isinstance(node, Mapping):
        parts = []
        for title, body in node.items():
            rendered = _render(body, variables, depth=depth + 1).strip()
            if rendered:
                parts.append(f"{'#' * min(depth + 2, 6)} {title}\n\n{rendered}")
        return "\n\n".join(parts)
    if isinstance(node, Sequence):
        return _render_list(node, variables, depth=depth, ordered=False)
    return str(node)


def _render_list(
    items: Sequence[Any], variables: Mapping[str, str], *, depth: int, ordered: bool
) -> str:
    rendered = [_render(item, variables, depth=depth + 1).strip() for item in items]
    lines = []
    for index, item in enumerate(filter(None, rendered), 1):
        marker = f"{index}." if ordered else "-"
        # Indent continuation lines under the marker so multi-line items, nested
        # lists included, stay inside their list item.
        first, *rest = item.splitlines()
        indent = " " * (len(marker) + 1)
        lines.append(
            "\n".join(
                [f"{marker} {first}", *(indent + line if line else "" for line in rest)]
            )
        )
    return "\n".join(lines)
