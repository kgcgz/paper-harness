"""Papers as sections: extract a PDF or read an idea, then serve it to agents.

A paper is extracted once, when its pack is created, and frozen as
``extracted/sections.json``; every later session loads that file, so section
IDs never change. ``extracted/paper.md`` renders the same sections with their
IDs for the agent's file tools, and ``extracted/pages/`` holds one image per
PDF page, so the agent sees figures, tables, and equations too.

Splitting rules for Markdown (ideas, and the Markdown that ``pymupdf4llm``
writes for a PDF): ATX headings (``#`` to ``######``) outside backtick code
fences start sections, and the number of ``#`` is the level. Headed sections
are numbered ``s1``, ``s2``, ... in document order; text before the first
heading becomes ``s0`` (``Front matter``). Text without headings is one
``s1`` section.
"""

from __future__ import annotations

import contextlib
import io
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, cast

from figo.tools.base import ToolResult, tool, tool_error

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
#: Resolution of the page images agents read, in dots per inch.
PAGE_DPI = 150
#: Resolution of crops taken from pages, e.g. a sketch, in dots per inch.
CROP_DPI = 220


@dataclass
class PaperSection:
    """One section of a paper."""

    id: str
    title: str
    level: int
    text: str


@dataclass
class PaperFigure:
    """A figure of a paper that came as LaTeX: its caption, and the files that draw it."""

    #: The number the paper prints ("Fig. 2").
    number: int
    caption: str
    #: ``\\label`` of the figure, e.g. ``fig:architecture``; empty if it has none.
    label: str = ""
    #: Graphics files as the source names them, in order (``Figures/a.pdf``).
    files: list[str] = field(default_factory=list)
    #: ID of the section the figure sits in.
    section: str = ""
    #: The rendered figure, as paths under ``extracted/`` (``figures/fig02.png``),
    #: one per graphics file that could be rendered.
    images: list[str] = field(default_factory=list)
    #: Why a graphics file has no image: left out of a masked run, an EPS file,
    #: or a file the source names but the project lacks. Empty if all rendered.
    missing: str = ""


@dataclass
class PaperAuthor:
    """An author and, where the source says it plainly, their institution."""

    name: str
    affiliation: str = ""


