"""Small raster helpers shared by the blueprint, the measurements, and the views.

Pillow is imported at each use site, so the core works without the
``blueprint`` extra.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any


def encode_png(image: Any) -> bytes:
    """A Pillow image as PNG bytes."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def open_rgb(data: bytes) -> Any:
    """Decode image bytes (PNG, JPEG, WebP, ...) into an RGB Pillow image.

    Raises:
        OSError: If the bytes are not an image Pillow can read.
    """
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


def open_rgba(data: bytes) -> Any:
    """Like :func:`open_rgb`, keeping transparency."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGBA")


def scale_png(
    data: bytes, *, max_side: int | None = None, height: int | None = None
) -> bytes:
    """Rescale an image to a fixed ``height``, or down so its longer side fits
    ``max_side``; an image that already fits comes back unchanged."""
    from PIL import Image

    image = open_rgb(data)
    if height is not None and height != image.height:
        factor = height / image.height
    elif max_side is not None and max(image.size) > max_side:
        factor = max_side / max(image.size)
    else:
        return data
    size = (max(1, round(image.width * factor)), max(1, round(image.height * factor)))
    return encode_png(image.resize(size, Image.Resampling.LANCZOS))


def image_size(path: Path) -> tuple[int, int]:
    """Width and height of an image file, read from its header."""
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def jpeg(png: bytes, quality: int = 85) -> bytes:
    """A PNG as JPEG, for a model to read: a PNG of ten figures can pass 1 MB,
    the limit of one agent message."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(
        buffer, format="JPEG", quality=quality
    )
    return buffer.getvalue()
