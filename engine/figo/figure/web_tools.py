"""Web research tools shared by the spec and style sessions.

The paper says what the method is; it rarely says how to draw it. Related
papers, project pages, and their figures show how authors drew the same
robots, data, and modules. ``web_search`` looks them up (OpenAlex for papers,
Bing for pages; neither needs a key) and ``web_fetch`` saves a page or image
under ``notes/web/`` and returns its text and its figures (each one's image
URLs and caption, :func:`page_figures`), or the image itself.

These tools give every backend the same way to look, so a run without a shell
can still research. The pi backend may also expose MCP search tools
(``mcp__*``); the ``web-research`` skill tells the agent to use those first
when the run has them.

The parsers and the HTTP layer are apart from the tools: the parsers are pure
functions over a payload, and the transport is injectable, so the tests run
offline.
"""

from __future__ import annotations

import base64
import html
import json
import re
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urljoin, urlparse

import httpx
from pydantic import Field

from figo.figure.pack import Pack
from figo.figure.research import MAX_FETCHES, MAX_SEARCHES, FetchLog
from figo.tools.base import ToolResult, tool, tool_error
from figo.tools.file_tools import IMAGE_SUFFIXES, FileAccess, png_bytes

#: Search endpoints. OpenAlex and Bing answer without a key; the networks figo
#: runs on cannot reach DuckDuckGo or Brave.
OPENALEX_URL = "https://api.openalex.org/works"
BING_URL = "https://cn.bing.com/search"

#: Bing and OpenAlex both refuse a request without a browser-like agent.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120 Safari/537.36"
)
TIMEOUT_S = 30.0
#: Largest answer ``web_fetch`` keeps; a figure or a paper's HTML page fits.
MAX_DOWNLOAD = 20 * 1024 * 1024
#: Longest page text returned to the model; longer pages are cut.
MAX_PAGE_TEXT = 20_000

