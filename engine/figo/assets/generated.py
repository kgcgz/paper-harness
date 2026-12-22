"""One isolated picture drawn by an image model: an icon or a small illustration.

The model is asked for the subject alone on a plain background, transparent
where the API allows (gpt-image) and white otherwise; the white is cleared
here (:mod:`~figo.assets.background`) and the margins trimmed. A
picture with text in it is refused: text in a figure is SVG text, which the
gate checks and the user can edit (``docs/design.md`` §10).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from figo.assets.background import clear_background, trim
from figo.imagegen import ImageModel, ImageResult, generate_image
from figo.ocr import read_text, words

#: Instructions over every asset request; the prompt says what to draw.
ASSET_SYSTEM = (
    "Draw exactly one isolated subject for a scientific method figure: a small "
    "flat illustration or icon, centered, filling most of the canvas. Plain "
    "pure white background (or transparent), no frame, no border, no shadow "
    "on the ground, no scene around it. Absolutely no text: no letters, "
    "numbers, labels, or symbols that read as text."
)
#: Shortest OCR word that counts as text: single letters are often stray
#: strokes the OCR reads into shapes.
MIN_WORD = 2

#: Draws one image, with :func:`figo.imagegen.generate_image`'s signature.
Generate = Callable[..., ImageResult]


class AssetError(ValueError):
    """The picture could not be drawn, or holds text."""


@dataclass(frozen=True)
class Asset:
    """A drawn picture: an RGBA PNG and its provenance."""

    png: bytes
    provenance: dict[str, Any]


def generate_asset(
    prompt: str,
    *,
    model: ImageModel,
    aspect_ratio: float,
    generate: Generate = generate_image,
    transport: httpx.BaseTransport | None = None,
) -> Asset:
    """Draw ``prompt`` as one isolated picture of about ``aspect_ratio``.

    Raises:
        AssetError: If the model failed, or the picture holds text.
    """
    # The image APIs take ratios up to 3:1; an asset box beyond is drawn at
    # the limit and fitted into its box.
    ratio = min(max(aspect_ratio, 1 / 3), 3.0)
    result = generate(
        prompt,
        system=ASSET_SYSTEM,
        aspect_ratio=ratio,
        model=model,
        transparent=True,
        transport=transport,
    )
    if result.png is None:
        raise AssetError(f"the image model failed: {result.error}")
    # OCR reads the picture as drawn: once cleared, a transparent background
    # flattens to black and hides dark text.
    text = [
        line.text
        for line in read_text(result.png)
        if any(len(word) >= MIN_WORD for word in words(line.text))
    ]
    if text:
        raise AssetError(
            f"the picture holds text ({', '.join(text[:3])}); ask for a picture "
            "without any text and put labels in the SVG"
        )
    return Asset(
        trim(clear_background(result.png)), {**result.provenance, "prompt": prompt}
    )
