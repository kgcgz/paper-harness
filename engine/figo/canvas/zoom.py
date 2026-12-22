"""Zoomed views of one region, for comparing it: enlarged pictures with a
grid in canvas units.

The figure task and the edit tasks all needs the same thing: a region is too
small in the whole picture to see a line's width, an arrowhead, or a corner,
so it is cut out, enlarged, and labeled with a grid whose ticks are the units
the SVG is written in — then two pictures of it (the original and a render,
two attempts) are stacked side by side in that grid, labelled.

The pictures are PNGs cut from the same region, at whatever size their source
gives them; ``pixels_per_unit`` says how many of a picture's pixels one canvas
unit is, which caps the enlargement at :data:`MAX_ZOOM` units per source pixel.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from figo.canvas.geometry import BBox

#: Longest side, in pixels, of the image returned.
SIZE = 1600
#: Most a source pixel is enlarged; past it, enlarging shows only blur.
MAX_ZOOM = 8.0
#: Pixels between two pictures.
GAP = 12
#: Grid lines per region side, about: a step of 1, 2, or 5 times a power of
#: ten giving at least this many.
GRID_LINES = 5
GRID_COLOR = (0, 110, 255, 90)
LABEL_COLOR = (0, 80, 200)
#: Pixels the grid's labels take along a picture's top edge.
LABEL_ROOM = 16


def view(
    pictures: Sequence[tuple[bytes, str]], area: BBox, pixels_per_unit: float
) -> bytes:
    """``pictures`` (PNG crops of ``area``, each with a name) enlarged to one
    size and labeled: side by side when ``area`` is tall, stacked when wide,
    each with grid lines every round number of canvas units (``area`` is in
    canvas units)."""
    from PIL import Image, ImageFont

    opened = [_on_white(data) for data, _ in pictures]
    stacked = area.w >= area.h
    long, short = (area.w, area.h) if stacked else (area.h, area.w)
    # The pictures share the view: the long side fills it, the short sides and
    # the gaps fit within it.
    count = len(opened)
    room = (SIZE - GAP * (count - 1)) / (count * short)
    zoom = min(SIZE / long, room, MAX_ZOOM * pixels_per_unit)
    size = (max(1, round(area.w * zoom)), max(1, round(area.h * zoom)))
    places = (
        [(0, n * (size[1] + GAP)) for n in range(len(opened))]
        if stacked
        else [(n * (size[0] + GAP), 0) for n in range(len(opened))]
    )
    width = size[0] if stacked else len(opened) * size[0] + (len(opened) - 1) * GAP
    height = len(opened) * size[1] + (len(opened) - 1) * GAP if stacked else size[1]
    page = Image.new("RGB", (width, height), "white")
    font = ImageFont.load_default(size=13)
    step = _step(max(area.w, area.h))
    for picture, at, (_, name) in zip(opened, places, pictures, strict=True):
        page.paste(
            _labeled(
                picture.resize(size, Image.Resampling.LANCZOS),
                area,
                zoom,
                step,
                name,
                font,
            ),
            at,
        )
    return _png(page)


def _labeled(
    picture: Any, area: BBox, zoom: float, step: float, name: str, font: Any
) -> Any:
    """``picture`` with the grid over it, ticks labeled in canvas units."""
    from PIL import Image, ImageDraw

    layer = picture.convert("RGBA")
    grid = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(grid)
    for value in _ticks(area.x, area.x2, step):
        x = (value - area.x) * zoom
        draw.line([(x, 0), (x, layer.height)], fill=GRID_COLOR)
        draw.text((x + 2, 1), f"{value:g}", fill=LABEL_COLOR, font=font)
    for value in _ticks(area.y, area.y2, step):
        y = (value - area.y) * zoom
        draw.line([(0, y), (layer.width, y)], fill=GRID_COLOR)
        if y >= LABEL_ROOM:  # clear of the column labels along the top
            draw.text((2, y + 1), f"{value:g}", fill=LABEL_COLOR, font=font)
    draw.text((layer.width - 60, layer.height - 16), name, fill=LABEL_COLOR, font=font)
    return Image.alpha_composite(layer, grid).convert("RGB")


def _step(span: float) -> float:
    """The largest of 1, 2, 5 times a power of ten giving :data:`GRID_LINES`
    lines over ``span``."""
    power = 10 ** math.floor(math.log10(max(span / GRID_LINES, 1e-6)))
    for factor in (5, 2, 1):
        if span / (factor * power) >= GRID_LINES:
            return factor * power
    return power


def _ticks(start: float, end: float, step: float) -> list[float]:
    first = math.ceil(start / step) * step
    return [first + i * step for i in range(int((end - first) / step) + 1)]


def _on_white(data: bytes) -> Any:
    from PIL import Image

    from figo.utils.images import open_rgba

    image = open_rgba(data)
    flat = Image.new("RGB", image.size, "white")
    flat.paste(image, mask=image.getchannel("A"))
    return flat


def _png(image: Any) -> bytes:
    from figo.utils.images import encode_png

    return encode_png(image)