#: Suffix per content type, for naming a download and reading it back.
_SUFFIXES = {
    "text/html": ".html",
    "application/xhtml+xml": ".html",
    "application/pdf": ".pdf",
    "application/json": ".json",
    "text/plain": ".txt",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
#: Downloads read back to the model as text.
_TEXT_SUFFIXES = (".html", ".txt", ".md", ".json", ".xml")


@dataclass(frozen=True)
class Paper:
    """One OpenAlex work, in the fields a figure researcher needs."""

    title: str
    year: int | None = None
    venue: str | None = None
    url: str | None = None
    pdf: str | None = None


@dataclass(frozen=True)
class Page:
    """One Bing result."""

    title: str
    url: str
    snippet: str = ""


def parse_openalex(payload: dict[str, Any]) -> list[Paper]:
    """The papers in an OpenAlex works answer, in its order."""
    papers = []
    for work in payload.get("results") or []:
        location = work.get("primary_location") or {}
        source = location.get("source") or {}
        papers.append(
            Paper(
                title=(work.get("display_name") or "").strip(),
                year=work.get("publication_year"),
                venue=(source.get("display_name") or None),
                url=location.get("landing_page_url") or work.get("doi") or None,
                pdf=(work.get("best_oa_location") or {}).get("pdf_url"),
            )
        )
    return [paper for paper in papers if paper.title]


_ALGO = re.compile(r'<li class="b_algo".*?</li>', re.DOTALL)
_HEADING = re.compile(r'<h2[^>]*>\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
_SNIPPET = re.compile(r"<p[^>]*>(.*?)</p>", re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")
_SCRIPTS = re.compile(r"(?is)<(script|style)\b.*?</\1>")


def parse_bing(markup: str) -> list[Page]:
    """The results of a Bing search page."""
    pages = []
    for block in _ALGO.findall(markup):
        heading = _HEADING.search(block)
        if heading is None:
            continue
        href, title = heading.groups()
        snippet = _SNIPPET.search(block)
        pages.append(
            Page(
                title=_visible(title),
                url=_unwrap(html.unescape(href)),
                snippet=_visible(snippet.group(1)) if snippet else "",
            )
        )
    return [page for page in pages if page.title and page.url]


def page_text(markup: str) -> str:
    """The visible text of an HTML page, scripts and styles dropped."""
    return _visible(_SCRIPTS.sub(" ", markup))[:MAX_PAGE_TEXT]


@dataclass(frozen=True)
class PageFigure:
    """One figure of a page: its id, its pictures' absolute URLs, its caption."""

    images: list[str]
    caption: str = ""
    id: str | None = None


#: Figures ``web_fetch`` lists per page, and the caption length it keeps.
MAX_FIGURES = 20
MAX_CAPTION = 300
#: An ``<img>`` outside a ``<figure>`` this small (by its width or height
#: attribute, in pixels) is an icon or a logo, not a figure.
MIN_IMAGE_PX = 100


class _FigureParser(HTMLParser):
    """Collects a page's outermost ``<figure>`` elements, and the ``<img>``
    tags outside any figure for pages without them (project pages)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.base: str | None = None
        self.figures: list[dict[str, Any]] = []
        self.loose: list[tuple[str, str]] = []
        self._depth = 0
        self._captions = 0
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "base" and self.base is None and values.get("href"):
            self.base = values["href"]
        elif tag in ("script", "style"):
            self._skip += 1
        elif tag == "figure":
            if self._depth == 0:
                self.figures.append(
                    {"id": values.get("id") or None, "images": [], "caption": []}
                )
            self._depth += 1
        elif tag == "figcaption" and self._depth:
            self._captions += 1
        elif (
            tag == "img" and (src := values.get("src")) and not src.startswith("data:")
        ):
            if self._depth:
                self.figures[-1]["images"].append(src)
            elif all(
                _pixels(values.get(side)) >= MIN_IMAGE_PX
                for side in ("width", "height")
            ):
                self.loose.append((src, values.get("alt", "")))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        elif tag == "figure" and self._depth:
            self._depth -= 1
        elif tag == "figcaption" and self._captions:
            self._captions -= 1

    def handle_data(self, data: str) -> None:
        if self._captions and not self._skip:
            self.figures[-1]["caption"].append(data)


def _pixels(value: str | None) -> float:
    """A width or height attribute in pixels; a missing or relative one passes."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(px)?\s*", value or "")
    return float(match.group(1)) if match else float("inf")


def page_figures(markup: str, url: str) -> list[PageFigure]:
    """The figures of an HTML page fetched from ``url``, in page order, with
    image URLs made absolute (against the page's ``<base>`` when it has one,
    as arXiv's HTML pages do), so ``web_fetch`` can open them. A page without
    ``<figure>`` elements lists its larger ``<img>`` tags with their alt text."""
    parser = _FigureParser()
    parser.feed(markup)
    base = urljoin(url, parser.base) if parser.base else url
    figures = [
        PageFigure(
            images=[urljoin(base, src) for src in figure["images"]],
            caption=_visible(" ".join(figure["caption"]))[:MAX_CAPTION],
            id=figure["id"],
        )
        for figure in parser.figures
        if figure["images"]
    ]
    if not figures:
        figures = [
            PageFigure(images=[urljoin(base, src)], caption=_visible(alt)[:MAX_CAPTION])
            for src, alt in parser.loose
        ]
    return figures[:MAX_FIGURES]


def _visible(fragment: str) -> str:
    """Text with its tags and entities resolved, whitespace collapsed."""
    text = " ".join(html.unescape(_TAGS.sub(" ", fragment)).split())
    # A tag between a word and its punctuation must not leave "page ." behind.
    return re.sub(r"\s+([.,;:!?%)\]}])", r"\1", text)


def _unwrap(href: str) -> str:
    """The page a Bing result links to: its ``/ck/a`` redirect hides it in base64."""
    match = re.search(r"[?&]u=a1([A-Za-z0-9_-]+)", href)
    if match is None:
        return href
    encoded = match.group(1)
    encoded += "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode(encoded).decode("utf-8", "replace")
    except ValueError:
        return href


class _WebError(Exception):
    """A request that failed, or answered something unreadable."""


class WebTools:
    """``web_search`` and ``web_fetch``, writing only under ``notes/web/``.

    With ``log``, each search and fetch is recorded there (the spec session's
    evidence, :mod:`figo.figure.research`) and held to the session's budget;
    the style session looks things up without either.
    """

    def __init__(
        self,
        pack: Pack,
        *,
        transport: httpx.BaseTransport | None = None,
        log: FetchLog | None = None,
    ) -> None:
        self._pack = pack
        self._transport = transport
        self._log = log
        # The style session may write nowhere else; the web notes are still its
        # own scratch space, so the two are separate policies.
        self._access = FileAccess(
            base_dir=pack.root,
            read_roots=(pack.root,),
            write_roots=(pack.notes_dir / "web",),
        )

    @tool(readonly=True)
    def web_search(
        self,
        query: str,
        count: Annotated[int, Field(ge=1, le=20)] = 8,
        kind: Literal["papers", "pages", "all"] = "all",
    ) -> ToolResult:
        """Search the web for related papers and pages. Papers come from OpenAlex, pages from Bing; no API key is needed.

        Args:
            query: What to look for: a method, a baseline, a robot, a kind of data, or a project page.
            count: How many results per source, 1 to 20.
            kind: 'papers', 'pages', or 'all'.
        """
        if self._log is not None:
            if self._log.count("search") >= MAX_SEARCHES:
                return tool_error(
                    "search_budget",
                    f"{MAX_SEARCHES} searches is this session's budget; open the best "
                    "results you have with web_fetch, or write the spec from them.",
                )
            self._log.record("search", query)
        found: dict[str, Any] = {"query": query}
        problems: list[str] = []
        if kind in ("papers", "all"):
            try:
                found["papers"] = [
                    asdict(paper)
                    for paper in parse_openalex(
                        self._json(OPENALEX_URL, {"search": query, "per_page": count})
                    )
                ]
            except _WebError as exc:
                problems.append(f"papers: {exc}")
        if kind in ("pages", "all"):
            try:
                found["pages"] = [
                    asdict(page)
                    for page in parse_bing(
                        self._text(BING_URL, {"q": query, "mkt": "en-US"})
                    )
                ]
            except _WebError as exc:
                problems.append(f"pages: {exc}")
        if problems and len(found) == 1:
            return tool_error("web_failed", "; ".join(problems))
        if problems:
            found["warnings"] = problems
        return ToolResult(data=found)

    @tool
    def web_fetch(self, url: str, name: str = "") -> ToolResult:
        """Download a page or image into notes/web/; a page returns its text and its figures (each one's image URLs and caption, ready for web_fetch), an image is shown.

        Args:
            url: An http or https address.
            name: File name under notes/web/; the URL's own name when omitted.
        """
        if urlparse(url).scheme not in ("http", "https"):
            return tool_error("bad_url", f"not an http or https address: {url}")
        if self._log is not None and self._log.count("fetch") >= MAX_FETCHES:
            return tool_error(
                "fetch_budget",
                f"{MAX_FETCHES} pages is this session's budget; write the spec from "
                "what you opened.",
            )
        try:
            response = self._request(url)
        except _WebError as exc:
            return tool_error("fetch_failed", str(exc))
        body = response.content
        if len(body) > MAX_DOWNLOAD:
            return tool_error("too_large", f"{url}: {len(body)} bytes")
        suffix = _suffix(response, url)
        path = self._save(body, name, url, suffix)
        # Only a page that really came back counts as opened.
        if self._log is not None:
            self._log.record("fetch", url)
        data: dict[str, Any] = {
            "url": url,
            "path": str(path),
            "bytes": len(body),
            "content_type": response.headers.get("content-type", ""),
        }
        if suffix in IMAGE_SUFFIXES:
            return ToolResult(data=data, images=[png_bytes(path)])
        if suffix in _TEXT_SUFFIXES:
            text = page_text(response.text) if suffix == ".html" else response.text
            data["text"] = text[:MAX_PAGE_TEXT]
        if suffix == ".html":
            # The page's figures, so the agent can open one by its URL instead
            # of parsing the saved page itself.
            data["figures"] = [
                asdict(figure)
                for figure in page_figures(response.text, str(response.url))
            ]
        return ToolResult(data=data)

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------

    def _json(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        text = self._text(url, params)
        try:
            return json.loads(text)
        except ValueError as exc:
            raise _WebError(f"{url} did not answer JSON") from exc

    def _text(self, url: str, params: dict[str, Any] | None = None) -> str:
        return self._request(url, params).text

    def _request(
        self, url: str, params: dict[str, Any] | None = None
    ) -> httpx.Response:
        client = httpx.Client(
            timeout=httpx.Timeout(TIMEOUT_S),
            follow_redirects=True,
            transport=self._transport,
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with client:
                response = client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise _WebError(f"{url}: {exc}") from exc
        if response.status_code != 200:
            raise _WebError(f"{url}: HTTP {response.status_code}")
        return response

    # ------------------------------------------------------------------
    # Files
    # ------------------------------------------------------------------

    def _save(self, body: bytes, name: str, url: str, suffix: str) -> Path:
        """Write one download under ``notes/web/``; the name is the agent's or the URL's."""
        stem = _stem(name) or _stem(urlparse(url).path.rsplit("/", 1)[-1]) or "page"
        if not Path(stem).suffix:
            stem += suffix
        path = self._access.resolve(self._pack.notes_dir / "web" / stem, write=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path


def _suffix(response: httpx.Response, url: str) -> str:
    """The file suffix of a download, from its content type, else its URL."""
    media = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if media in _SUFFIXES:
        return _SUFFIXES[media]
    return Path(urlparse(url).path).suffix.lower() or ".bin"


def _stem(text: str) -> str:
    """A file name that stays inside one directory and keeps its suffix."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip(".-")
    return stem[:80]
