"""Colors as the blueprint measurements and the SVG write them."""

from __future__ import annotations

from typing import Any


def hex_color(rgb: Any) -> str:
    """An RGB triple (any numbers, clamped to 0-255) as ``#rrggbb``."""
    r, g, b = (max(0, min(255, round(float(v)))) for v in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def rgb_color(color: str) -> list[int]:
    """``#rrggbb`` as an RGB triple, the inverse of :func:`hex_color`."""
    return [int(color[i : i + 2], 16) for i in (1, 3, 5)]
