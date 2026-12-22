"""The contact sheet an agent reads a shortlist of exemplars from."""

from __future__ import annotations

import io
import math
from collections.abc import Sequence

from figo.library.store import Exemplar, Library


def contact_sheet(
    library: Library, exemplars: Sequence[Exemplar], *, columns: int = 4, first: int = 1
) -> bytes:
    """The exemplars' figures in a grid, each tagged with its number in the
    list (counting from ``first``), as one PNG an agent can look at in one go."""
    from PIL import Image, ImageDraw, ImageFont

    cell, pad = 400, 12
    rows = max(1, math.ceil(len(exemplars) / columns))
    sheet = Image.new("RGB", (columns * cell, rows * cell), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(28)
    for index, exemplar in enumerate(exemplars):
        x, y = (index % columns) * cell, (index // columns) * cell
        picture = Image.open(library.image_path(exemplar.id)).convert("RGB")
        picture.thumbnail((cell - 2 * pad, cell - 2 * pad - 30))
        sheet.paste(picture, (x + pad, y + pad + 30))
        draw.text(
            (x + pad, y + 4), f"{index + first}. {exemplar.id}", fill="black", font=font
        )
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    return buffer.getvalue()
