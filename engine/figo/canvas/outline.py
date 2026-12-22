"""Frame outlines read off the blueprint: a regular shape when one fits, else the traced contour.

The image models draw frames of every shape: rectangles and rounded cards
most often, but also trapezoid encoders, hexagons, stacked cards, cylinders.
Rather than enumerating them, :func:`fit_outline` takes the filled silhouette
of a frame, compares it with each regular shape in :data:`TEMPLATES` drawn in
the same box, and keeps the best one that matches closely; anything else is
traced as a polygon. Adding a regular shape is one more template.

All coordinates are pixels of the region given, origin at its top-left.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

#: Overlap (intersection over union) a regular shape needs with the frame's
#: silhouette to stand for it; below, the frame is traced. Antialiasing and
#: the opening that removes arrows cost a regular frame about 1-2%.
FIT_IOU = 0.95
#: Tolerance of the traced polygon, as a share of the contour's perimeter:
#: about 1.5 px on a 250 px frame, which keeps corners and drops pixel steps.
TRACE_TOLERANCE = 0.006
#: How much better a later template must fit to win over an earlier, simpler
#: one: the opening that removes arrows rounds sharp corners a little, so a
#: rectangle fits a slightly rounded card about as well as a sharp one.
SIMPLER = 0.01
#: Corner radii a rounded frame is tried with, as shares of its shorter side.
RADII = (0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5)

#: A template draws a filled shape of size (w, h) into a uint8 mask.
Template = Callable[[Any, int, int], None]


def _rect(mask: Any, w: int, h: int) -> None:
    mask[:h, :w] = 255


def _ellipse(mask: Any, w: int, h: int) -> None:
    import cv2

    cv2.ellipse(mask, ((w / 2, h / 2), (w, h), 0), 255, -1)


def _diamond(mask: Any, w: int, h: int) -> None:
    import cv2
    import numpy as np

    corners = np.array([[w / 2, 0], [w, h / 2], [w / 2, h], [0, h / 2]], np.int32)
    cv2.fillPoly(mask, [corners], 255)


def _rounded(radius: float) -> Template:
    def draw(mask: Any, w: int, h: int) -> None:
        import cv2

        r = max(1, round(radius * min(w, h)))
        mask[r : h - r, :w] = 255
        mask[:h, r : w - r] = 255
        for cx, cy in ((r, r), (w - r - 1, r), (r, h - r - 1), (w - r - 1, h - r - 1)):
            cv2.circle(mask, (cx, cy), r, 255, -1)

    return draw


#: Regular shapes by the name the compiler draws them with, simplest first;
#: the rounded card is tried at several radii.
TEMPLATES: dict[str, list[Template]] = {
    "rect": [_rect],
    "rounded": [_rounded(r) for r in RADII],
    "ellipse": [_ellipse],
    "diamond": [_diamond],
}


@dataclass(frozen=True)
class Outline:
    """A frame's shape: a :data:`TEMPLATES` name, or ``traced`` with its polygon."""

    shape: str
    #: Corners of the traced polygon (``traced`` only), on the outline's
    #: center line, in region pixels.
    points: list[tuple[float, float]] | None = None


def fit_outline(
    ink: Any, *, stroke: float, trace: bool = False, span: float = 0.0
) -> Outline | None:
    """The shape of the frame whose ink (pixels off the color behind it) is ``ink``.

    Args:
        ink: Boolean mask of the region around one frame.
        stroke: The outline's width in pixels; the traced polygon runs along
            its middle, where an SVG stroke puts its geometry.
        trace: Trace even when a regular shape fits.
        span: The share of the region's width and height the silhouette must
            cover. A frame barely off its background (a pale panel on white)
            leaves no silhouette of its own, only its contents', which must
            not pass for its outline.

    Returns:
        ``None`` when the region holds no frame.
    """
    import cv2
    import numpy as np

    silhouette = _silhouette(ink, stroke)
    if silhouette is None:
        return None
    x, y, w, h = cv2.boundingRect(silhouette.astype(np.uint8))
    if w < span * ink.shape[1] or h < span * ink.shape[0]:
        return None
    if not trace:
        best, score = None, 0.0
        target = silhouette[y : y + h, x : x + w]
        for name, templates in TEMPLATES.items():
            for template in templates:
                drawn = np.zeros((h, w), np.uint8)
                template(drawn, w, h)
                iou = _iou(target, drawn > 0)
                if iou > score + (SIMPLER if best else 0.0):
                    best, score = name, iou
        if best is not None and score >= FIT_IOU:
            return Outline(best)
    # Half a stroke in from the silhouette's edge: the outline's center line.
    inner = silhouette.astype(np.uint8) * 255
    if (half := round(stroke / 2)) > 0:
        inner = cv2.erode(inner, np.ones((2 * half + 1, 2 * half + 1), np.uint8))
    contours, _ = cv2.findContours(inner, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    polygon = cv2.approxPolyDP(
        contour, TRACE_TOLERANCE * cv2.arcLength(contour, True), True
    )
    return Outline("traced", [(float(px), float(py)) for px, py in polygon[:, 0]])


def _silhouette(ink: Any, stroke: float) -> Any | None:
    """The frame filled in, without the arrows and text that touch it.

    The largest connected piece of ink is the frame; filling its outer
    contour covers its inside (text, icons, a fill like the background), and
    an opening wider than an arrow but narrower than the frame cuts away the
    arrows attached to it.
    """
    import cv2
    import numpy as np

    mask = ink.astype(np.uint8) * 255
    filled = _largest(
        cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    )
    if filled is None:
        return None
    size = max(5, round(stroke * 3)) | 1  # odd, so the kernel has a center
    if min(filled.shape) <= 3 * size:
        return filled > 0
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    opened = _largest(cv2.morphologyEx(filled, cv2.MORPH_OPEN, kernel))
    return opened > 0 if opened is not None else None


def _largest(mask: Any) -> Any | None:
    """The largest connected piece of ``mask``, filled in; ``None`` when empty."""
    import cv2
    import numpy as np

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    filled = np.zeros_like(mask)
    cv2.drawContours(filled, [max(contours, key=cv2.contourArea)], -1, 255, cv2.FILLED)
    return filled


def _iou(a: Any, b: Any) -> float:
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 0.0
