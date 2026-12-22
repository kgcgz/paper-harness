"""The browser: rasterize SVG figures, measure them exactly, and print them to PDF.

Figo requires a browser; there is no fallback that estimates geometry
from the source. :class:`Renderer` drives a Chromium-based browser through
Playwright. It prefers Playwright's own pinned Chromium (consistent across
environments), then system Chrome if available.
``FIGO_BROWSER`` selects one explicitly: ``chromium`` (the pinned build,
for reproducible measurements), ``chrome``, or a path to a browser executable.
The browser actually used is reported by :attr:`Renderer.browser_info` and
recorded with every revision.

A renderer owns a browser process: whoever opens one closes it (renderers are
context managers; the CLI opens one per command). Playwright is imported lazily
so the core works without it.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from figo.canvas.geometry import BBox
from figo.canvas.svg import canvas_box, length, parse_tree
from figo.utils.logging import get_logger

logger = get_logger("render")
T = TypeVar("T")

#: Browsers tried in order when none is configured: Playwright's pinned Chromium
#: build (``playwright install chromium``), then system Chrome.
BROWSER_CHANNELS = ("chromium", "chrome")

#: CSS pixels are 1/96 inch; PDF points are 1/72 inch.
PT_PER_PX = 0.75
#: Requests a page may not make: anything off this machine (``_new_page``).
_REMOTE = re.compile(r"^(https?|wss?|ftp):", re.IGNORECASE)
_MEDIABOX = re.compile(
    rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]"
)

#: Resolves once the page's web fonts have loaded (or failed to).
FONTS_READY_JS = "() => document.fonts ? document.fonts.ready.then(() => true) : true"

#: Measures every element tagged with ``ph-idx`` and returns
#: ``{idx: {box, font, ends}}`` in the root's user units (viewBox coordinates):
#:
#: * ``box``: the element's bounding box ``[x, y, w, h]``, mapped from screen
#:   pixels through the inverse of the root's screen CTM, which accounts for
#:   the viewBox scale and any letterboxing. Elements that render nothing
#:   (zero-size boxes, ``display: none``) have no box.
#: * ``font``: for ``<text>``, the smallest computed font size among the element
#:   and its ``<tspan>`` children that hold text, scaled by the element's
#:   transform. CSS rules from ``<style>`` and classes apply, as they render.
#: * ``ends``: for ``line``, ``polyline``, and ``path``, the first and last
#:   point of the drawn geometry with all transforms applied; edge anchoring is
#:   judged on these.
#: * ``pts``: for the same shapes, points along the drawn geometry, about one
#:   every 4 units and at most 400, ends included; the crossing checks follow
#:   these. Sampling by length follows curves and arcs as drawn.
#: * ``paint``: for basic shapes, whether they paint anything: a fill or a
#:   stroke that is not ``none`` or fully transparent, on an element that is
#:   not hidden and has no ancestor at opacity 0. Checks measure an object
#:   with an unpainted frame by what it does paint (``svg._frame_of``).
SVG_PROBE_JS = """
() => {
  const svg = document.documentElement;
  const toRoot = svg.getScreenCTM().inverse();
  const point = (x, y, matrix) => {
    const p = new DOMPoint(x, y).matrixTransform(matrix);
    return [p.x, p.y];
  };
  const ownText = (node) => Array.from(node.childNodes)
    .some((child) => child.nodeType === Node.TEXT_NODE && child.textContent.trim());
  const SHAPES = new Set(['rect', 'circle', 'ellipse', 'polygon', 'path', 'line', 'polyline']);
  const clear = (color) => color === 'none' || /^rgba\\(.*,\\s*0\\)$/.test(color);
  const paints = (el) => {
    const style = getComputedStyle(el);
    if (style.visibility !== 'visible') return false;
    for (let node = el; node && node !== svg.parentNode; node = node.parentElement) {
      if (parseFloat(getComputedStyle(node).opacity) === 0) return false;
    }
    const fill = !clear(style.fill) && parseFloat(style.fillOpacity) > 0;
    const stroke = !clear(style.stroke) && parseFloat(style.strokeWidth) > 0
      && parseFloat(style.strokeOpacity) > 0;
    return fill || stroke;
  };
  // How far, in the path's units, a userSpaceOnUse marker's tip lies past
  // the point it is placed at: (box right - refX) / box width x markerWidth.
  const beyond = (el, prop) => {
    const ref = el.getAttribute(prop) || getComputedStyle(el).getPropertyValue(prop) || '';
    const id = (ref.match(/#([^"')]+)/) || [])[1];
    const marker = id && document.getElementById(id);
    if (!marker || marker.getAttribute('markerUnits') !== 'userSpaceOnUse') return 0;
    const box = (marker.getAttribute('viewBox') || '').split(/[ ,]+/).map(Number);
    const width = parseFloat(marker.getAttribute('markerWidth') || '3');
    const refX = parseFloat(marker.getAttribute('refX') || '0');
    if (box.length !== 4 || !(box[2] > 0)) return 0;
    return Math.max(0, (box[0] + box[2] - refX) / box[2] * width);
  };
  const out = {};
  for (const el of svg.querySelectorAll('[ph-idx]')) {
    const item = {};
    const rect = el.getBoundingClientRect();
    if (rect.width > 0 || rect.height > 0) {
      const [x0, y0] = point(rect.left, rect.top, toRoot);
      const [x1, y1] = point(rect.right, rect.bottom, toRoot);
      item.box = [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)];
    }
    const ctm = typeof el.getScreenCTM === 'function' ? el.getScreenCTM() : null;
    if (ctm && item.box) {
      const local = toRoot.multiply(ctm);
      const scale = Math.sqrt(Math.abs(local.a * local.d - local.b * local.c));
      const tag = el.localName;
      if (SHAPES.has(tag)) item.paint = paints(el);
      if (tag === 'text') {
        const runs = [el, ...el.querySelectorAll('tspan')].filter(ownText);
        const sizes = runs.map((run) => parseFloat(getComputedStyle(run).fontSize));
        if (sizes.length) item.font = Math.min(...sizes) * scale;
      }
      if ((tag === 'line' || tag === 'polyline' || tag === 'path')
          && typeof el.getTotalLength === 'function') {
        const total = el.getTotalLength();
        if (total > 0) {
          // An arrowhead whose tip lies beyond the path's end (its refX short
          // of the marker box's right edge: the compiler stops a line inside
          // its head) moves that end out to the tip, where the arrow ends.
          const tip = (at, back, prop) => {
            const p = el.getPointAtLength(at);
            const q = el.getPointAtLength(Math.min(total, Math.max(0, at + back)));
            const reach = beyond(el, prop);
            const d = Math.hypot(p.x - q.x, p.y - q.y);
            return reach > 0 && d > 0
              ? { x: p.x + (p.x - q.x) / d * reach, y: p.y + (p.y - q.y) / d * reach }
              : p;
          };
          const first = tip(0, 1, 'marker-start');
          const last = tip(total, -1, 'marker-end');
          item.ends = [point(first.x, first.y, local), point(last.x, last.y, local)];
          const count = Math.min(400, Math.max(2, Math.ceil(total / 4) + 1));
          item.pts = [];
          for (let i = 0; i < count; i++) {
            const p = el.getPointAtLength(total * i / (count - 1));
            item.pts.push(point(p.x, p.y, local));
          }
        }
      }
    }
    if (Object.keys(item).length) out[el.getAttribute('ph-idx')] = item;
  }
  return out;
}
"""


@dataclass(frozen=True)
class Measured:
    """Browser measurements of one element, in the root's user units."""

    box: BBox | None = None
    #: Smallest font size of a ``<text>`` element's runs.
    font_size: float | None = None
    #: First and last point of a line-like shape.
    ends: tuple[tuple[float, float], tuple[float, float]] | None = None
    #: Points along a line-like shape, ends included.
    points: tuple[tuple[float, float], ...] | None = None
    #: For basic shapes, whether they paint a fill or a stroke; else ``None``.
    paint: bool | None = None

    @classmethod
    def from_probe(cls, raw: dict[str, Any]) -> Measured:
        ends = raw.get("ends")
        return cls(
            box=BBox.from_list(raw["box"]) if raw.get("box") else None,
            font_size=raw.get("font"),
            ends=(tuple(ends[0]), tuple(ends[1])) if ends else None,
            points=tuple(tuple(p) for p in raw["pts"]) if raw.get("pts") else None,
            paint=raw.get("paint"),
        )


@dataclass
class RenderOutput:
    """Raster and measurements of one render."""

    #: Screenshot at ``scale`` device pixels per CSS px.
    png: bytes | None = None
    #: Element measurements keyed by ``ph-idx``.
    measured: dict[int, Measured] = field(default_factory=dict)
    #: Why the render failed; the other fields are then empty.
    error: str | None = None


@dataclass
class PdfOutput:
    """A source printed to PDF at its canvas size."""

    pdf: bytes | None = None
    #: Page sizes in PDF points, in page order.
    pages: list[tuple[float, float]] = field(default_factory=list)
    #: Canvas size in CSS px that the page was set to.
    canvas: tuple[int, int] | None = None
    error: str | None = None

    def fits_canvas(self, tolerance_pt: float = 1.0) -> bool:
        """Whether the PDF is exactly one page of the canvas size."""
        if self.canvas is None or len(self.pages) != 1:
            return False
        width, height = self.pages[0]
        return (
            abs(width - self.canvas[0] * PT_PER_PX) <= tolerance_pt
            and abs(height - self.canvas[1] * PT_PER_PX) <= tolerance_pt
        )


def pdf_page_sizes(data: bytes) -> list[tuple[float, float]]:
    """Page sizes in points, read from the ``/MediaBox`` of each page.

    Chromium writes one uncompressed ``/MediaBox`` per page and none on the
    page tree, so this simple scan is enough for the PDFs this module prints.
    """
    sizes = []
    for match in _MEDIABOX.finditer(data):
        x0, y0, x1, y1 = (float(value) for value in match.groups())
        sizes.append((round(x1 - x0, 2), round(y1 - y0, 2)))
    return sizes


class Renderer:
    """A Chromium-based browser driven by Playwright.

    All Playwright calls run on one dedicated thread because the sync API is
    bound to the thread that started it, while tool calls arrive on worker
    threads. Every render and print opens a fresh page and closes it
    afterwards.
    """

    def __init__(
        self, *, executable_path: str | None = None, channel: str | None = None
    ) -> None:
        # Explicit arguments win; otherwise FIGO_BROWSER names a channel
        # from BROWSER_CHANNELS or the path of a browser executable.
        choice = os.environ.get("FIGO_BROWSER", "").strip()
        if executable_path is None and channel is None and choice:
            if choice.lower() in BROWSER_CHANNELS:
                channel = choice.lower()
            else:
                executable_path = choice
        self._executable_path = executable_path
        self._channel = channel
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="playwright"
        )
        self._playwright: Any = None
        self._browser: Any = None
        self._browser_info: dict[str, str] | None = None

    @property
    def browser_info(self) -> dict[str, str] | None:
        """Browser name and version once the browser has started."""
        return self._browser_info

    def _call(self, function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run ``function`` on the Playwright thread and wait for its result."""
        return self._executor.submit(function, *args, **kwargs).result()

    def start(self) -> Renderer:
        """Launch the browser now instead of on the first render.

        Raises:
            RuntimeError: If no browser can be launched.
        """
        self._call(self._ensure_browser)
        return self

    def _new_page(self, **options: Any) -> Any:
        """A page that loads only local files and ``data:`` URIs.

        Every http(s) request is aborted. A figure, an icon, or a page is
        untrusted input, and what it renders must not depend on the network:
        icons drawn in Excalidraw name its web fonts by URL, and on a slow
        network waiting for them timed out the icon build's check renders.
        """
        page = self._browser.new_page(**options)
        page.route(_REMOTE, lambda route: route.abort())
        return page

    def _ensure_browser(self) -> None:
        """Start Playwright and the first candidate browser that launches."""
        if self._browser is not None:
            return
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        errors: list[str] = []
        for label, kwargs in self._candidates():
            try:
                self._browser = self._playwright.chromium.launch(**kwargs)
            except Exception as exc:
                # Keep the first line of each error so the final message stays short.
                errors.append(f"{label}: {str(exc).splitlines()[0]}")
                continue
            self._browser_info = {"name": label, "version": self._browser.version}
            logger.info("browser launched: %s %s", label, self._browser.version)
            return
        # Stop the driver so nothing is left running; a later call starts over.
        self._playwright.stop()
        self._playwright = None
        raise RuntimeError(
            "no browser available ("
            + "; ".join(errors)
            + "). Run `playwright install chromium`, install Chrome,"
            " or set FIGO_BROWSER."
        )

    def _candidates(self) -> list[tuple[str, dict[str, Any]]]:
        """Browsers to try, in order, as (label, launch options).

        An explicit executable or channel is the only candidate: a configured
        choice never falls back to another browser.
        """
        if self._executable_path:
            return [("custom", {"executable_path": self._executable_path})]
        names = [self._channel] if self._channel else BROWSER_CHANNELS
        return [
            (name, {} if name == "chromium" else {"channel": name}) for name in names
        ]

    def render_svg(
        self,
        svg_text: str,
        *,
        base_dir: Path,
        scale: float = 1.0,
        rasterize: bool = True,
    ) -> RenderOutput:
        """Render SVG source and measure its annotated elements.

        Args:
            svg_text: SVG source. Only elements carrying ``ph-idx`` (see
                ``canvas.svg.annotate_indices``) are measured.
            base_dir: Directory that relative asset references resolve against.
            scale: Device pixels per CSS px of the screenshot.
            rasterize: Whether to take a screenshot; measuring does not depend on it.
        """
        return self._call(self._render_svg, svg_text, base_dir, scale, rasterize)

    def _render_svg(
        self, svg_text: str, base_dir: Path, scale: float, rasterize: bool
    ) -> RenderOutput:
        self._ensure_browser()
        viewport = svg_viewport(svg_text)
        # Place the file beside the source so relative asset links resolve.
        temporary = base_dir / f".ph-render-{uuid.uuid4().hex}.svg"
        temporary.write_text(svg_text, encoding="utf-8")
        # The viewport is the canvas in CSS px; ``scale`` only sets the pixel
        # density of the screenshot, so measurements do not depend on it.
        page = self._new_page(viewport=viewport, device_scale_factor=scale)
        try:
            page.goto(temporary.as_uri())
            page.wait_for_load_state("load")
            # Web fonts (the figure's @font-face) load after "load"; measuring
            # before they arrive would measure the fallback face.
            page.evaluate(FONTS_READY_JS)
            raw = page.evaluate(SVG_PROBE_JS)
            png = (
                page.screenshot(clip={"x": 0, "y": 0, **viewport})
                if rasterize
                else None
            )
        except Exception as exc:
            # Page failures are reported in the output, not raised.
            return RenderOutput(error=f"{type(exc).__name__}: {exc}")
        finally:
            page.close()
            temporary.unlink(missing_ok=True)
        # JSON object keys arrive as strings.
        measured = {
            int(index): Measured.from_probe(item) for index, item in raw.items()
        }
        return RenderOutput(png=png, measured=measured)

    def screenshot_page(
        self,
        html: str,
        *,
        base_dir: Path,
        width: int,
        height: int,
        ready: str,
        origin: str = "[0, 0]",
        measure: str = "null",
        timeout_ms: int = 30_000,
    ) -> tuple[bytes, Any] | None:
        """Load an HTML page and, once the JavaScript expression ``ready`` is
        true, screenshot ``width`` x ``height`` CSS px of it from the point the
        expression ``origin`` gives (``[x, y]``, page coordinates), with the
        JSON value of the expression ``measure`` taken on the same page;
        ``None`` if the page fails or never gets ready.

        Args:
            base_dir: Where the page is written, so its relative links resolve.
        """

        def shoot(page: Any) -> tuple[bytes, Any]:
            x, y = page.evaluate(origin)
            # full_page: the origin may push the clip past the viewport.
            clip = {"x": x, "y": y, "width": width, "height": height}
            return page.screenshot(clip=clip, full_page=True), page.evaluate(measure)

        return self._call(
            self._on_page, html, base_dir, (width, height), ready, timeout_ms, shoot
        )

    def evaluate_page(
        self,
        html: str,
        expression: str,
        arg: Any = None,
        *,
        base_dir: Path,
        ready: str = "true",
        timeout_ms: int = 30_000,
    ) -> Any:
        """Load an HTML page and, once ``ready`` is true, the JSON value of the
        JavaScript ``expression`` (a function, called with ``arg``); ``None``
        if the page fails or never gets ready.

        Args:
            base_dir: Where the page is written, so its relative links resolve.
        """
        return self._call(
            self._on_page, html, base_dir, (1280, 800), ready, timeout_ms,
            lambda page: page.evaluate(expression, arg),
        )  # fmt: skip

    def _on_page(
        self, html: str, base_dir: Path, size: tuple[int, int], ready: str,
        timeout_ms: int, action: Callable[[Any], T],
    ) -> T | None:  # fmt: skip
        """``action`` on a loaded page that got ready; ``None`` on any failure."""
        self._ensure_browser()
        temporary = base_dir / f".ph-page-{uuid.uuid4().hex}.html"
        temporary.write_text(html, encoding="utf-8")
        width, height = size
        page = self._new_page(viewport={"width": width, "height": height})
        try:
            page.goto(temporary.as_uri())
            page.wait_for_function(ready, timeout=timeout_ms)
            page.evaluate(FONTS_READY_JS)
            return action(page)
        except Exception:
            return None
        finally:
            page.close()
            temporary.unlink(missing_ok=True)

    def print_pdf(
        self,
        path: Path,
        canvas: tuple[int, int] | None = None,
        ready: str = "true",
        timeout_ms: int = 30_000,
    ) -> PdfOutput:
        """Print an SVG or HTML file to a one-page PDF of its canvas size.

        Args:
            path: Source file; relative asset references resolve against its directory.
            canvas: Width and height in CSS px; an SVG's own size when omitted.
                An HTML page (a poster) passes its canvas, and is laid out in a
                viewport of exactly that size.
            ready: JavaScript expression that is true once the page has settled
                (scripts that fit the layout after load), checked after load.
        """
        return self._call(self._print_pdf, path, canvas, ready, timeout_ms)

    def _print_pdf(
        self,
        path: Path,
        canvas: tuple[int, int] | None,
        ready: str,
        timeout_ms: int,
    ) -> PdfOutput:
        self._ensure_browser()
        if canvas is None:
            viewport = svg_viewport(path.read_text(encoding="utf-8"))
        else:
            viewport = {"width": canvas[0], "height": canvas[1]}
        page = self._new_page(viewport=viewport)
        try:
            page.goto(path.resolve().as_uri())
            page.wait_for_load_state("load")
            page.wait_for_function(ready, timeout=timeout_ms)
            page.evaluate(FONTS_READY_JS)
            # Print the layout that was rendered and measured, not print styles.
            page.emulate_media(media="screen")
            # One page of exactly the canvas size with no margins, so the PDF
            # has the geometry of the render (``PdfOutput.fits_canvas`` checks it).
            data = page.pdf(
                width=f"{viewport['width']}px",
                height=f"{viewport['height']}px",
                print_background=True,
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
        except Exception as exc:
            return PdfOutput(error=f"{type(exc).__name__}: {exc}")
        finally:
            page.close()
        return PdfOutput(
            pdf=data,
            pages=pdf_page_sizes(data),
            canvas=(viewport["width"], viewport["height"]),
        )

    def close(self) -> None:
        # Playwright objects must be closed on the thread that created them.
        def shutdown() -> None:
            if self._browser is not None:
                self._browser.close()
            if self._playwright is not None:
                self._playwright.stop()
            self._browser = self._playwright = None

        try:
            self._call(shutdown)
        finally:
            self._executor.shutdown(wait=True)

    def __enter__(self) -> Renderer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def open_renderer() -> Renderer:
    """Start the browser now, so a missing browser fails before any work starts.

    Raises:
        RuntimeError: If Playwright is not installed or no browser launches.
    """
    try:
        import playwright  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "rendering needs the 'render' extra: pip install 'figo[render]'"
        ) from exc
    renderer = Renderer()
    try:
        return renderer.start()
    except Exception:
        renderer.close()
        raise


def svg_viewport(svg_text: str) -> dict[str, int]:
    """Canvas size of an SVG in CSS px: ``width``/``height``, else the viewBox."""
    root = parse_tree(svg_text)
    canvas, _ = canvas_box(root)

    def pixels(value: str | None) -> float | None:
        # Percentages size the SVG relative to the page, not the canvas.
        return None if not value or value.strip().endswith("%") else length(value)

    width = pixels(root.get("width")) or canvas.w or 1024
    height = pixels(root.get("height")) or canvas.h or 768
    return {"width": max(1, round(width)), "height": max(1, round(height))}
