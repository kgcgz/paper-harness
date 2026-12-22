"""The figure files of a LaTeX paper: find the graphic a caption points at, and render it.

``\\includegraphics{Figures/arch}`` names a file without its extension, relative
to the project (or to a ``\\graphicspath`` directory), and TeX tries a list of
suffixes in order. This module does the same, with the same preference (a vector
PDF beats a bitmap of the same name), and turns the file into a PNG an agent can
look at:

* a PDF page is rendered at a resolution that gives about :data:`TARGET_PIXELS`
  on its longest side: a vector figure is crisp at any size, but a 4000 pt wide
  plot at a fixed 220 DPI is a 150-megapixel image nobody needs;
* a bitmap is flattened onto white, because a figure with a transparent
  background shows black in many viewers, and shrunk if it is larger than
  :data:`MAX_SIDE`;
* EPS and PostScript are not rendered: they need Ghostscript, which this tool
  does not depend on (``docs/design.md`` §6). The paper's PDF has the figure, so
  the caller reports it and the agent crops it from the page.

Only PyMuPDF is used, as everywhere else in the harness. An image that declares
an absurd size is not defended against beyond the size limits of the archive it
came from (``sources.arxiv``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from figo.sources.tex_project import TexProject
from figo.tools.file_tools import IMAGE_SUFFIXES
from figo.utils.io import write_bytes_atomic

#: Suffixes TeX tries when ``\includegraphics`` names a file without one,
#: in the order pdfLaTeX prefers them.
GRAPHIC_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg")
#: Formats that need Ghostscript (or something else we do not depend on).
UNSUPPORTED_SUFFIXES = (".eps", ".ps", ".svg", ".gif", ".tif", ".tiff", ".bmp")
#: The longest side a rendered PDF figure aims for, in pixels.
TARGET_PIXELS = 2400
#: No figure is rendered larger than this on its longest side.
MAX_SIDE = 4000
#: A small vector figure is still rendered at least this sharply.
MIN_DPI = 150
MAX_DPI = 400

_GRAPHICSPATH = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\}\s*)+)\}")


@dataclass(frozen=True)
class FigureFile:
    """A graphics file a caption points at."""

    #: The name as the source wrote it.
    name: str
    #: The file, inside the project; ``None`` if there is none we can render.
    path: Path | None
    #: Why there is none, when ``path`` is ``None``.
    problem: str = ""


def find_graphic(project: TexProject, name: str) -> FigureFile:
    """The file ``\\includegraphics{name}`` means.

    Looks beside the main file, in the ``\\graphicspath`` directories, and at the
    project root, with and without the suffixes TeX tries; never outside the project.
    """
    name = name.strip()
    root = project.root.resolve()
    extra = [project.base / path for path in _graphics_dirs(project.text)]
    for directory in dict.fromkeys((project.base, *extra, project.root)):
        for suffix in ("", *GRAPHIC_SUFFIXES, *UNSUPPORTED_SUFFIXES):
            candidate = directory / f"{name}{suffix}"
            try:
                found = candidate.is_file() and candidate.resolve().is_relative_to(root)
            except (OSError, ValueError, RuntimeError):
                continue
            if not found:
                continue
            kind = candidate.suffix.lower()
            if kind in GRAPHIC_SUFFIXES:
                return FigureFile(name, candidate.resolve())
            return FigureFile(
                name,
                None,
                f"{candidate.name} is a {kind[1:].upper()} file, which cannot be rendered "
                "without Ghostscript; the paper's PDF has the figure",
            )
    return FigureFile(name, None, f"no file {name!r} in the project")


def _graphics_dirs(text: str) -> list[str]:
    """The directories of ``\\graphicspath{{a/}{b/}}``, as written."""
    match = _GRAPHICSPATH.search(text)
    return re.findall(r"\{([^{}]*)\}", match.group(1)) if match else []


def render_graphic(
    source: Path, destination: Path, *, page: int = 1
) -> tuple[int, int]:
    """Write ``source`` (a PDF, PNG, or JPEG) as an opaque PNG at ``destination``;
    of a PDF, its ``page`` (1-based).

    Returns:
        The image's width and height in pixels.

    Raises:
        ValueError: If the file is not an image this module renders, or is damaged.
    """
    kind = source.suffix.lower()
    if kind == ".pdf":
        pixmap = _render_pdf_page(source, page)
    elif kind in IMAGE_SUFFIXES:
        pixmap = _flatten(source)
    else:
        raise ValueError(f"cannot render {source.name}")
    write_bytes_atomic(destination, pixmap.tobytes("png"))
    return pixmap.width, pixmap.height


def _render_pdf_page(path: Path, number: int = 1):
    """Page ``number`` (1-based) of a PDF as an opaque pixmap sized for reading."""
    import pymupdf

    try:
        with pymupdf.open(path) as document:
            if not 1 <= number <= document.page_count:
                raise ValueError(f"{path.name} has no page {number}")
            page = document[number - 1]
            longest = max(page.rect.width, page.rect.height)
            if longest <= 0:
                raise ValueError(f"{path.name} has an empty page {number}")
            dpi = max(TARGET_PIXELS / longest * 72, MIN_DPI)
            # PyMuPDF takes a whole number of dots per inch and rejects a float.
            dpi = max(1, round(min(dpi, MAX_DPI, MAX_SIDE / longest * 72)))
            return page.get_pixmap(dpi=dpi, alpha=False)
    except (RuntimeError, pymupdf.FileDataError, pymupdf.EmptyFileError) as exc:
        raise ValueError(f"{path.name} is not a readable PDF: {exc}") from exc


def _flatten(path: Path):
    """A bitmap as an opaque pixmap: transparency goes onto white, a huge image is shrunk.

    MuPDF's renderer does the compositing, so every mode (RGBA, palette,
    grayscale with alpha, CMYK JPEG) is handled the same way. The image is
    placed on a page of the output size, and the page is rendered at one pixel
    per point.
    """
    import pymupdf

    try:
        source = pymupdf.Pixmap(str(path))
        width, height = source.width, source.height
        scale = min(1.0, MAX_SIDE / max(width, height))
        with pymupdf.open() as document:
            page = document.new_page(width=width * scale, height=height * scale)
            page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
            page.insert_image(page.rect, filename=str(path))
            return page.get_pixmap(alpha=False)
    except (
        RuntimeError,
        ValueError,
        pymupdf.FileDataError,
        pymupdf.EmptyFileError,
    ) as exc:
        raise ValueError(f"{path.name} is not a readable image: {exc}") from exc
