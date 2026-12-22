"""``{{name}}`` placeholder substitution for prompts, tool descriptions, and templates."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

#: ``{{name}}`` with optional inner spaces; names are ASCII identifiers.
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def substitute_text(
    text: str, variables: Mapping[str, Any], *, strict: bool = False
) -> str:
    """Replace ``{{name}}`` placeholders in ``text``.

    Args:
        text: Template text.
        variables: Values keyed by placeholder name.
        strict: Raise ``KeyError`` for unknown placeholders instead of leaving
            them untouched. Prompt rendering is strict to catch authoring typos;
            tool descriptions are substituted leniently.

    Returns:
        The substituted text.
    """

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in variables:
            return str(variables[name])
        if strict:
            raise KeyError(name)
        return match.group(0)

    return PLACEHOLDER.sub(_replace, text)


def substitute(obj: Any, variables: Mapping[str, Any], *, strict: bool = False) -> Any:
    """Recursively substitute placeholders in strings inside dicts and lists."""
    if isinstance(obj, str):
        return substitute_text(obj, variables, strict=strict)
    if isinstance(obj, list):
        return [substitute(item, variables, strict=strict) for item in obj]
    if isinstance(obj, dict):
        return {k: substitute(v, variables, strict=strict) for k, v in obj.items()}
    return obj
