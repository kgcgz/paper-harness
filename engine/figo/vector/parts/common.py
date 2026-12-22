"""What the parts read from the blueprint: a region's pixels, the color
around it, and the pixel operations they share."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from figo.canvas.geometry import BBox

#: Pixels around a region read for its background.
MARGIN = 4
#: Color distance (RGB, 0-255 a channel) past which two pixels differ: well
#: above antialiasing and compression noise, below an outline's contrast.
DIFFERENT = 40.0
#: Weights of a pixel's luminance.
LUMA = (0.299, 0.587, 0.114)


@dataclass(frozen=True)
class Region:
    """A region of the blueprint: its pixels (a float array, y by x by RGB),
    the background around it, and where it starts in the blueprint."""

    pixels: Any
    background: Any
    x: int
    y: int

    @classmethod
    def read(cls, image: Any, box: BBox) -> Region:
        """``box`` of ``image`` (a Pillow image). The background is read on a
        ring :data:`MARGIN` pixels outside it: a box tight on its part has
        none of its own."""
        import numpy as np

        pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
        height, width = pixels.shape[:2]
        x0, y0 = max(0, int(box.x)), max(0, int(box.y))
        x1, y1 = min(width, round(box.x2)), min(height, round(box.y2))
        outer = pixels[
            max(0, y0 - MARGIN) : y1 + MARGIN, max(0, x0 - MARGIN) : x1 + MARGIN
        ]
        return cls(pixels[y0:y1, x0:x1], _border_color(outer), x0, y0)

    def crop(self, x0: int, y0: int, x1: int, y1: int) -> Region:
        """The part of this region from ``(x0, y0)`` to ``(x1, y1)``, in its pixels."""
        return Region(
            self.pixels[y0:y1, x0:x1], self.background, self.x + x0, self.y + y0
        )

    def distance(self) -> Any:
        """Each pixel's color distance from the background."""
        import numpy as np

        return np.linalg.norm(self.pixels - self.background, axis=2)

    def silhouette(self, what: str) -> Any:
        """The pixels unlike the background: what the part draws.

        Raises:
            ValueError: If there are hardly any (``what`` names the part).
        """
        ink = self.distance() > DIFFERENT
        if ink.sum() < 20:
            raise ValueError(f"the region holds no {what}: it is all background")
        return ink


def _border_color(area: Any) -> Any:
    """The most common color on ``area``'s one-pixel border (binned to eight
    levels a channel; the fullest bin's median)."""
    import numpy as np

    border = np.concatenate([area[0], area[-1], area[:, 0], area[:, -1]]).reshape(-1, 3)
    bins = (border // 32).astype(int)
    keys = bins[:, 0] * 64 + bins[:, 1] * 8 + bins[:, 2]
    return np.median(border[keys == np.bincount(keys).argmax()], axis=0)


def edges(pixels: Any) -> Any:
    """Pixels whose color differs from the next pixel right or down: outlines
    and the borders between fills."""
    import numpy as np

    found = np.zeros(pixels.shape[:2], bool)
    found[:, 1:] |= np.linalg.norm(np.diff(pixels, axis=1), axis=2) > DIFFERENT
    found[1:, :] |= np.linalg.norm(np.diff(pixels, axis=0), axis=2) > DIFFERENT
    return found


def luminance(pixels: Any) -> Any:
    import numpy as np

    return pixels @ np.array(LUMA)


def boundaries(labels: Any) -> Any:
    """Pixels of a label image where the label changes from the one before."""
    import numpy as np

    found = np.zeros(labels.shape, bool)
    found[:, 1:] |= labels[:, 1:] != labels[:, :-1]
    found[1:, :] |= labels[1:, :] != labels[:-1, :]
    return found


def grow(mask: Any, steps: int) -> Any:
    """``mask`` dilated by ``steps`` pixels, one 4-neighborhood step at a time."""
    for _ in range(steps):
        grown = mask.copy()
        grown[1:, :] |= mask[:-1, :]
        grown[:-1, :] |= mask[1:, :]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        mask = grown
    return mask


def shrink(labels: Any, steps: int) -> Any:
    """``labels`` with the outer ``steps`` pixels of each labeled area set to 0."""
    import numpy as np

    for _ in range(steps):
        keep = np.ones(labels.shape, bool)
        keep[1:, :] &= labels[1:, :] == labels[:-1, :]
        keep[:-1, :] &= labels[:-1, :] == labels[1:, :]
        keep[:, 1:] &= labels[:, 1:] == labels[:, :-1]
        keep[:, :-1] &= labels[:, :-1] == labels[:, 1:]
        labels = np.where(keep, labels, 0)
    return labels


def stroke_attrs(color: str | None, width: float, scale: Any, extra: str = "") -> str:
    """An outline's SVG attributes in canvas units, or "" for none."""
    from figo.canvas.svg import svg_number

    if color is None:
        return ""
    return f' stroke="{color}" stroke-width="{svg_number(width * scale.mean)}"{extra}'
