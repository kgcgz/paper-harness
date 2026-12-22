"""How full each card of an HTML poster is, measured in the browser (observation
only: :mod:`figo.poster.gate` turns the measurements into findings).

Ported from Reel's ``paper2poster/scripts/utils/slack.py`` (MIT), without its
narration buttons, debug badges, and QR special cases. The poster marks its
parts as Reel's templates do: each card is ``data-measure-role="card"`` with
its id in ``data-section``.

A card's content is the union of its ink, not of its children's boxes: images,
SVGs, table cells, list items, and every text run, walked through all
descendants, so a figure overflowing a wrapper still counts where it paints.
The page is laid out at its canvas size, read from its ``@page { size }`` rule
(px, or inches at 96 px each), as Reel measures it: a viewport of any other size
reflows a poster whose CSS uses viewport units. Declare it in px: inches rarely
come to whole pixels (46.8 in is 4492.8 px), and a poster element rounded to
4494 px then scales itself to the window or spills onto a second PDF page.
Geometry is in CSS px of that page; y grows downward.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from figo.canvas.geometry import BBox
from figo.poster import limits

_PROBE_JS = r"""
() => {
  const INK = new Set(['IMG','SVG','CANVAS','VIDEO','PICTURE','TD','TH','LI',
                       'FIGCAPTION','CODE','PRE']);
  const box = r => ({x: r.left, y: r.top, w: r.width, h: r.height});
  // A union of client rects: elements that paint ink, and text runs measured
  // by Range (a <p>'s own box extends past its last line; its text does not).
  // A box that paints itself: a background colour, or a gradient (tiles often
  // use one over a transparent colour).
  const tinted = s => {
    const bg = s.backgroundColor;
    const colour = !!bg && bg !== 'transparent' && !/rgba\(.*,\s*0\)$/.test(bg);
    return colour || (s.backgroundImage || '').includes('gradient(');
  };
  const inkBox = root => {
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
    const add = rc => {
      if (rc.width === 0 && rc.height === 0) return;
      l = Math.min(l, rc.left); t = Math.min(t, rc.top);
      r = Math.max(r, rc.right); b = Math.max(b, rc.bottom);
    };
    // Ink is what the eye sees as content: images, text, a url() picture (a QR
    // tile, a logo; a gradient is not one), and a tinted box (a stat tile, a
    // callout), except a card's own background. The root counts too: a block
    // that is itself an image has no descendants.
    const inked = n => {
      const s = getComputedStyle(n);
      const picture = (s.backgroundImage || '').includes('url(');
      const box = n.getAttribute('data-measure-role') !== 'card' && tinted(s);
      if (INK.has(n.tagName.toUpperCase()) || picture || box) add(n.getBoundingClientRect());
    };
    inked(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) inked(n);
    const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    for (let n = texts.nextNode(); n; n = texts.nextNode()) {
      if (!n.nodeValue.trim()) continue;
      range.selectNodeContents(n);
      for (const rc of range.getClientRects()) add(rc);
    }
    return l === Infinity ? null : {x: l, y: t, w: r - l, h: b - t};
  };
  return Array.from(document.querySelectorAll('[data-measure-role="card"]')).map(card => {
    const rc = card.getBoundingClientRect();
    const cs = getComputedStyle(card);
    const pad = k => parseFloat(cs['padding' + k]) || 0;
    // The lowest descendant that paints a background or border: a tinted
    // block crossing the padding reads as crowded even when the fill is fine.
    let painted = null;
    card.querySelectorAll('*').forEach(el => {
      const s = getComputedStyle(el);
      const hasBg = tinted(s);
      const border = ['Top','Right','Bottom','Left']
        .some(k => parseFloat(s['border' + k + 'Width']) > 0 && s['border' + k + 'Style'] !== 'none');
      const r = el.getBoundingClientRect();
      if ((hasBg || border) && (r.width || r.height)) painted = Math.max(painted ?? -Infinity, r.bottom);
    });
    // The card's figure: the first image in a <figure> at least the minimum
    // width, at its painted size (object-fit: contain letterboxes inside the box).
    let figure = null;
    for (const img of card.querySelectorAll('figure img')) {
      const r = img.getBoundingClientRect();
      let w = r.width, h = r.height;
      const nw = img.naturalWidth, nh = img.naturalHeight;
      if (nw && nh && w && h && getComputedStyle(img).objectFit === 'contain') {
        if (nw / nh > w / h) h = w * nh / nw; else w = h * nw / nh;
      }
      if (w < MIN_FIGURE_WIDTH) continue;
      figure = {src: img.getAttribute('src') || '', w, h};
      break;
    }
    // Ink cut off by a box that does not show its overflow (the card itself
    // included): what the reader cannot see, however full the card reads.
    // Ink, not scroll size: a last block's bottom margin overflows a box
    // without hiding anything.
    const clipped = [];
    for (const el of [card, ...card.querySelectorAll('*')]) {
      const s = getComputedStyle(el);
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const ink = inkBox(el);
      if (!ink) continue;
      const r = el.getBoundingClientRect();
      const bl = parseFloat(s.borderLeftWidth) || 0, bt = parseFloat(s.borderTopWidth) || 0;
      const br = parseFloat(s.borderRightWidth) || 0, bb = parseFloat(s.borderBottomWidth) || 0;
      const px = Math.max(ink.y + ink.h - (r.bottom - bb), ink.x + ink.w - (r.right - br),
                          (r.top + bt) - ink.y, (r.left + bl) - ink.x);
      if (px <= CLIP_TOLERANCE) continue;
      const cls = (el.getAttribute('class') || '').trim().split(/\s+/)[0];
      clipped.push({element: el.tagName.toLowerCase() + (cls ? '.' + cls : ''),
                    text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40), px,
                    self: el === card});
    }
    // The card's blocks in reading order, through display:contents wrappers
    // (the harness wraps each fragment in one), each with where its ink ends:
    // the slack below the last block is where the card is empty.
    const blocks = [];
    const visit = parent => {
      for (const el of parent.children) {
        if (getComputedStyle(el).display === 'contents') { visit(el); continue; }
        const ink = inkBox(el);
        const cls = (el.getAttribute('class') || '').trim().split(/\s+/)[0];
        blocks.push({element: el.tagName.toLowerCase() + (cls ? '.' + cls : ''),
                     text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 40),
                     top: ink ? ink.y : null, bottom: ink ? ink.y + ink.h : null});
      }
    };
    visit(card);
    // One line of the card's running text, and the smallest text anywhere in it.
    const body = card.querySelector('li, p') || card;
    const bs = getComputedStyle(body);
    const linePx = parseFloat(bs.lineHeight) || 1.45 * parseFloat(bs.fontSize);
    let minFont = null;
    const texts = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    for (let n = texts.nextNode(); n; n = texts.nextNode()) {
      if (!n.nodeValue.trim() || !n.parentElement) continue;
      const size = parseFloat(getComputedStyle(n.parentElement).fontSize);
      if (minFont === null || size < minFont.px)
        minFont = {px: size, text: n.nodeValue.replace(/\s+/g, ' ').trim().slice(0, 40)};
    }
    return {
      id: card.getAttribute('data-section') || '',
      card: box(rc),
      padding: {x: rc.left + pad('Left'), y: rc.top + pad('Top'),
                w: Math.max(0, rc.width - pad('Left') - pad('Right')),
                h: Math.max(0, rc.height - pad('Top') - pad('Bottom'))},
      content: inkBox(card),
      painted_bottom: painted,
      figure,
      clipped,
      blocks,
      line_px: linePx,
      row_gap: parseFloat(cs.rowGap) || 0,
      min_font: minFont,
    };
  });
}
""".replace("MIN_FIGURE_WIDTH", str(limits.FIGURE_MIN_WIDTH_PX)).replace(
    "CLIP_TOLERANCE", str(limits.PADDING_TOLERANCE_PX)
)


@dataclass(frozen=True)
class CardFill:
    """One card, measured; ``content`` is ``None`` for a card with no ink."""

    id: str
    card: BBox
    padding: BBox
    content: BBox | None
    painted_bottom: float | None
    figure: dict[str, Any] | None  # src, painted w and h
    clipped: list[dict[str, Any]]  # element, text, px cut off
    blocks: list[
        dict[str, Any]
    ]  # element, text, top and bottom of its ink (None: none)
    line_px: float  # one line of the card's running text
    row_gap: float  # the card's gap between blocks
    min_font: dict[str, Any] | None  # px and text of the smallest text

    @property
    def full_ratio(self) -> float:
        """How far down the card its ink reaches, as a fraction of its height
        (reported for context; the verdict reads :attr:`slack_px`)."""
        if self.content is None or self.card.h <= 0:
            return 0.0
        return (self.content.y2 - self.card.y) / self.card.h

    @property
    def slack_px(self) -> float:
        """Blank space between the ink and the bottom of the padding box;
        negative when the ink runs into the padding or past the card."""
        bottom = self.content.y2 if self.content else self.padding.y
        return self.padding.y2 - bottom

    @property
    def full_slack_px(self) -> float:
        """The most blank space a FULL card may leave at its bottom."""
        return max(
            limits.FULL_SLACK_LINES * self.line_px,
            limits.FULL_SLACK_FRACTION * self.padding.h,
        )

    @property
    def verdict(self) -> str:
        bottom = self.content.y2 if self.content else self.padding.y
        tolerance = limits.PADDING_TOLERANCE_PX
        if bottom > self.card.y2 + tolerance:
            return "OVERFLOW"
        if self.slack_px < -tolerance:
            return "SPILLAGE"
        if self.slack_px <= self.full_slack_px:
            return "FULL"
        if self.slack_px <= limits.SPARSE_SLACK_FRACTION * self.padding.h:
            return "SPARSE"
        return "EMPTY"

    @property
    def need_px(self) -> float:
        """Content to add (positive) or cut (negative) to land in the middle of
        the FULL band, or 0 inside it.

        The middle, not the near edge: an edit sized to the edge lands on it and
        the next small change tips the card out again.
        """
        if self.verdict == "FULL":
            return 0.0
        return self.slack_px - self.full_slack_px / 2

    @property
    def voids(self) -> list[tuple[dict[str, Any], dict[str, Any], float]]:
        """Blank bands between vertically consecutive inked blocks wider than
        INNER_VOID_LINES lines: (block above, block below, px)."""
        inked = sorted(
            (b for b in self.blocks if b["top"] is not None), key=lambda b: b["top"]
        )
        limit = limits.INNER_VOID_LINES * self.line_px
        out = []
        for above, below in pairwise(inked):
            gap = below["top"] - above["bottom"]
            if gap > limit:
                out.append((above, below, gap))
        return out

    @property
    def last_block(self) -> dict[str, Any] | None:
        """The block whose ink ends lowest: the card's slack sits under it."""
        inked = [b for b in self.blocks if b["bottom"] is not None]
        return max(inked, key=lambda b: b["bottom"]) if inked else None

    @property
    def figure_fill(self) -> float | None:
        """The figure's larger share of the padding box, width or height."""
        if not self.figure or self.padding.w <= 0 or self.padding.h <= 0:
            return None
        return max(self.figure["w"] / self.padding.w, self.figure["h"] / self.padding.h)


