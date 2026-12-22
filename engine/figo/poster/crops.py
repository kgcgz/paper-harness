"""A paper's figures, cropped from its PDF pages by their captions.

Ported from Reel's ``paper2assets/scripts/extract_pdf.py`` (MIT): find each
``Figure N:`` caption, cluster the page's raster images and vector drawings,
and take the clusters above the caption, in its column and below the previous
caption of that column. Captions are read from PyMuPDF's text lines instead of
``pdftotext -layout``, so poppler is not needed. One addition: short text lines
touching the figure (axis labels, legends set as text) join it.

All geometry is in PDF points, origin top-left (PyMuPDF's page coordinates).
Tables are skipped; a caption with no graphics above it yields no crop rather
than a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from figo.poster import limits

# A caption starts its line: "Figure 3:", "Fig. 3.", "FIGURE 3 |". A mention in
# running text ("as Figure 3 shows") does not start a line with a delimiter.
CAPTION_RE = re.compile(r"^\s*(?:Figure|Fig\.?)\s*(\d+)\s*[:.|]", re.IGNORECASE)


@dataclass(frozen=True)
class FigureCrop:
    label: str  # "Figure 3"
    page: int  # 1-based
    caption: str
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF points
    png: bytes


@dataclass(frozen=True)
class _Line:
    rect: Any  # pymupdf.Rect
    text: str
    prose: bool  # in a text block holding a line of running text


def crop_figures(pdf: Path, dpi: int = limits.CROP_DPI) -> list[FigureCrop]:
    """Every figure of ``pdf`` whose caption has graphics above it, in page order.

    A label is taken once: the first page whose line starts with it.
    """
    import pymupdf

    crops: list[FigureCrop] = []
    seen: set[str] = set()
    with pymupdf.open(pdf) as doc:
        for index, page in enumerate(doc.pages()):
            for crop in _page_crops(page, index + 1, dpi, seen):
                seen.add(crop.label)
                crops.append(crop)
    return crops


def _page_crops(page: Any, number: int, dpi: int, seen: set[str]) -> list[FigureCrop]:
    import pymupdf

    lines = _text_lines(page)
    captions = []
    for line in lines:
        match = CAPTION_RE.match(line.text)
        label = f"Figure {match.group(1)}" if match else ""
        if match and label not in seen and label not in {c[0] for c in captions}:
            block = _caption_block(line.rect, lines)
            # The block is the union of its lines, so they are the lines it contains.
            text = " ".join(x.text.strip() for x in lines if block.contains(x.rect))
            captions.append((label, re.sub(r"\s+", " ", text).strip(), block))
    if not captions:
        return []
    captions.sort(key=lambda c: c[2].y0)
    columns = _columns(page, lines)
    graphics = _graphic_rects(page)
    sides = [_column_of(block, columns) for _, _, block in captions]
    out = []
    for i, (label, text, block) in enumerate(captions):
        side = sides[i]
        # The band above this caption ends at the previous caption of the same
        # column (a full-width caption blocks every column).
        top = page.rect.y0
        for j in range(i):
            if "full" in (side, sides[j]) or sides[j] == side:
                top = max(top, captions[j][2].y1)
        # Cluster each band on its own, from the graphics centred in it and
        # clipped to it: clustering the whole page lets two stacked figures
        # merge across the caption between them, and then neither is found.
        band = pymupdf.Rect(page.rect.x0, top, page.rect.x1, block.y0)
        inside = [
            r & band for r in graphics
            if top <= (r.y0 + r.y1) / 2 < block.y0
            and _same_column(_column_of(r, columns), side)
        ]  # fmt: skip
        clusters = _cluster(inside, page.rect)
        if not clusters:
            continue
        # The band holds one figure, so its body is the largest cluster; then
        # pull in its sibling panels: any cluster within the panel gap.
        seed = max(clusters, key=lambda c: c.get_area())
        region = pymupdf.Rect(seed)
        rest = [c for c in clusters if c is not seed]
        grown = True
        while grown:
            grown = False
            for c in list(rest):
                if _near(c, region, limits.CROP_PANEL_GAP_PT):
                    region |= c
                    rest.remove(c)
                    grown = True
        region = _with_labels(region, lines, top, block, columns, side)
        pad = limits.CROP_PAD_PT
        clip = pymupdf.Rect(
            max(page.rect.x0, region.x0 - pad),
            max(top, region.y0 - pad),
            min(page.rect.x1, region.x1 + pad),
            min(block.y0 - 1, region.y1 + pad),
        )
        if clip.width < 30 or clip.height < 20:
            continue
        pixmap = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
        out.append(
            FigureCrop(
                label,
                number,
                text,
                (clip.x0, clip.y0, clip.x1, clip.y1),
                pixmap.tobytes("png"),
            )
        )
    return out


def _text_lines(page: Any) -> list[_Line]:
    import pymupdf

    blocks = page.get_text("dict")["blocks"]
    widths = [b["bbox"][2] - b["bbox"][0] for b in blocks if b.get("lines")]
    # Wide reference: a body column is the widest text a paragraph has, so
    # half the page's widest block stands for "about a column".
    column = 0.5 * max(widths, default=page.rect.width)
    out = []
    for block in blocks:
        rows = [
            (pymupdf.Rect(line["bbox"]), "".join(s["text"] for s in line["spans"]))
            for line in block.get("lines", [])
        ]
        rows = [(r, text) for r, text in rows if text.strip()]
        prose = any(_is_prose(r, text, column) for r, text in rows)
        out += [_Line(r, text, prose) for r, text in rows]
    return out


def _is_prose(rect: Any, text: str, column: float) -> bool:
    """Running text, not a figure's labels: by its words, not its width alone.

    Tick labels are wide lines of numbers and legends are short; a sentence has
    six words, or four on a line as wide as most of a column.
    """
    words = len(re.findall(r"[A-Za-z]{3,}", text))
    return words >= 6 or (words >= 4 and rect.width > 0.7 * column)


def _caption_block(header: Any, lines: list[_Line]) -> Any:
    """The caption's header line plus the wrapped lines under it, in its column.

    A wrapped line has the header's height (the caption's font size, within
    1.5 pt) and follows within 60% of a line; the smaller labels of a figure
    right under the caption do neither, so the block does not chain into it.
    """
    import pymupdf

    block = pymupdf.Rect(header)
    size = header.height
    grown = True
    while grown:
        grown = False
        for line in lines:
            r = line.rect
            if r.intersects(block) or CAPTION_RE.match(line.text):
                continue
            if abs(r.height - size) > 1.5 or not -2 <= r.y0 - block.y1 <= 0.6 * size:
                continue
            overlap = min(r.x1, block.x1) - max(r.x0, block.x0)
            if overlap >= 0.5 * min(r.width, block.width):
                block |= r
                grown = True
    return block


def _graphic_rects(page: Any) -> list[Any]:
    """Raster images and vector drawings, without hairlines and page backdrops."""
    import pymupdf

    small = limits.CROP_MIN_GRAPHIC_PT
    area = page.rect.width * page.rect.height
    rects = []
    for image in page.get_images(full=True):
        rects.extend(
            pymupdf.Rect(r)
            for r in page.get_image_rects(image[0])
            if r.width >= small and r.height >= small
        )
    # get_cdrawings: the same paths as get_drawings as plain tuples, several
    # times faster on plots with thousands of marks.
    for drawing in page.get_cdrawings():
        r = pymupdf.Rect(drawing["rect"])
        # A thin rule (one dimension under the minimum) still bounds a plot's
        # axis; only drop what is small both ways.
        if r.width < small and r.height < small:
            continue
        # Drawings mostly off the page (left over outside the crop box) are
        # not part of what the paper shows.
        if (r & page.rect).get_area() < 0.5 * r.get_area():
            continue
        fill = drawing.get("fill")
        white = fill is not None and all(c >= 0.92 for c in fill[:3])
        # A white fill without a stroke paints nothing on a white page; other
        # backdrops spanning much of the page would swallow every figure.
        if white and drawing["type"] == "f":
            continue
        if r.get_area() > 0.40 * area:
            continue
        rects.append(r)
    return rects


def _cluster(rects: list[Any], page_rect: Any) -> list[Any]:
    """Union of rects within the cluster gap of each other, clipped to the page."""
    import pymupdf

    parent = list(range(len(rects)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Sweep in order of left edge: once a rect starts past ``a``'s right edge
    # plus the gap, so do all after it. Plots with thousands of marks stay fast.
    gap = limits.CROP_CLUSTER_GAP_PT
    order = sorted(range(len(rects)), key=lambda i: rects[i].x0)
    for n, i in enumerate(order):
        a = rects[i]
        for j in order[n + 1 :]:
            if rects[j].x0 > a.x1 + gap:
                break
            if _near(a, rects[j], gap):
                parent[root(i)] = root(j)
    groups: dict[int, Any] = {}
    for i, r in enumerate(rects):
        k = root(i)
        groups[k] = groups[k] | r if k in groups else pymupdf.Rect(r)
    out = []
    for g in groups.values():
        g = g & page_rect
        if (
            g.width >= limits.CROP_MIN_GRAPHIC_PT
            and g.height >= limits.CROP_MIN_GRAPHIC_PT
        ):
            out.append(g)
    return out


def _near(a: Any, b: Any, gap: float) -> bool:
    return not (a.x1 + gap < b.x0 or b.x1 + gap < a.x0
                or a.y1 + gap < b.y0 or b.y1 + gap < a.y0)  # fmt: skip


def _columns(page: Any, lines: list[_Line]) -> list[tuple[float, float]]:
    """Text columns as (left, right) from the left edges of body lines.

    One or two columns: peaks of line starts in 5 pt bins holding at least 10%
    of the lines, peaks under 30 pt apart merged (paragraph indents).
    """
    from collections import Counter

    width = page.rect.width
    starts = [int(x.rect.x0) for x in lines if 50 <= x.rect.width <= 0.85 * width]
    whole = [(page.rect.x0, page.rect.x1)]
    if len(starts) < 8:
        return whole
    bins = Counter((x // 5) * 5 for x in starts)
    peaks: list[int] = []
    for p in sorted(x for x, n in bins.items() if n >= 0.10 * len(starts)):
        if not peaks or p - peaks[-1] >= 30:
            peaks.append(p)
    if not peaks:
        return whole
    if len(peaks) > 2:
        peaks = sorted(sorted(peaks, key=lambda x: -bins[x])[:2])
    edges = [*(p - 4 for p in peaks[1:]), page.rect.x1]
    return [
        (float(left), float(right)) for left, right in zip(peaks, edges, strict=True)
    ]


def _column_of(r: Any, columns: list[tuple[float, float]]) -> str:
    """``"col-N"``, or ``"full"`` when it spans the text width or several columns."""
    if len(columns) <= 1 or r.width > 0.75 * (columns[-1][1] - columns[0][0]):
        return "full"
    occupied = []
    for i, (left, right) in enumerate(columns):
        overlap = max(0.0, min(r.x1, right) - max(r.x0, left))
        if overlap > 0.5 * (right - left) or (r.width > 0 and overlap > 0.5 * r.width):
            occupied.append(i)
    if len(occupied) == 1:
        return f"col-{occupied[0]}"
    if occupied:
        return "full"
    middle = (r.x0 + r.x1) / 2
    nearest = min(range(len(columns)), key=lambda i: abs(middle - sum(columns[i]) / 2))
    return f"col-{nearest}"


def _same_column(a: str, b: str) -> bool:
    return "full" in (a, b) or a == b


def _with_labels(region: Any, lines: list[_Line], top: float, caption: Any,
                 columns: list[tuple[float, float]], side: str) -> Any:  # fmt: skip
    """The region grown by the label lines touching it inside its band.

    A label sits in the figure's column and is not in a block of running text:
    a paragraph's short last line still belongs to its paragraph.
    """
    grown = True
    while grown:
        grown = False
        for line in lines:
            r = line.rect
            if region.contains(r) or r.y0 < top - 1 or r.y1 > caption.y0 + 1:
                continue
            if line.prose:
                continue
            if not _same_column(_column_of(r, columns), side):
                continue
            if not _near(r, region, limits.CROP_LABEL_GAP_PT):
                continue
            region |= r
            grown = True
    return region
