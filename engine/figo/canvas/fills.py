"""Depth read off the blueprint: a frame's gradient fill and its drop shadow.

The image models shade cards and panels: a fill that runs from one tint to
another, a soft shadow below and to the right. A flat measured fill loses
that, so the figure looks flatter than its blueprint. These readings are
deliberately coarse, so noise and the text inside a frame never pass for
depth:

* a **gradient** is linear with two stops, along one of eight directions;
  the colors of the frame's first and last fifth along that direction must
  differ clearly, and its middle must sit between them (a texture or a
  picture inside does not);
* a **shadow** is a band of darker pixels along two adjacent outer sides,
  absent on the opposite ones, drawn back as an offset copy of the shape.
  SVG filters would blur it, but Chromium prints filtered content as a
  picture, so the copy stays flat.

Both work on arrays of RGB pixels, origin at the region's top-left.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from figo.canvas.colors import hex_color

#: RGB distance between a gradient's ends below which the fill counts as flat.
GRADIENT_MIN = 12.0
#: Directions tried, as (dx, dy) from the start to the end of the gradient;
#: the opposite four are the same lines read backwards.
DIRECTIONS = ((1, 0), (0, 1), (1, 1), (1, -1))
#: Share of the frame, at each end along the direction, whose median color is
#: that end's stop.
END_BAND = 0.2
#: RGB distance from the frame's fill within which a pixel is fill, not
#: content (text, an icon, a picture), when reading a gradient.
FILL_NEAR = 45.0
#: Pixels outside a frame searched for its shadow, and the least offset that
#: counts as one.
SHADOW_REACH, SHADOW_MIN = 14, 3
#: RGB distance from the background a shadow pixel needs, and that the
#: shadow's color must keep on average.
SHADOW_INK, SHADOW_DARK = 10.0, 18.0


@dataclass(frozen=True)
class Gradient:
    start: str
    end: str
    #: From start to end, each -1, 0, or 1.
    direction: tuple[int, int]

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end, "direction": list(self.direction)}


@dataclass(frozen=True)
class Shadow:
    #: Offset of the shadow's shape from the frame's, in pixels.
    dx: float
    dy: float
    color: str

    def to_dict(self) -> dict[str, Any]:
        return {"dx": round(self.dx, 1), "dy": round(self.dy, 1), "color": self.color}


def gradient(interior: Any, fill: Any) -> Gradient | None:
    """The linear gradient that fills ``interior`` (pixels inside a frame whose
    dominant color is ``fill``), if any. Only pixels near the fill count, so
    what the frame holds does not pass for its shading."""
    import numpy as np

    height, width = interior.shape[:2]
    if height < 8 or width < 8:
        return None
    ys, xs = np.mgrid[0:height, 0:width]
    u, v = xs / max(1, width - 1), ys / max(1, height - 1)
    pixels = interior.reshape(-1, 3)
    near = np.linalg.norm(pixels - fill, axis=1) < FILL_NEAR
    best = None
    for dx, dy in DIRECTIONS:
        # Position along the direction, scaled to 0-1 across the frame.
        t = (dx * u + dy * v).reshape(-1)
        t = (t - t.min()) / max(1e-9, t.max() - t.min())
        bands = [
            near & (t <= END_BAND),
            near & (t >= 1 - END_BAND),
            near & (np.abs(t - 0.5) <= END_BAND / 2),
        ]
        if min(band.sum() for band in bands) < 20:
            continue  # the frame is mostly content: no fill to read
        start, end, middle = (np.median(pixels[band], axis=0) for band in bands)
        spread = float(np.linalg.norm(end - start))
        # A gradient's middle lies between its ends; a picture's need not.
        steady = np.linalg.norm(middle - (start + end) / 2) < spread / 3
        if spread >= GRADIENT_MIN and steady and (best is None or spread > best[0]):
            best = (spread, start, end, (dx, dy))
    if best is None:
        return None
    _, start, end, direction = best
    return Gradient(hex_color(start), hex_color(end), direction)


def shadow(around: Any, background: Any) -> Shadow | None:
    """The drop shadow of a frame, from ``around``: the frame's region grown
    by :data:`SHADOW_REACH` on every side."""
    import numpy as np

    reach = SHADOW_REACH
    inner = around[reach:-reach, reach:-reach]
    if inner.shape[0] < 8 or inner.shape[1] < 8:
        return None

    def depth(band: Any) -> tuple[float, list[Any]]:
        """How far, in pixels, the dark band runs out from the frame: the
        median over profiles across the side, each read outward."""
        lengths, dark = [], []
        for profile in band:
            # Darker than what is behind: a shadow, never a lighter halo.
            off = (np.linalg.norm(profile - background, axis=1) > SHADOW_INK) & (
                profile.sum(axis=1) < background.sum()
            )
            # A band that runs the whole reach is a neighbor, not a shadow.
            run = int(np.argmin(off)) if not off.all() else 0
            lengths.append(run)
            dark.extend(profile[:run])
        return float(np.median(lengths)), dark

    h, w = inner.shape[:2]
    middle = slice(reach + h // 4, reach + 3 * h // 4)
    center = slice(reach + w // 4, reach + 3 * w // 4)
    sides = {
        "right": depth(around[middle, -reach:]),
        "left": depth(around[middle, :reach][:, ::-1]),
        "bottom": depth(around[-reach:, center].transpose(1, 0, 2)),
        "top": depth(around[:reach, center][::-1].transpose(1, 0, 2)),
    }
    dx = sides["right"][0] - sides["left"][0]
    dy = sides["bottom"][0] - sides["top"][0]
    if abs(dx) < SHADOW_MIN and abs(dy) < SHADOW_MIN:
        return None
    dark = [p for side in sides.values() for p in side[1]]
    if not dark:
        return None
    color = np.median(np.array(dark), axis=0)
    if np.linalg.norm(color - background) < SHADOW_DARK:
        return None  # a faint fringe, not a shadow
    return Shadow(dx, dy, hex_color(color))
