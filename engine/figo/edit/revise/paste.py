"""Pixel work of the revise stage: the canvas the image model edits, pasting
the edit back, and checking that the model did not move the image.

All boxes are ``BBox`` in the original image's pixels. The model (gpt-image or
Gemini) redraws the whole image, so only the regions are taken from its answer:
outside the regions every pixel is the original's, by construction. One edit may change several regions
(one per change of its plan).

No mask is sent. With one, the relay's gpt-image inpaints: it no longer sees
what lies under the mask, so it cannot recolor or restyle an element, only
draw something new there. On 2026-11-24 a request to turn a green block deep
blue came back as a black hole three times, and once was refused as "I can't
find the green Decoder block in the figure"; the same request without the
mask recolored it. Pasting back already confines the edit to the regions.

Pillow, NumPy, and OpenCV come with the ``blueprint`` extra and are imported
at their use sites.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from figo.canvas.geometry import BBox
from figo.imagegen import Api, gemini_aspect, parse_ratio
from figo.utils.images import encode_png

#: Width, in pixels, of the band inside the region's edge over which the edit
#: fades into the original, so the seam does not show.
FEATHER = 6
#: Largest per-channel shade the model's repaint may be off by and still be
#: corrected as a tint when pasting (:func:`paste`).
MAX_TINT = 24
RED = (230, 0, 0)
#: The sizes a gpt-image edit is sent at. OpenAI takes any multiple of 16, but
#: the relay in use takes only a list ("1920x912" is refused with HTTP 400);
#: these all came back 200, so an original is padded to one of them.
OPENAI_CANVASES = (
    (1024, 1024), (1536, 1024), (1024, 1536), (2048, 1152), (1152, 2048),
    (2048, 1024), (1024, 2048), (2048, 2048),
)  # fmt: skip


@dataclass(frozen=True)
class Canvas:
    """The image the model edits: the original scaled by ``scale`` at the top
    left, padded right and bottom to a size its API takes."""

    width: int
    height: int
    scale: float
    #: The scaled original's size on the canvas.
    content: tuple[int, int]


def canvas_for(width: int, height: int, api: Api) -> Canvas:
    """The canvas ``api``'s model edits for a ``width`` x ``height`` original.

    Gemini answers at one of its fixed aspect ratios, whatever the input's, so
    the original is padded to the closest one (:func:`_gemini_canvas`).
    gpt-image is sent at one of :data:`OPENAI_CANVASES`: the one whose ratio
    is closest on a log scale (the least padding), the larger on a tie. The
    original is scaled to fit it whole and padded right or bottom. Padding
    instead of stretching keeps its shapes.
    """
    if api == "gemini":
        return _gemini_canvas(width, height)
    ratio = math.log(width / height)
    w, h = min(
        OPENAI_CANVASES,
        key=lambda size: (abs(math.log(size[0] / size[1]) - ratio), -size[0] * size[1]),
    )
    scale = min(w / width, h / height)
    content = (min(w, math.ceil(width * scale)), min(h, math.ceil(height * scale)))
    return Canvas(w, h, scale, content)


def _gemini_canvas(width: int, height: int) -> Canvas:
    """The original at its own size, padded right or bottom to the Gemini
    ratio closest on a log scale, which is also the one needing least padding.
    Gemini resizes as it likes; :func:`from_canvas` brings its answer back."""
    tier = parse_ratio(gemini_aspect(width / height))
    if tier >= width / height:
        size = (math.ceil(height * tier), height)
    else:
        size = (width, math.ceil(width / tier))
    return Canvas(*size, 1.0, (width, height))


def on_canvas(image: Any, canvas: Canvas) -> Any:
    """``image`` placed on ``canvas``, the padding in its background color."""
    from PIL import Image

    scaled = image.resize(canvas.content, Image.Resampling.LANCZOS)
    placed = Image.new("RGB", (canvas.width, canvas.height), background(image))
    placed.paste(scaled, (0, 0))
    return placed


def background(image: Any) -> tuple[int, int, int]:
    """The median color of the image's border: its background, so the padding
    reads as more of it and not as something to draw on."""
    import numpy as np

    pixels = np.asarray(image)
    border = np.concatenate(
        [pixels[0], pixels[-1], pixels[:, 0], pixels[:, -1]]
    ).reshape(-1, 3)
    return tuple(int(v) for v in np.median(border, axis=0))  # type: ignore[return-value]


def from_canvas(edited: Any, canvas: Canvas, size: tuple[int, int]) -> Any:
    """The model's answer back in the original's pixels: brought to the canvas
    size (a relay may answer at another), the padding cut, scaled to ``size``."""
    from PIL import Image

    full = edited.convert("RGB").resize(
        (canvas.width, canvas.height), Image.Resampling.LANCZOS
    )
    return full.crop((0, 0, *canvas.content)).resize(size, Image.Resampling.LANCZOS)


def paste_back(
    original: Any, answer: Any, canvas: Canvas, regions: Sequence[BBox]
) -> tuple[Any, tuple[float, float]]:
    """The model's ``answer`` on ``canvas`` pasted into ``original``'s regions,
    and how far the model had moved the figure (dx, dy) in the original's pixels.

    The small move is undone first, so the pasted regions meet their
    surroundings; whether it was small enough is the checks' to say.
    """
    edited = from_canvas(answer, canvas, original.size)
    dx, dy = shift(original, edited, regions)
    return paste(original, align(edited, dx, dy), regions), (dx, dy)


def shift(original: Any, edited: Any, regions: Sequence[BBox]) -> tuple[float, float]:
    """How far, in pixels, ``edited`` lies moved against ``original`` (dx, dy).

    Phase correlation over the whole image, with the regions filled from the
    original in both, so the wanted change does not count as a move.
    """
    import cv2
    import numpy as np

    before = np.asarray(original.convert("L"), dtype=np.float32)
    after = np.asarray(edited.convert("L"), dtype=np.float32).copy()
    for region in regions:
        x0, y0, x1, y1 = _corners(region)
        after[y0:y1, x0:x1] = before[y0:y1, x0:x1]
    window = cv2.createHanningWindow(before.shape[::-1], cv2.CV_32F)
    (dx, dy), _ = cv2.phaseCorrelate(before, after, window)
    return float(dx), float(dy)


def paste(original: Any, edited: Any, regions: Sequence[BBox]) -> Any:
    """``original`` with each region taken from ``edited``; outside them, untouched.

    The model repaints the whole canvas a shade off (a white of 253 for 255),
    which shows as a faint frame where an edit is pasted in. So each region of
    ``edited`` is first shifted by the median difference along its rim, where
    both images show the same surroundings, then faded in over :data:`FEATHER`
    pixels inside the region's edge.
    """
    import numpy as np
    from PIL import Image

    before = np.asarray(original, dtype=np.float32)
    result = before.copy()
    after = np.asarray(edited, dtype=np.float32)
    height, width = before.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width]
    for region in regions:
        x0, y0, x1, y1 = _corners(region)
        # Distance of each pixel inside the region to its nearest edge, in
        # pixels: 1 on the edge's pixels, 0 and below outside the region.
        inside = np.minimum.reduce([xs - x0 + 1, x1 - xs, ys - y0 + 1, y1 - ys])
        rim = (inside >= 1) & (inside <= FEATHER)
        offset = np.median(before[rim] - after[rim], axis=0) if rim.any() else 0
        # A large offset is a real difference, not a tint; leave it to the checks.
        offset = np.where(np.abs(offset) <= MAX_TINT, offset, 0)
        alpha = np.clip(inside / FEATHER, 0.0, 1.0)[..., None]
        result = result * (1 - alpha) + np.clip(after + offset, 0, 255) * alpha
    return Image.fromarray(np.rint(result).astype(np.uint8), "RGB")


def align(edited: Any, dx: float, dy: float) -> Any:
    """``edited`` moved back by ``(dx, dy)`` pixels (:func:`shift`'s answer),
    the uncovered edge filled from its own border."""
    import cv2
    import numpy as np
    from PIL import Image

    pixels = np.asarray(edited)
    matrix = np.array([[1, 0, -dx], [0, 1, -dy]], dtype=np.float32)
    moved = cv2.warpAffine(
        pixels, matrix, (pixels.shape[1], pixels.shape[0]),
        flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
    )  # fmt: skip
    return Image.fromarray(moved, "RGB")


def marked(image: Any, regions: Sequence[BBox], labels: Sequence[str] = ()) -> bytes:
    """``image`` with each region outlined in red and, if given, its label
    (``c1``) written at its top left, for the agent and the user to check."""
    from PIL import ImageDraw, ImageFont

    copy = image.convert("RGB")
    draw = ImageDraw.Draw(copy)
    width = max(2, round(max(copy.size) / 400))
    font = ImageFont.load_default(size=max(14, round(max(copy.size) / 60)))
    for region, label in zip(regions, [*labels, *[""] * len(regions)], strict=False):
        x0, y0, x1, y1 = _corners(region)
        draw.rectangle((x0, y0, x1, y1), outline=RED, width=width)
        if label:
            left, top, right, bottom = draw.textbbox((x0, y0), label, font=font)
            pad = width + 2
            draw.rectangle((left, top, right + 2 * pad, bottom + 2 * pad), fill=RED)
            draw.text((x0 + pad, y0 + pad), label, fill="white", font=font)
    return encode_png(copy)


def crop(image: Any, region: BBox) -> bytes:
    """The region of ``image`` as PNG (for reading its text)."""
    return encode_png(image.crop(_corners(region)))


def _corners(region: BBox) -> tuple[int, int, int, int]:
    """The region as whole pixels (x0, y0, x1, y1), grown outward to cover it."""
    return (
        math.floor(region.x),
        math.floor(region.y),
        math.ceil(region.x2),
        math.ceil(region.y2),
    )
