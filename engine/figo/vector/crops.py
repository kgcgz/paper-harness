"""Crops of the blueprint, cleaned of what the figure draws on its own.

A crop is the blueprint's picture as is, but some of what lies in it the SVG
draws itself: the text it writes (as editable text) and the arrows (as paths).
Left in the crop they would show twice, a little apart. :func:`clean`
removes them and fills the holes from the pixels around them
(``cv2.inpaint``), so a gradient or a texture under a label stays whole
instead of getting a flat patch.

Only the marks themselves go: within a text box, the pixels off its
background; along an arrow's route, the pixels of the arrow's color.
Everything else in the box (a plot under a label, a picture beside an arrow)
stays.
"""

from __future__ import annotations

from typing import Any

from figo.canvas.colors import rgb_color
from figo.canvas.geometry import BBox

#: RGB distance under which a pixel has an arrow's color, and above which a
#: pixel in a text box is ink.
NEAR = 60.0
#: Pixels a mark is grown by, to take its antialiased edge too.
GROW = 2
#: Neighborhood, in pixels, the fill takes its colors from.
RADIUS = 4

#: An arrow in blueprint pixels: route, line width, color (``#rrggbb``).
Stroke = tuple[list[tuple[float, float]], float, str]


def clean(crop: Any, origin: BBox, texts: list[BBox], strokes: list[Stroke]) -> Any:
    """``crop`` (the blueprint's pixels under ``origin``) without the text in
    ``texts`` and the arrows in ``strokes``; all boxes in blueprint pixels."""
    import cv2
    import numpy as np

    image = np.clip(crop, 0, 255).astype(np.uint8)
    mask = np.zeros(image.shape[:2], np.uint8)
    # The crop is clipped to the image, so its origin is too.
    x0, y0 = max(0, int(origin.x)), max(0, int(origin.y))
    for item in texts:
        left, top = max(0, int(item.x) - x0), max(0, int(item.y) - y0)
        right = min(image.shape[1], int(item.x2) - x0 + 1)
        bottom = min(image.shape[0], int(item.y2) - y0 + 1)
        if right <= left or bottom <= top:
            continue
        box = image[top:bottom, left:right].reshape(-1, 3).astype(np.float32)
        background = np.median(box, axis=0)
        ink = np.linalg.norm(box - background, axis=1) > NEAR / 2
        mask[top:bottom, left:right] |= ink.reshape(bottom - top, right - left).astype(
            np.uint8
        )
    for route, width, color in strokes:
        band = np.zeros_like(mask)
        points = np.array([(x - x0, y - y0) for x, y in route], np.int32)
        cv2.polylines(band, [points], False, 1, thickness=max(3, round(width + 4)))
        rgb = np.array(rgb_color(color), np.float32)
        near = np.linalg.norm(image.astype(np.float32) - rgb, axis=2) < NEAR
        mask |= band & near.astype(np.uint8)
    if not mask.any():
        return image
    mask = cv2.dilate(mask * 255, np.ones((2 * GROW + 1, 2 * GROW + 1), np.uint8))
    return cv2.inpaint(image, mask, RADIUS, cv2.INPAINT_TELEA)
