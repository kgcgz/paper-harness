"""Styles measured from an image's pixels, so the SVG does not guess them.

The agent says *what* is where (``layout.json``); this module reads *how it
looks* off the image: the fill and outline of each frame, its corner radius,
the color and size of text, and the color and width of arrows. Everything is
in blueprint pixels; the compiler scales it to canvas units.

The image model draws with antialiasing and slight noise, so every reading is
a robust statistic over many pixels (a dominant color bin, a median run
length), never a single pixel. Colors are compared by Euclidean distance in
RGB on the 0-255 scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import reduce
from itertools import pairwise
from statistics import mean, median, pstdev
from typing import Any

from figo.canvas.colors import hex_color
from figo.canvas.fills import SHADOW_REACH, Gradient, Shadow, gradient, shadow
from figo.canvas.geometry import BBox
from figo.canvas.outline import fit_outline
from figo.canvas.text_metrics import estimates, is_prose, line_size, stem
from figo.ocr import TextBox
from figo.utils.images import encode_png, open_rgb

#: RGB distance above which a pixel counts as different from a reference
#: color: well above JPEG-like noise and antialiasing tints (about 10-25),
#: well below the contrast of an outline against a pastel fill (100+).
INK = 48.0
#: Widest an arrowhead is read, in shaft widths; wider is not the head. Thin
#: lines carry wide heads: the demo's is 7 shafts wide on a 4-pixel line.
HEAD_MAX = 9.0
#: How far, in pixels, profiles reach across a frame's side, outward and
#: inward. The agent's boxes are typically within a few pixels of the drawn
#: outline at 2K; this covers that and a thick outline.
REACH_OUT, REACH_IN = 12, 16
#: Bounds on the blueprint font's width relative to Arial (see
#: :meth:`Pixels.calibrate`): the image models draw sans-serifs from about
#: 0.8 (condensed) to 1.1 (wide) of Arial's advance.
WIDTH_FACTOR = (0.6, 1.2)
#: Stem thickness, in em, above which a text block is bold: regular faces
#: measure about 0.09-0.11 em (horizontal ink runs, antialiasing excluded),
#: bold ones 0.15 and more.
BOLD_STEM_EM = 0.13
#: Pixels around a frame read with it when its shape is fitted: the color
#: behind it and the outline's antialiased edge.
SHAPE_MARGIN = 6
#: How far a crop looks outward for its frame's outline, as a share of the
#: image's longer side (about 16 px at 2752), and the share of a side the
#: outline must run along (:meth:`Pixels.grow_to_outline`).
OUTLINE_REACH, OUTLINE_SHARE = 0.006, 0.6
#: Pixels in from a frame's box where the band its fill is read from starts
#: and ends.
FILL_BAND = (8, 20)
#: Share of the boxed region a frame's silhouette must span to be read as
#: its shape; less is its contents (:func:`~figo.canvas.outline.fit_outline`).
FRAME_SPAN = 0.8
#: Shortest dash and gap, in pixels, and how much dash lengths may vary
#: (standard deviation over mean): shorter or looser runs are noise, a
#: route drifting off a curved line, not a dashed one.
MIN_DASH, MIN_GAP, DASH_SPREAD = 3.0, 2.0, 0.5
#: Text color when no text pixel stands out: near-black, the figure default.
DEFAULT_TEXT = "#1f1f1f"


#: Where profiles cross each side of a frame, as fractions of its length.
PROFILE_AT = (0.2, 0.35, 0.5, 0.65, 0.8)
#: Profiles (of the 20 around a frame) that must cross an outline for the
#: frame to have one. A solid outline shows on nearly all; a few hits are text
#: or noise; a dashed outline shows on fewer, so the bar is a third.
MIN_OUTLINE_PROFILES = math.ceil(4 * len(PROFILE_AT) / 3)


@dataclass
class FrameStyle:
    """How a node's or a group's frame looks."""

    #: The box snapped to the outline found in the pixels, on the outline's
    #: center line (where an SVG shape with this stroke puts its geometry).
    box: BBox
    fill: str
    #: ``None`` when the frame has no visible outline.
    stroke: str | None
    stroke_width: float
    radius: float
    #: Dash and gap length of a dashed outline, in pixels; ``None`` when solid.
    dash: tuple[float, float] | None = None
    #: The shape to draw: the one asked for, or what ``auto`` resolved to.
    shape: str = "rounded"
    #: Corners of a ``traced`` outline, in blueprint pixels.
    outline: list[tuple[float, float]] | None = None
    #: Depth (:mod:`figo.canvas.fills`); ``None`` when flat.
    gradient: Gradient | None = None
    shadow: Shadow | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "box": self.box.to_list(),
            "shape": self.shape,
            "gradient": self.gradient.to_dict() if self.gradient else None,
            "shadow": self.shadow.to_dict() if self.shadow else None,
            "fill": self.fill,
            "stroke": self.stroke,
            "stroke_width": round(self.stroke_width, 2),
            "radius": round(self.radius, 1),
            "dash": [round(v, 1) for v in self.dash] if self.dash else None,
        }


@dataclass
class TextStyle:
    """The size, weight, and color of the text in a region, from the OCR lines in it."""

    #: Font size in pixels, in the blueprint's own face; ``None`` when no OCR
    #: line lies in the region.
    size: float | None
    color: str
    #: Union of the OCR boxes in the region: where the text block sits.
    block: BBox | None = None
    lines: list[str] = field(default_factory=list)
    bold: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "size": round(self.size, 1) if self.size else None,
            "bold": self.bold,
            "color": self.color,
            "block": self.block.to_list() if self.block else None,
            "lines": self.lines,
        }


@dataclass
class LineStyle:
    color: str
    width: float
    #: Dash and gap length in pixels; ``None`` when solid.
    dash: tuple[float, float] | None = None
    #: The head at the route's end, length along the line and width across,
    #: in pixels (:meth:`Pixels.head`); ``None`` when none was read.
    head: tuple[float, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "color": self.color,
            "width": round(self.width, 2),
            "dash": [round(v, 1) for v in self.dash] if self.dash else None,
            "head": [round(v, 1) for v in self.head] if self.head else None,
        }


class Pixels:
    """An RGB image as a float array (y, x, channel), with the readings the compiler needs."""

    def __init__(self, png: bytes) -> None:
        import numpy as np

        self.array = np.asarray(open_rgb(png), dtype=np.float32)
        self.height, self.width = self.array.shape[:2]
        self.background = self._background()
        #: The blueprint font's width relative to Arial; 1 until
        #: :meth:`calibrate` reads it off the OCR lines.
        self.width_factor = 1.0

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    def _background(self) -> Any:
        """The dominant color of the image's outer 2% border."""
        import numpy as np

        band = max(2, round(min(self.width, self.height) * 0.02))
        a = self.array
        border = np.concatenate(
            [
                a[:band].reshape(-1, 3),
                a[-band:].reshape(-1, 3),
                a[:, :band].reshape(-1, 3),
                a[:, -band:].reshape(-1, 3),
            ]
        )
        return dominant(border)

    def _slice(self, item: BBox) -> Any:
        """The pixels under ``item``, clipped to the image, as a (h, w, 3) array."""
        x0, y0 = max(0, int(item.x)), max(0, int(item.y))
        x1 = min(self.width, math.ceil(item.x2))
        y1 = min(self.height, math.ceil(item.y2))
        return self.array[y0:y1, x0:x1]

    def region(self, item: BBox) -> Any:
        """The pixels under ``item`` as a flat (n, 3) array."""
        return self._slice(item).reshape(-1, 3)

    def content_box(self, item: BBox) -> BBox | None:
        """The box of what is drawn inside ``item``: pixels unlike its dominant color.

        A node drawn without a frame has no visible box; the arrows into it must
        meet the icons, text, and pictures it paints, not the empty layout box
        around them. The blueprint's dominant color in the region is its
        background; everything far enough from it is content.
        """
        import numpy as np

        x0, y0 = max(0, int(item.x)), max(0, int(item.y))
        x1 = min(self.width, math.ceil(item.x2))
        y1 = min(self.height, math.ceil(item.y2))
        block = self.array[y0:y1, x0:x1]
        if block.size == 0:
            return None
        flat = block.reshape(-1, 3)
        background = dominant(flat)
        mask = np.linalg.norm(flat - background, axis=1) > INK
        if not mask.any():
            return None
        ys, xs = np.where(mask.reshape(block.shape[:2]))
        left, top, right, bottom = (
            int(v) for v in (xs.min(), ys.min(), xs.max(), ys.max())
        )
        return BBox(x0 + left, y0 + top, right - left + 1, bottom - top + 1)

    def at(self, x: float, y: float) -> Any | None:
        ix, iy = round(x), round(y)
        if 0 <= ix < self.width and 0 <= iy < self.height:
            return self.array[iy, ix]
        return None

    def grow_to_outline(self, item: BBox) -> BBox:
        """``item`` grown on each side to take in an outline running just outside it.

        A crop drawn tight on a framed picture (a waveform card, a module)
        often stops a pixel or two inside the frame's outline, and the
        figure loses the frame: the node around a picture has no outline of
        its own. Each side looks outward up to :data:`OUTLINE_REACH` of the
        image's longer side for a line parallel to it, one that differs from
        the color beyond it along most of the side, and moves out past it.
        """
        import numpy as np

        reach = max(8, round(OUTLINE_REACH * max(self.width, self.height)))
        edges = {"left": item.x, "top": item.y, "right": item.x2, "bottom": item.y2}
        for side in edges:
            horizontal = side in ("top", "bottom")
            step = -1 if side in ("left", "top") else 1
            # The middle 80% of the side: corners belong to the next side.
            span = (item.x, item.x2) if horizontal else (item.y, item.y2)
            lo, hi = (
                int(span[0] + 0.1 * (span[1] - span[0])),
                int(span[1] - 0.1 * (span[1] - span[0])),
            )
            if hi - lo < 4:
                continue

            def line(offset: int, edge=edges[side], step=step, horizontal=horizontal,
                     lo=lo, hi=hi) -> Any | None:  # fmt: skip
                """The pixels along the side, ``offset`` pixels outward."""
                # The far side's edge is one past its last pixel.
                at = int(edge) + step * offset - (1 if step == 1 else 0)
                if horizontal:
                    return self.array[at, lo:hi] if 0 <= at < self.height else None
                return self.array[lo:hi, at] if 0 <= at < self.width else None

            beyond = line(reach + 2)
            if beyond is None:
                continue
            outside = dominant(beyond)
            found = 0
            for offset in range(reach + 1):
                pixels = line(offset)
                if pixels is None:
                    break
                if (
                    np.linalg.norm(pixels - outside, axis=1) > INK
                ).mean() > OUTLINE_SHARE:
                    found = offset + 1  # one more pixel takes the antialiased edge
            edges[side] += step * found
        return BBox(
            edges["left"], edges["top"],
            edges["right"] - edges["left"], edges["bottom"] - edges["top"],
        )  # fmt: skip

    def crop(self, item: BBox) -> Any:
        """A copy of the pixels under ``item``, clipped to the image."""
        return self._slice(item).copy()

    def crop_png(self, item: BBox) -> bytes:
        from PIL import Image

        return encode_png(Image.fromarray(self._slice(item).astype("uint8")))

    # ------------------------------------------------------------------
    # Frames
    # ------------------------------------------------------------------

    def frame(self, item: BBox, *, shape: str) -> FrameStyle:
        """Fill, outline, shape, and corner radius of the frame the agent boxed at ``item``.

        Each side is crossed by five profiles; along each, the first pixel
        that differs from the background marks the frame's edge, and the run
        of pixels that differ from both the background and the fill is the
        outline. The box snaps to the median edge of each side. ``auto`` and
        ``traced`` shapes are read off the frame's silhouette
        (:func:`~figo.canvas.outline.fit_outline`).
        """
        import numpy as np

        fill = self._fill(item)
        sides = {"left": [], "right": [], "top": [], "bottom": []}
        runs: list[list[Any]] = []
        ink: list[Any] = []
        for side in sides:
            for t in PROFILE_AT:
                edge, run, colors = self._profile(item, side, t, fill)
                # A run as long as the profile is a line running along it (an
                # arrow crossing the frame), not the outline.
                if run >= REACH_OUT + REACH_IN - 2:
                    continue
                if edge is not None:
                    sides[side].append(edge)
                if run:
                    runs.append(colors)
                    ink.extend(colors)
        # Snap only sides where most profiles agree there is an edge.
        x0 = median(sides["left"]) if len(sides["left"]) >= 3 else item.x
        x1 = median(sides["right"]) if len(sides["right"]) >= 3 else item.x2
        y0 = median(sides["top"]) if len(sides["top"]) >= 3 else item.y
        y1 = median(sides["bottom"]) if len(sides["bottom"]) >= 3 else item.y2
        snapped = BBox(x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0))
        has_stroke = len(runs) >= MIN_OUTLINE_PROFILES
        color = dominant(np.array(ink)) if has_stroke else None
        stroke = hex_color(color) if color is not None else None
        width = (
            float(np.median([_coverage(r, color, fill, self.background) for r in runs]))
            if color is not None
            else 0.0
        )
        outline = None
        if shape in ("auto", "traced"):
            shape, outline = self._shape(snapped, width, trace=shape == "traced")
        radius = self._radius(snapped) if shape == "rounded" else 0.0
        dash = self._dash(snapped, fill, width, radius) if has_stroke else None
        # SVG strokes are centered on the shape's geometry, so the frame's box
        # is the outline's center line: half a stroke inside its outer edge.
        center = snapped.inset(width / 2)
        depth = self._depth(snapped, width, fill) if shape != "none" else (None, None)
        return FrameStyle(
            center, hex_color(fill), stroke, width, max(0.0, radius - width / 2),
            dash, shape, outline, *depth,
        )  # fmt: skip

    def _depth(
        self, outer: BBox, stroke: float, fill: Any
    ) -> tuple[Gradient | None, Shadow | None]:
        """The frame's gradient, read inside it away from the outline and the
        corners, and its shadow, read just outside it against the color there."""
        import numpy as np

        corner = 0.12 * min(outer.w, outer.h)
        found = gradient(self._slice(outer.inset(stroke + corner)), fill)
        reach = SHADOW_REACH
        grown = outer.inset(-reach)
        if (
            grown.x < 0
            or grown.y < 0
            or grown.x2 > self.width
            or grown.y2 > self.height
        ):
            return found, None  # no room around the frame to read a shadow in
        around = self._slice(grown)
        ring = np.concatenate([around[:2].reshape(-1, 3), around[-2:].reshape(-1, 3)])
        return found, shadow(around, dominant(ring))

    def _fill(self, item: BBox) -> Any:
        """The frame's fill: the dominant color of a band just inside its edge.

        The middle of a frame holds its contents (a group's member cards, a
        node's text and icons), which can outweigh the fill; the band between
        :data:`FILL_BAND` pixels in from the box (past the outline and a box
        drawn a little off) rarely does. A small frame has no such band and
        reads its middle half.
        """
        import numpy as np

        near, far = FILL_BAND
        if min(item.w, item.h) < 3 * far:
            middle = BBox(
                item.x + item.w / 4, item.y + item.h / 4, item.w / 2, item.h / 2
            )
            return (
                dominant(self.region(middle)) if middle.area >= 1 else self.background
            )
        outer, inner = item.inset(near), item.inset(far)
        block = self._slice(outer)
        x0, y0 = max(0, int(outer.x)), max(0, int(outer.y))
        ys, xs = np.mgrid[0 : block.shape[0], 0 : block.shape[1]]
        band = ~(
            (xs + x0 >= inner.x)
            & (xs + x0 < inner.x2)
            & (ys + y0 >= inner.y)
            & (ys + y0 < inner.y2)
        )
        return dominant(block[band])

    def outline(self, item: BBox) -> list[tuple[float, float]] | None:
        """The traced outline of the largest shape around ``item`` (a block
        arrow, say), in blueprint pixels; ``None`` when nothing is drawn there."""
        return self._shape(item, 1.0, trace=True, span=0.0)[1]

    def _shape(
        self, item: BBox, stroke: float, *, trace: bool, span: float = FRAME_SPAN
    ) -> tuple[str, list[tuple[float, float]] | None]:
        """The frame's shape and, when traced, its polygon in blueprint pixels.

        The ink is read against the color just outside the frame (a group's
        fill for a node inside it), in a margin wide enough for the outline's
        antialiasing; without a silhouette the frame stays a rounded card.
        """
        import numpy as np

        m = SHAPE_MARGIN
        region = BBox(item.x - m, item.y - m, item.w + 2 * m, item.h + 2 * m)
        block = self._slice(region)
        if block.size == 0:
            return "rounded", None
        ring = np.concatenate(
            [block[:m].reshape(-1, 3), block[-m:].reshape(-1, 3),
             block[:, :m].reshape(-1, 3), block[:, -m:].reshape(-1, 3)]
        )  # fmt: skip
        found = fit_outline(
            _ink(block, dominant(ring)), stroke=max(stroke, 1.0), trace=trace,
            span=span,
        )  # fmt: skip
        if found is None:
            return "rounded", None
        if found.points is None:
            return found.shape, None
        x0, y0 = max(0, int(region.x)), max(0, int(region.y))
        return found.shape, [(x0 + px, y0 + py) for px, py in found.points]

    def _dash(
        self, item: BBox, fill: Any, width: float, radius: float
    ) -> tuple[float, float] | None:
        """Dash and gap of an outline, read along the middle of its top and left sides.

        A solid outline covers nearly all of the side; a dashed one alternates
        runs of ink and gaps, whose medians are the dash pattern.
        """
        offset = max(0.0, width / 2 - 0.5)
        lines = [
            [(x, item.y + offset) for x in _span(item.x + radius, item.x2 - radius)],
            [(item.x + offset, y) for y in _span(item.y + radius, item.y2 - radius)],
        ]
        dashes, gaps, inked, total = [], [], 0, 0
        for line in lines:
            marks = []
            for point in line:
                pixel = self.at(*point)
                if pixel is None:
                    continue
                marks.append(
                    _distance(pixel, self.background) > INK
                    and _distance(pixel, fill) > INK
                )
            inked += sum(marks)
            total += len(marks)
            for value, length in _runs(marks)[1:-1]:  # the ends may be cut runs
                (dashes if value else gaps).append(length)
        return _dash_pattern(dashes, gaps, inked, total)

    def _profile(
        self, item: BBox, side: str, t: float, fill: Any
    ) -> tuple[float | None, int, list[Any]]:
        """One profile across a side, from outside in.

        Returns the coordinate where the frame starts (or ``None``), the length
        of the outline run that follows, and the outline's pixel colors.
        """
        if side in ("left", "right"):
            y = item.y + item.h * t
            start = item.x if side == "left" else item.x2
            step = 1 if side == "left" else -1
            points = [(start + step * d, y) for d in range(-REACH_OUT, REACH_IN)]
            coordinate = 0
        else:
            x = item.x + item.w * t
            start = item.y if side == "top" else item.y2
            step = 1 if side == "top" else -1
            points = [(x, start + step * d) for d in range(-REACH_OUT, REACH_IN)]
            coordinate = 1
        edge, run, colors, inside = None, 0, [], False
        for point in points:
            pixel = self.at(*point)
            if pixel is None:
                continue
            off_background = _distance(pixel, self.background) > INK
            if not inside and off_background:
                inside = True
                # The far side of a frame ends after this pixel, not before.
                edge = point[coordinate] + (0 if step == 1 else 1)
            if inside:
                if off_background and _distance(pixel, fill) > INK:
                    run += 1
                    colors.append(pixel)
                elif run:
                    break
                elif _distance(pixel, fill) <= INK:
                    break  # straight into the fill: no outline here
        return edge, run, colors

    def _radius(self, item: BBox) -> float:
        """Corner radius from how far the diagonal runs through background.

        A rounded corner of radius r leaves r(1 - 1/sqrt 2) of background along
        the diagonal before the frame starts, so r = d / (1 - 1/sqrt 2). The
        smallest corner counts: a dashed outline may leave a gap at a corner,
        where the diagonal runs on past the outline.
        """
        distances = []
        limit = int(min(item.w, item.h) / 2)
        corners = (
            (item.x, item.y, 1, 1),
            (item.x2 - 1, item.y, -1, 1),
            (item.x, item.y2 - 1, 1, -1),
            (item.x2 - 1, item.y2 - 1, -1, -1),
        )
        for cx, cy, dx, dy in corners:
            for d in range(limit):
                pixel = self.at(cx + dx * d, cy + dy * d)
                if pixel is not None and _distance(pixel, self.background) > INK:
                    distances.append(d)
                    break
        if not distances:
            return 0.0
        d = min(distances)
        return (
            0.0 if d <= 1 else min(d / (1 - 1 / math.sqrt(2)), min(item.w, item.h) / 2)
        )

    # ------------------------------------------------------------------
    # Text and lines
    # ------------------------------------------------------------------

    def calibrate(self, lines: list[TextBox]) -> None:
        """Read how wide the blueprint's font is relative to Arial.

        Image models draw their own sans-serif, often condensed: on one
        Gemini blueprint its words were 0.83 of Arial's width, so sizes read
        off the width came out 20% small. Per prose line, the width estimate
        over the height estimate is that factor where the OCR box is clean;
        clutter in a box (the row above, a frame's edge) only adds height and
        pulls the ratio down, so the clean lines are the top of the
        distribution, and its 75th percentile is the factor.
        """
        import numpy as np

        ratios = []
        for line in lines:
            if not is_prose(line.text) or (block := self._slice(line.box)).size == 0:
                continue
            # The box is mostly what is behind the text.
            far = _ink(block, dominant(block.reshape(-1, 3)))
            by_height, by_width = estimates(far, line.text)
            if by_height and by_width:
                ratios.append(by_width / by_height)
        if ratios:
            self.width_factor = float(np.clip(np.percentile(ratios, 75), *WIDTH_FACTOR))

    def text(self, lines: list[TextBox], *, behind: Any | None = None) -> TextStyle:
        """Size, weight, and color of the given OCR lines, read against the color ``behind`` them."""
        import numpy as np

        if not lines:
            return TextStyle(None, DEFAULT_TEXT)
        behind = self.background if behind is None else behind
        # Formulas and very short lines say little about the label's size:
        # formulas are typeset on their own, and a two-letter line's ink is
        # mostly bearings and noise. They still count toward the color.
        some_prose = any(is_prose(line.text) for line in lines)
        sizes, stems, ink = [], [], []
        for line in lines:
            block = self._slice(line.box)
            if block.size == 0:
                continue
            far = _ink(block, behind)
            ink.append(block[far])
            if (is_prose(line.text) or not some_prose) and (
                size := line_size(far, line.text, self.width_factor)
            ):
                sizes.append(size)
                if width := stem(far, size):
                    stems.append(width / size)
        # Without ink, fall back to the last OCR box, about 1.3 em tall.
        size = median(sizes) if sizes else lines[-1].box.h / 1.3
        bold = bool(stems) and median(stems) > BOLD_STEM_EM
        stacked = np.concatenate(ink) if ink else np.zeros((0, 3))
        # The darkest third of the text pixels: antialiased edges blend toward
        # the background and would wash the color out.
        if len(stacked) >= 10:
            luminance = stacked @ np.array([0.299, 0.587, 0.114])
            core = stacked[luminance <= np.percentile(luminance, 33)]
            color = hex_color(np.median(core, axis=0))
        else:
            color = DEFAULT_TEXT
        block = reduce(BBox.union, (line.box for line in lines))
        return TextStyle(size, color, block, [line.text for line in lines], bold)

    def line(self, points: list[tuple[float, float]]) -> LineStyle | None:
        """Color and width of an arrow drawn along ``points``.

        Each segment is crossed at three places by a profile perpendicular to
        it; the run of off-background pixels around the route is the line.
        """
        import numpy as np

        runs, ink = [], []
        for (x0, y0), (x1, y1) in pairwise(points):
            length = math.hypot(x1 - x0, y1 - y0)
            if length < 6:
                continue
            nx, ny = -(y1 - y0) / length, (x1 - x0) / length
            for t in (0.3, 0.5, 0.7):
                px, py = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
                samples = [
                    (d, self.at(px + nx * d, py + ny * d)) for d in range(-10, 11)
                ]
                hits = [
                    (d, p)
                    for d, p in samples
                    if p is not None and _distance(p, self.background) > INK
                ]
                if not hits:
                    continue
                # The run around the hit nearest the route; the route the agent
                # gave may be a few pixels off the drawn line.
                center = min(hits, key=lambda item: abs(item[0]))[0]
                run = [(d, p) for d, p in hits if abs(d - center) <= 6]
                if _contiguous([d for d, _ in run]):
                    runs.append([p for _, p in run])
                    ink.extend(runs[-1])
        if not runs:
            return None
        color = dominant(np.array(ink))
        width = median(
            _coverage(run, color, self.background, self.background) for run in runs
        )
        return LineStyle(
            hex_color(color), float(width), self._route_dash(points, color),
            self.head(points, color, float(width)),
        )  # fmt: skip

    def head(
        self, points: list[tuple[float, float]], color: Any, width: float
    ) -> tuple[float, float] | None:
        """The arrowhead at the end of ``points``: (length, width) in pixels.

        Walking back from the tip along the last segment, each step measures
        the run of the line's color across it. The head is the part wider than
        the shaft: its width is the widest run, its length how far back from
        the tip the runs stay wider than 1.25 shaft widths. The agent's tip may
        stop a few pixels short of the drawn one, so the walk starts a little
        beyond it. ``None`` when nothing wider than the shaft is found.
        """
        (x0, y0), (x1, y1) = points[-2], points[-1]
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 6:
            return None
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        reach = int(HEAD_MAX * width / 2) + 2

        def like(x: float, y: float) -> bool:
            # Tighter than INK: a light line's color is near a pale panel's.
            pixel = self.at(x, y)
            return pixel is not None and _distance(pixel, color) < INK / 2

        spans = []
        # Far enough back to pass the head and read some shaft beyond it.
        for step in range(-4, int(min(length, 8 * width + 16))):
            cx, cy = x1 - ux * step, y1 - uy * step
            # The run through the route, grown outward while the color holds.
            if not like(cx, cy):
                spans.append(0)
                continue
            lo = hi = 0
            while lo > -reach and like(cx - uy * (lo - 1), cy + ux * (lo - 1)):
                lo -= 1
            while hi < reach and like(cx - uy * (hi + 1), cy + ux * (hi + 1)):
                hi += 1
            spans.append(hi - lo + 1)
        # From the tip (the first step with ink) back to where the run falls
        # to the shaft's width again; the widest run between is the head's
        # width. A head no wider than 1.4 shafts is none (an open or no head).
        # A frame the tip touches, drawn in the line's color, reads as runs as
        # long as the reach: the head starts past them.
        inked = [i for i, span in enumerate(spans) if 0 < span < HEAD_MAX * width]
        if not inked:
            return None
        tip = inked[0]
        widest = max(range(tip, len(spans)), key=lambda i: spans[i])
        if not 1.4 * width <= spans[widest] < HEAD_MAX * width:
            return None
        base = next(
            (i for i in range(widest, len(spans)) if spans[i] <= 1.25 * width),
            len(spans),
        )
        # The runs read light lines narrow (their antialiased edge falls past
        # the tight color), and the shaft's width came from coverage; so the
        # head is the shaft's width times the head-to-shaft ratio the runs
        # give, both read the same way.
        shaft = sorted(s for s in spans[base:] if s)
        if not shaft:
            return None
        run_width = shaft[len(shaft) // 2]
        ratio = width / run_width
        return float((base - tip) * ratio), float(spans[widest] * ratio)

    def _route_dash(
        self, points: list[tuple[float, float]], color: Any
    ) -> tuple[float, float] | None:
        """Dash and gap along a route, read pixel by pixel in its middle part.

        The route may sit a pixel or two off the drawn line, so each step
        looks at the pixels around it for the line's color; the first and
        last tenth (the frames, the head) are left out.
        """
        steps = [p for a, b in pairwise(points) for p in _along(a, b)]
        steps = steps[len(steps) // 10 : len(steps) - len(steps) // 10]
        marks = [
            any(
                (pixel := self.at(x + dx, y + dy)) is not None
                and _distance(pixel, color) < INK
                for dx in (-2, 0, 2)
                for dy in (-2, 0, 2)
            )
            for x, y in steps
        ]
        runs = _runs(marks)[1:-1]
        dashes = [length for value, length in runs if value]
        gaps = [length for value, length in runs if not value]
        return _dash_pattern(dashes, gaps, sum(marks), len(marks))


def dominant(pixels: Any) -> Any:
    """The most common color: the mean of the pixels near the fullest bin.

    Bins are 8 levels wide per channel, fine enough to tell a group's
    near-white fill from the pastel fills of the nodes inside it; the mean is
    then taken over every pixel within a few levels of that bin, so noise
    that splits a flat color across neighboring bins does not shift it.
    """
    import numpy as np

    if len(pixels) == 0:
        return np.array([255.0, 255.0, 255.0])
    bins = (pixels // 8).astype(np.int32)
    keys = bins[:, 0] * 1024 + bins[:, 1] * 32 + bins[:, 2]
    values, counts = np.unique(keys, return_counts=True)
    top = values[np.argmax(counts)]
    center = pixels[keys == top].mean(axis=0)
    near = pixels[np.linalg.norm(pixels - center, axis=1) <= 12]
    return near.mean(axis=0)


def _coverage(pixels: list[Any], stroke: Any, fill: Any, background: Any) -> float:
    """Width of a run of outline pixels, counting antialiased ones by how much ink they hold.

    A pixel the color of the outline counts 1; one halfway to the fill or the
    background counts about a half. Counting whole pixels makes every
    antialiased outline a pixel or two too thick.
    """
    span = min(_distance(stroke, fill), _distance(stroke, background)) or 1.0
    return sum(max(0.0, min(1.0, 1 - _distance(p, stroke) / span)) for p in pixels)


def _ink(block: Any, behind: Any) -> Any:
    """Which pixels of ``block`` are text: well off the color ``behind`` it."""
    import numpy as np

    return np.linalg.norm(block - behind, axis=2) > INK * 1.5


def _dash_pattern(
    dashes: list[int], gaps: list[int], inked: int, total: int
) -> tuple[float, float] | None:
    """Dash and gap of a line from its runs of ink and gaps: solid when ink
    covers nearly all of it or the runs are too few to be a pattern."""
    if total == 0 or inked / total > 0.85 or len(dashes) < 3 or len(gaps) < 3:
        return None
    dash, gap = float(median(dashes)), float(median(gaps))
    if dash < MIN_DASH or gap < MIN_GAP:
        return None
    if any(pstdev(runs) / mean(runs) > DASH_SPREAD for runs in (dashes, gaps)):
        return None
    return dash, gap


def _along(
    start: tuple[float, float], end: tuple[float, float]
) -> list[tuple[float, float]]:
    """Points one pixel apart from ``start`` to ``end``."""
    length = math.hypot(end[0] - start[0], end[1] - start[1])
    steps = max(1, int(length))
    return [
        (
            start[0] + (end[0] - start[0]) * i / steps,
            start[1] + (end[1] - start[1]) * i / steps,
        )
        for i in range(steps + 1)
    ]


def _span(start: float, end: float) -> list[float]:
    return [start + i for i in range(max(0, int(end - start)))]


def _runs(marks: list[bool]) -> list[tuple[bool, int]]:
    """Runs of equal values: ``[(value, length), ...]``."""
    runs: list[tuple[bool, int]] = []
    for mark in marks:
        if runs and runs[-1][0] == mark:
            runs[-1] = (mark, runs[-1][1] + 1)
        else:
            runs.append((mark, 1))
    return runs


def _distance(a: Any, b: Any) -> float:
    """Euclidean RGB distance of two colors."""
    return math.dist([float(v) for v in a[:3]], [float(v) for v in b[:3]])


def _contiguous(offsets: list[int]) -> bool:
    return bool(offsets) and max(offsets) - min(offsets) + 1 == len(offsets)


#: Colors :func:`colors` names, and the least share of a region one must cover
#: to be named; the color bins are this many levels a channel.
MAX_COLORS = 5
MIN_SHARE = 0.03
COLOR_BIN = 16


def colors(region: Any) -> list[dict[str, Any]]:
    """The main colors of ``region`` (an (n, 3) array): each bin's mean color
    and its share of the pixels, largest first, down to :data:`MIN_SHARE`."""
    import numpy as np

    if not len(region):
        return []
    bins = (region // COLOR_BIN).astype(np.int32)
    keys = bins[:, 0] * 65536 + bins[:, 1] * 256 + bins[:, 2]
    _values, inverse, counts = np.unique(keys, return_inverse=True, return_counts=True)
    found = []
    for index in np.argsort(counts)[::-1][:MAX_COLORS]:
        share = counts[index] / len(region)
        if share < MIN_SHARE:
            break
        mean = region[inverse.ravel() == index].mean(axis=0)
        found.append({"color": hex_color(mean), "share": round(float(share), 2)})
    return found
