"""Make a picture's plain backdrop transparent: the colour around its border.

Two kinds of picture need it: what the image model draws as an isolated
asset (on white, as the prompt asks), and a blueprint crop of one object on
a panel's fill. Either way the backdrop is known: it is the colour that runs
around the picture's border. :func:`clear_background` takes the commonest
border colour and flood-fills from every border pixel of that colour, so only
backdrop connected to the edge goes; white or fill inside the subject (the
white of an eye, the gaps of a grid) stays.

No model, no GPU: Pillow only, milliseconds per picture. On blueprint
crops this beats rembg's ``isnet-general-use`` (which guesses the
salient subject): rembg turned stacks of feature maps half-transparent and
erased a waveform and a grid, while the flood fill keeps all three whole. Its
limit: backdrop enclosed by the subject (between a scatter plot's edges)
keeps its colour. A plot, heatmap, or photo is content edge to edge and is
never cleared; the caller decides.
"""

from __future__ import annotations

from collections import Counter

from figo.utils.images import encode_png, open_rgba

#: Largest per-channel distance from the backdrop colour that still counts as
#: backdrop: above anti-aliasing halos and JPEG-like noise, below the pale
#: fills a subject is drawn in (#e8f0fb on white).
TOLERANCE = 24
#: Border pixels sampled for the backdrop colour and seeded from, every this
#: many pixels along each edge.
BORDER_STEP = 4


def _border(width: int, height: int) -> list[tuple[int, int]]:
    """Every :data:`BORDER_STEP`-th pixel along the four edges."""
    points = [(x, y) for x in range(0, width, BORDER_STEP) for y in (0, height - 1)]
    points += [(x, y) for y in range(0, height, BORDER_STEP) for x in (0, width - 1)]
    return points


def clear_background(png: bytes) -> bytes:
    """``png`` with its backdrop (the border colour, connected to the edge)
    transparent, as RGBA PNG."""
    from PIL import ImageDraw

    image = open_rgba(png)
    seeds = _border(*image.size)
    # The backdrop is the commonest border colour, read in coarse bins so a
    # little noise does not split it.
    bins = Counter(tuple(c // 8 for c in image.getpixel(p)[:3]) for p in seeds)
    backdrop = [c * 8 + 4 for c in bins.most_common(1)[0][0]]
    for seed in seeds:
        r, g, b, a = image.getpixel(seed)
        # A cleared pixel has alpha 0, so each region is filled once.
        if (
            a
            and max(abs(v - w) for v, w in zip((r, g, b), backdrop, strict=True))
            <= TOLERANCE
        ):
            ImageDraw.floodfill(image, seed, (r, g, b, 0), thresh=TOLERANCE)
    return encode_png(image)


def trim(png: bytes, margin: int = 4) -> bytes:
    """``png`` cropped to its visible pixels plus ``margin``, so a placed asset
    fills its box instead of floating in empty space."""
    image = open_rgba(png)
    box = image.getchannel("A").getbbox()
    if box is None:
        return png
    left, top, right, bottom = box
    box = (
        max(0, left - margin),
        max(0, top - margin),
        min(image.width, right + margin),
        min(image.height, bottom + margin),
    )
    return encode_png(image.crop(box))