@dataclass
class Paper:
    """A paper split into sections."""

    title: str
    sections: list[PaperSection] = field(default_factory=list)
    #: Number of PDF pages rendered to ``extracted/pages/``; 0 for an idea.
    pages: int = 0
    #: Figures with captions, when the paper came as LaTeX; empty for a PDF or an idea.
    figures: list[PaperFigure] = field(default_factory=list)
    authors: list[PaperAuthor] = field(default_factory=list)

    def outline(self) -> list[dict[str, Any]]:
        """Section IDs, titles, levels, and sizes."""
        return [
            {"id": s.id, "title": s.title, "level": s.level, "chars": len(s.text)}
            for s in self.sections
        ]

    def find(self, key: str) -> PaperSection | None:
        """Find a section by ID, exact title, or title substring (case-insensitive).

        An exact ID or title match is tried first, in section order; the first
        section whose title contains ``key`` is the fallback.
        """
        lowered = key.strip().casefold()
        for section in self.sections:
            if section.id == key or section.title.casefold() == lowered:
                return section
        return next((s for s in self.sections if lowered in s.title.casefold()), None)

    def to_markdown(self) -> str:
        """Render the paper as Markdown for the agent's file tools.

        The title becomes the only level-1 heading, so every section moves one
        level down, and each heading carries its section ID, e.g.
        ``## [s3] Method``. This is a view: it is never parsed back.
        """
        parts = [f"# {self.title}\n"]
        for section in self.sections:
            heading = "#" * min(section.level + 1, 6)
            parts.append(
                f"{heading} [{section.id}] {section.title}\n\n{section.text.strip()}\n"
            )
        return "\n".join(parts)

    def to_dict(self) -> dict[str, Any]:
        """The extraction as JSON, stored as ``extracted/sections.json``."""
        return {
            "title": self.title,
            "pages": self.pages,
            "sections": [asdict(s) for s in self.sections],
            "figures": [asdict(f) for f in self.figures],
            "authors": [asdict(a) for a in self.authors],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Paper:
        """Read back a paper written by :meth:`to_dict`."""
        # ``figures`` and ``authors`` are new: a pack extracted before LaTeX input
        # existed has neither, and reads as a paper without them.
        return cls(
            title=data["title"],
            pages=int(data.get("pages", 0)),
            sections=[PaperSection(**section) for section in data["sections"]],
            figures=[PaperFigure(**figure) for figure in data.get("figures", [])],
            authors=[PaperAuthor(**author) for author in data.get("authors", [])],
        )


def split_markdown(text: str, *, title: str) -> Paper:
    """Cut Markdown at its headings; a section runs to the next heading of any level.

    Args:
        text: The Markdown.
        title: Title to use unless the text opens with a level-1 heading.
    """
    headings = _markdown_headings(text)
    if not headings:
        return Paper(
            title=title, sections=[PaperSection("s1", "Full text", 1, text.strip())]
        )
    # A level-1 heading at the very top is the title (it also stays a section).
    if headings[0][2] == 1 and not text[: headings[0][0]].strip():
        title = headings[0][3]
    sections: list[PaperSection] = []
    if preamble := text[: headings[0][0]].strip():
        sections.append(PaperSection("s0", "Front matter", 1, preamble))
    for index, (_start, body_start, level, heading) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else len(text)
        sections.append(
            PaperSection(f"s{index + 1}", heading, level, text[body_start:end].strip())
        )
    return Paper(title=title, sections=sections)


def _markdown_headings(text: str) -> list[tuple[int, int, int, str]]:
    """Find Markdown headings.

    Returns ``(heading start, body start, level, title)`` tuples; the starts
    are offsets into ``text``. Lines between backtick fences are skipped, so
    ``#`` comments in code blocks are not headings. Emphasis markers around a
    title (``**3 Method**``) are dropped.
    """
    headings = []
    offset = 0
    in_code = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code and (match := _MD_HEADING.match(line.rstrip("\n"))):
            title = match.group(2).replace("**", "").replace("__", "").strip(" *_")
            if title:
                headings.append(
                    (offset, offset + len(line), len(match.group(1)), title)
                )
        offset += len(line)
    return headings


def load_idea(path: Path) -> Paper:
    """Read an idea written as Markdown or plain text."""
    # Undecodable bytes become U+FFFD instead of failing the run.
    text = path.read_text(encoding="utf-8", errors="replace")
    return split_markdown(text, title=path.stem)


@dataclass(frozen=True)
class Mask:
    """A region of one PDF page to remove before the agent sees the paper.

    A run that redraws the paper's own method figure hides it this way
    (``docs/design.md`` §6). ``box`` is ``[left, top, right, bottom]`` as
    fractions of the page width and height, origin at the top left.
    """

    page: int
    box: tuple[float, float, float, float]

    @classmethod
    def parse(cls, text: str) -> Mask:
        """Parse ``PAGE:LEFT,TOP,RIGHT,BOTTOM``, e.g. ``5:0.17,0.11,0.80,0.29``."""
        match = re.fullmatch(r"\s*(\d+)\s*:\s*([\d.,\s]+)", text)
        values = [float(v) for v in match.group(2).split(",")] if match else []
        if not match or len(values) != 4 or not _valid_box(values):
            raise ValueError(
                f"a mask looks like PAGE:LEFT,TOP,RIGHT,BOTTOM with fractions, got {text!r}"
            )
        return cls(int(match.group(1)), tuple(values))  # type: ignore[arg-type]


def _valid_box(values: list[float]) -> bool:
    left, top, right, bottom = values
    return 0 <= left < right <= 1 and 0 <= top < bottom <= 1


def extract_pdf(
    pdf: Path,
    *,
    out_pdf: Path,
    out_dir: Path,
    mask: Mask | None,
    with_text: bool = True,
    pages: bool = True,
) -> Paper:
    """Extract a PDF into sections and page images.

    Args:
        pdf: The original PDF; it is only read.
        out_pdf: Where to keep the PDF the agent may read. With a mask this is
            the redacted copy, so the original figure exists nowhere in the pack.
        out_dir: The pack's ``extracted/`` directory.
        mask: Region to redact first: its text, images, and drawings are removed
            before text extraction and page rendering.
        with_text: Also convert the text to sections. A paper whose text comes
            from its LaTeX source needs only the page images, and the conversion
            is the slow part; the result then has no sections.
        pages: Render one image per page into ``out_dir/pages/``. The poster
            task reads only the text and the figures, so it turns this off.
    """
    # Imported here: PyMuPDF is optional (the ``pdf`` extra).
    try:
        import pymupdf
        import pymupdf4llm
    except ImportError as exc:
        raise RuntimeError(
            "PDF input needs the 'pdf' extra: pip install 'figo[pdf]'"
        ) from exc
    with pymupdf.open(pdf) as document:
        if mask is not None:
            if not 1 <= mask.page <= document.page_count:
                raise ValueError(
                    f"mask page {mask.page} is outside 1..{document.page_count}"
                )
            page = document[mask.page - 1]
            page.add_redact_annot(_page_rect(page, mask.box), fill=(1, 1, 1))
            page.apply_redactions()
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        document.save(out_pdf, garbage=3, deflate=True)
        if pages:
            pages_dir = out_dir / "pages"
            pages_dir.mkdir(parents=True, exist_ok=True)
            digits = len(str(document.page_count))
            for number, page in enumerate(document.pages(), start=1):
                page.get_pixmap(dpi=PAGE_DPI).save(
                    pages_dir / f"p{number:0{digits}d}.png"
                )
        title = (document.metadata or {}).get("title", "").strip()
        count = document.page_count
        if not with_text:
            return Paper(title=title or pdf.stem, pages=count)
        # pymupdf4llm prints parser notes to stdout, which belongs to the CLI's
        # JSON output (and, under pi, to the bridge's protocol).
        with contextlib.redirect_stdout(io.StringIO()):
            markdown = cast(
                str,  # a string, as no ``page_chunks`` is asked for
                pymupdf4llm.to_markdown(document, use_ocr=False, show_progress=False),
            )
    paper = split_markdown(markdown, title=title or pdf.stem)
    if title:
        paper.title = title
    paper.pages = count
    return paper


def pdf_title(pdf: Path) -> str:
    """The title in a PDF's metadata, or an empty string."""
    import pymupdf

    with pymupdf.open(pdf) as document:
        return ((document.metadata or {}).get("title") or "").strip()


def page_image_name(paper: Paper, page: int) -> str:
    """File name of a page image under ``extracted/pages/``."""
    return f"p{page:0{len(str(paper.pages))}d}.png"


def crop_page(
    pdf: Path, *, page: int, box: tuple[float, float, float, float], out: Path
) -> Path:
    """Render a region of a PDF page to a PNG, e.g. a figure used as the sketch."""
    import pymupdf

    if not _valid_box(list(box)):
        raise ValueError(
            f"box must be fractions with left < right and top < bottom, got {box}"
        )
    with pymupdf.open(pdf) as document:
        if not 1 <= page <= document.page_count:
            raise ValueError(f"page {page} is outside 1..{document.page_count}")
        target = document[page - 1]
        pixmap = target.get_pixmap(dpi=CROP_DPI, clip=_page_rect(target, box))
    out.parent.mkdir(parents=True, exist_ok=True)
    pixmap.save(out)
    return out


def _page_rect(page: Any, box: tuple[float, float, float, float]) -> Any:
    """A PyMuPDF rectangle from fractions of the page, origin at the top left."""
    import pymupdf

    rect = page.rect
    left, top, right, bottom = box
    return pymupdf.Rect(
        rect.x0 + left * rect.width,
        rect.y0 + top * rect.height,
        rect.x0 + right * rect.width,
        rect.y0 + bottom * rect.height,
    )


class PaperTools:
    """Read-only access to the task paper.

    The toolkit registers these tools only when the run has a paper.
    """

    def __init__(self, paper: Paper) -> None:
        self._paper = paper

    @tool(readonly=True)
    def paper_outline(self) -> ToolResult:
        """List the paper's sections with IDs, titles, and sizes, its page count, and its figures with their captions and image files."""
        data: dict[str, Any] = {
            "title": self._paper.title,
            "pages": self._paper.pages,
            "sections": self._paper.outline(),
        }
        if self._paper.figures:
            data["figures"] = [
                {
                    "number": figure.number,
                    "section": figure.section,
                    "caption": figure.caption[:240],
                    "images": figure.images,
                    **({"missing": figure.missing} if figure.missing else {}),
                }
                for figure in self._paper.figures
            ]
        return ToolResult(data=data)

    @tool(readonly=True)
    def read_paper(self, section: str, max_chars: int = 20_000) -> ToolResult:
        """Read one paper section by ID (e.g. 's3') or title.

        Args:
            section: Section ID or (partial) title from `paper_outline`.
            max_chars: Maximum characters to return.
        """
        found = self._paper.find(section)
        if found is None:
            # Return the outline so the agent can pick a valid ID next.
            return tool_error(
                "not_found",
                f"no section matches {section!r}",
                outline=self._paper.outline(),
            )
        text = found.text[:max_chars]
        return ToolResult(
            data={
                "id": found.id,
                "title": found.title,
                "text": text,
                "truncated": len(found.text) > max_chars,
            }
        )