# Loaded, then a further 500 ms: templates fit their figures in load and
# resize handlers (Reel's settle step waits the same).
_SETTLED_JS = (
    "document.readyState === 'complete' && "
    "performance.now() - (window.__figoLoaded ??= performance.now()) > 500"
)
_PAGE_SIZE_RE = re.compile(
    r"@page\s*\{[^}]*?size\s*:\s*([\d.]+)(in|px)\s+([\d.]+)(in|px)", re.IGNORECASE
)


@dataclass(frozen=True)
class PosterRender:
    png: bytes  # the whole canvas at 1 px per CSS px
    size: tuple[int, int]  # canvas width and height, CSS px
    cards: list[CardFill]


def canvas_px(html_text: str) -> tuple[int, int]:
    """The canvas size the poster's ``@page`` rule declares, in CSS px.

    Raises:
        ValueError: If the poster declares no size in px or inches.
    """
    match = _PAGE_SIZE_RE.search(html_text)
    if not match:
        raise ValueError("the poster has no @page { size: <W>px <H>px } rule")
    w, w_unit, h, h_unit = match.groups()
    scale = {"px": 1, "in": 96}
    return (
        round(float(w) * scale[w_unit.lower()]),
        round(float(h) * scale[h_unit.lower()]),
    )


def render_poster(renderer: Any, html: Path) -> PosterRender:
    """The poster at ``html`` laid out at its canvas size: its picture and cards.

    Args:
        renderer: A started :class:`figo.canvas.render.Renderer`.

    Raises:
        ValueError: If the poster declares no canvas size.
        RuntimeError: If the page does not load.
    """
    html = html.resolve()  # the page is loaded by file URI, which must be absolute
    text = html.read_text(encoding="utf-8")
    width, height = canvas_px(text)
    shot = renderer.screenshot_page(
        text,
        base_dir=html.parent,
        width=width,
        height=height,
        ready=_SETTLED_JS,
        measure=_PROBE_JS,
    )
    if shot is None:
        raise RuntimeError(f"the poster {html.name} did not load in the browser")
    png, raw = shot
    return PosterRender(png=png, size=(width, height), cards=_cards(raw))


def print_poster(renderer: Any, html: Path) -> Any:
    """The poster at ``html`` printed to a PDF of its canvas size, laid out as
    :func:`render_poster` measures it.

    Returns:
        A :class:`figo.canvas.render.PdfOutput`; ``fits_canvas()`` is the gate's
        check that it is one page of the declared size.

    Raises:
        ValueError: If the poster declares no canvas size.
    """
    canvas = canvas_px(html.read_text(encoding="utf-8"))
    return renderer.print_pdf(html.resolve(), canvas=canvas, ready=_SETTLED_JS)


def _cards(raw: list[dict[str, Any]]) -> list[CardFill]:
    return [
        CardFill(
            id=item["id"],
            card=_bbox(item["card"]),
            padding=_bbox(item["padding"]),
            content=_bbox(item["content"]) if item["content"] else None,
            painted_bottom=item["painted_bottom"],
            figure=item["figure"],
            clipped=item["clipped"],
            blocks=item["blocks"],
            line_px=item["line_px"],
            row_gap=item["row_gap"],
            min_font=item["min_font"],
        )
        for item in raw
    ]


def _bbox(raw: dict[str, float]) -> BBox:
    return BBox(raw["x"], raw["y"], raw["w"], raw["h"])
