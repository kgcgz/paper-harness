"""Render LaTeX math formulas to SVG paths via XeLaTeX + dvisvgm.

:func:`render_formula` takes a LaTeX math expression (without delimiters),
compiles it with XeLaTeX using the chosen font set, and extracts SVG paths with
dvisvgm ``--no-fonts``. Results are cached by hash of (latex, font_set).
The cache lives in ``pack/assets/tex/`` and is reused across runs.
"""

from __future__ import annotations

import hashlib
import html
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from figo.fonts.sets import FontSet, get_font_set
from figo.utils.io import write_text_atomic
from figo.utils.logging import get_logger

logger = get_logger("texrender")

#: XeLaTeX processes :func:`render_formulas` runs at once.
MAX_TEX_JOBS = 6

#: Size, in SVG units, a formula is typeset at (``standalone`` uses 10 pt).
TYPESET_SIZE = 10.0
#: Every id in an embedded fragment starts with ``ph-f<key>-``. The key is that
#: of the formula and its font set, so the gate can tell a typeset formula from
#: a hand-drawn imitation by the ids alone (``figo.vector.gate``).
FORMULA_ID_PREFIX = "ph-f"


def tex_install_hint() -> str:
    """How to install XeLaTeX and dvisvgm on this platform, for error messages."""
    if sys.platform == "darwin":
        return "brew install --cask mactex-no-gui"
    return "apt install texlive-xetex dvisvgm"


def _check_tex_available() -> tuple[bool, str]:
    """Check if xelatex and dvisvgm are available."""
    if not shutil.which("xelatex"):
        return False, f"xelatex not found. Install TeX Live: {tex_install_hint()}"
    if not shutil.which("dvisvgm"):
        return False, f"dvisvgm not found. Install TeX Live: {tex_install_hint()}"
    return True, ""


def tex_available() -> bool:
    """Whether this machine can typeset formulas (XeLaTeX and dvisvgm are installed)."""
    return _check_tex_available()[0]


#: Template for a standalone LaTeX document with one inline math formula.
TEX_TEMPLATE = r"""\documentclass{{standalone}}
\usepackage{{fontspec}}
\usepackage{{unicode-math}}
\usepackage{{xcolor}}
{preamble}
{compat}
\begin{{document}}
${formula}$
\end{{document}}
"""

#: unicode-math ranges that a text font takes over from the math font: upright
#: Latin and Greek letters and digits, and the italic letters, plain and bold.
#: (``\mathbf`` is an alias; the alphabet a range names is ``\mathbfup``.)
_UPRIGHT_LETTERS = r"\mathup/{Latin,latin,Greek,greek,num}"
_ITALIC_LETTERS = r"\mathit/{Latin,latin,Greek,greek}"
_BOLD_LETTERS = r"\mathbfup/{Latin,latin,Greek,greek,num}"
_BOLD_ITALIC_LETTERS = r"\mathbfit/{Latin,latin,Greek,greek}"

#: Commands that papers take from packages the formula document does not load
#: (``bm``, ``bbm``, ``dsfont``), defined in terms of unicode-math. ``\bm`` is
#: bold italic, as the ``bm`` package draws a letter.
TEX_COMPAT = r"""\providecommand{\bm}[1]{\symbfit{#1}}
\providecommand{\mathbbm}[1]{\symbb{#1}}
\providecommand{\mathds}[1]{\symbb{#1}}"""


def font_preamble(font_set: FontSet) -> str:
    """The ``fontspec`` and ``unicode-math`` lines that set up ``font_set``.

    A set with ``letters_font`` draws the letters and digits of formulas in that
    text font and keeps the math font for symbols, operators, and the
    calligraphic and blackboard alphabets: variables then match the figure's
    own labels instead of a serif math italic.
    """
    faces = {
        "BoldFont": font_set.bold_font,
        "ItalicFont": font_set.italic_font,
        "BoldItalicFont": font_set.bold_italic_font,
    }
    options = ",".join(f"{key}={value}" for key, value in faces.items() if value)
    lines = [
        rf"\setmainfont{f'[{options}]' if options else ''}{{{font_set.text_font}}}",
        rf"\setmathfont{{{font_set.math_font}}}",
    ]
    if font_set.letters_font:
        italic = font_set.letters_italic_font or font_set.letters_font
        lines += [
            rf"\setmathfont[range={{{_UPRIGHT_LETTERS}}}]{{{font_set.letters_font}}}",
            rf"\setmathfont[range={{{_ITALIC_LETTERS}}}]{{{italic}}}",
        ]
        if font_set.letters_bold_font:
            bold_italic = (
                font_set.letters_bold_italic_font or font_set.letters_bold_font
            )
            lines += [
                rf"\setmathfont[range={{{_BOLD_LETTERS}}}]{{{font_set.letters_bold_font}}}",
                rf"\setmathfont[range={{{_BOLD_ITALIC_LETTERS}}}]{{{bold_italic}}}",
            ]
    return "\n".join(lines)


@dataclass
class FormulaResult:
    """SVG fragment of one rendered formula."""

    #: SVG source with only paths and defs (no text elements).
    svg: str
    #: Bounding box in SVG units: (x, y, width, height).
    bbox: tuple[float, float, float, float]
    #: Error message if rendering failed, None otherwise.
    error: str | None = None
    #: Identifies the formula and font set (``formula_key``); its fragment ids start with it.
    key: str = ""


def normalize_latex(latex: str) -> str:
    """A formula with runs of whitespace collapsed, so equal formulas compare equal."""
    return re.sub(r"\s+", " ", latex).strip()


def formula_key(latex: str, font_set: FontSet | str | None = None) -> str:
    """Hash of a formula and the preamble it is compiled with.

    It covers the preamble, not just the set's name, so changing a set can
    never serve a formula compiled with its old definition. It names the cache
    file and prefixes the ids of the fragment (:data:`FORMULA_ID_PREFIX`).
    """
    font = font_set if isinstance(font_set, FontSet) else get_font_set(font_set)
    text = f"{normalize_latex(latex)}\x00{font_preamble(font)}\x00{TEX_COMPAT}"
    return hashlib.sha256(text.encode()).hexdigest()[:16]


_ID_ATTRIBUTE = re.compile(r"""(?<![\w:-])(id=)(['"])([^'"]+)\2""")
_HREF_ATTRIBUTE = re.compile(r"""(href=)(['"])#([^'"]+)\2""")
_URL_REFERENCE = re.compile(r"url\(#([^)]+)\)")


def _namespace_ids(svg_text: str, prefix: str) -> str:
    """Prefix every element id and every reference to one.

    The prefix is what the gate looks for (:data:`FORMULA_ID_PREFIX`): it tells
    a formula typeset by ``render_formula`` from one imitated with ``<text>``.
    It also keeps two fragments of one SVG from sharing ids. dvisvgm names a
    glyph ``g<font>-<code>``; I could not make two different glyphs collide on
    one name, but the font number depends on the fonts a compilation meets, so
    I cannot rule it out either, and a collision would draw one formula with
    the other's letters without any error.
    """
    svg_text = _ID_ATTRIBUTE.sub(
        lambda m: f"{m[1]}{m[2]}{prefix}{m[3]}{m[2]}", svg_text
    )
    svg_text = _HREF_ATTRIBUTE.sub(
        lambda m: f"{m[1]}{m[2]}#{prefix}{m[3]}{m[2]}", svg_text
    )
    return _URL_REFERENCE.sub(lambda m: f"url(#{prefix}{m[1]})", svg_text)


def render_formula(
    latex: str,
    *,
    font_set: FontSet | str | None = None,
    cache_dir: Path | None = None,
) -> FormulaResult:
    """Render a LaTeX math expression to an SVG fragment.

    Args:
        latex: LaTeX math source (without ``$`` delimiters), e.g. ``\\hat{x}_{t}``.
        font_set: Font set name or instance; defaults to the global default.
        cache_dir: Where to cache rendered formulas; defaults to ``.texcache``
            in the working directory.

    Returns:
        The SVG fragment and its bounding box, or an error.
    """
    # Resolve font set and cache directory
    if isinstance(font_set, str) or font_set is None:
        font_set = get_font_set(font_set)
    cache_dir = (cache_dir or Path.cwd() / ".texcache").resolve()  # Use absolute path
    cache_dir.mkdir(parents=True, exist_ok=True)

    preamble = font_preamble(font_set)
    key = formula_key(latex, font_set)
    svg_path = cache_dir / f"{key}.svg"

    # Return cached result if available
    if svg_path.is_file():
        logger.debug("cache hit: %s", key)
        return _parse_svg(svg_path.read_text(encoding="utf-8"), key)

    # Generate LaTeX source
    logger.debug("rendering: %s", latex[:60])
    tex_source = TEX_TEMPLATE.format(
        preamble=preamble, compat=TEX_COMPAT, formula=latex
    )

    tex_file = cache_dir / f"{key}.tex"
    write_text_atomic(tex_file, tex_source)

    # Check if TeX is available
    tex_ok, tex_error = _check_tex_available()
    if not tex_ok:
        return FormulaResult(svg="", bbox=(0, 0, 0, 0), error=tex_error)

    try:
        # Step 1: XeLaTeX compiles .tex → .xdv (no PDF)
        try:
            subprocess.run(
                [
                    "xelatex",
                    "-no-pdf",
                    "-interaction=nonstopmode",
                    f"-output-directory={cache_dir}",
                    str(tex_file),
                ],
                cwd=cache_dir,
                capture_output=True,
                timeout=30.0,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            log = (exc.stdout or b"").decode("utf-8", errors="replace")
            log += (exc.stderr or b"").decode("utf-8", errors="replace")
            return FormulaResult(
                svg="", bbox=(0, 0, 0, 0), error=f"XeLaTeX failed: {_tex_error(log)}"
            )

        # Step 2: dvisvgm converts .xdv → .svg (paths only, no fonts)
        xdv_file = cache_dir / f"{key}.xdv"
        if not xdv_file.is_file():
            return FormulaResult(
                svg="", bbox=(0, 0, 0, 0), error="XeLaTeX did not produce XDV"
            )

        subprocess.run(
            [
                "dvisvgm",
                "--no-fonts",
                "--exact-bbox",
                f"--output={svg_path}",
                str(xdv_file),
            ],
            cwd=cache_dir,
            capture_output=True,
            timeout=15.0,
            check=True,
        )

        if not svg_path.is_file():
            return FormulaResult(
                svg="", bbox=(0, 0, 0, 0), error="dvisvgm did not produce SVG"
            )

        # Clean up intermediate files
        for suffix in (".tex", ".xdv", ".aux", ".log"):
            (cache_dir / f"{key}{suffix}").unlink(missing_ok=True)

        return _parse_svg(svg_path.read_text(encoding="utf-8"), key)

    except Exception as exc:
        logger.warning("formula render failed: %s", exc)
        return FormulaResult(svg="", bbox=(0, 0, 0, 0), error=str(exc))


def _tex_error(output: str) -> str:
    """The first error of an XeLaTeX run: its ``!`` line and the source line it points at.

    The tail of the output is mostly ``fontspec`` warnings about font features
    a text font lacks; they hide the error, which is what the caller must fix.
    """
    lines = output.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("!"):
            source = next(
                (
                    text
                    for text in lines[index + 1 : index + 6]
                    if text.startswith("l.")
                ),
                "",
            )
            return " ".join(part.strip() for part in (line, source) if part)
    return output[-300:].strip()


def _parse_svg(svg_text: str, key: str) -> FormulaResult:
    """Namespace the ids and read the viewBox: the box, in SVG units, of the formula's ink."""
    svg_text = _namespace_ids(svg_text, f"{FORMULA_ID_PREFIX}{key}-")
    match = re.search(r'viewBox=["\']([^"\']+)["\']', svg_text)
    parts = match.group(1).split() if match else []
    try:
        bbox = tuple(float(v) for v in parts)
    except ValueError:
        bbox = ()
    if len(bbox) != 4:
        bbox = (0.0, 0.0, 100.0, 20.0)
    return FormulaResult(svg=svg_text, bbox=bbox, key=key)  # type: ignore[arg-type]


def _svg_children(svg_text: str) -> str:
    """What sits between the root ``<svg ...>`` tag and its closing tag.

    A dvisvgm file opens with an XML declaration and a comment, whose ``>``
    must not be mistaken for the end of the root tag.
    """
    start = re.search(r"<svg\b[^>]*>", svg_text)
    end = svg_text.rfind("</svg>")
    if start is None or end < start.end():
        raise ValueError("not an SVG document")
    return svg_text[start.end() : end]


def render_formulas(
    latexes: Iterable[str], *, font_set: str | None, cache_dir: Path
) -> dict[str, FormulaResult]:
    """:func:`render_formula` for several formulas, by normalized LaTeX.

    A new formula takes XeLaTeX a second or more, and each compiles in its own
    files (named by its key), so distinct formulas compile side by side.
    Formulas that normalize alike share a key, hence a file: they compile once.
    """
    unique = {normalize_latex(latex): latex for latex in latexes}
    if not unique:
        return {}
    with ThreadPoolExecutor(max_workers=min(MAX_TEX_JOBS, len(unique))) as pool:
        results = pool.map(
            lambda latex: render_formula(latex, font_set=font_set, cache_dir=cache_dir),
            unique.values(),
        )
        return dict(zip(unique, results, strict=True))


def place_formula(
    result: FormulaResult,
    *,
    latex: str,
    font_size: float,
    x: float = 0.0,
    y: float = 0.0,
) -> tuple[str, float, float]:
    """A nested ``<svg>`` at ``(x, y)`` whose letters match text of ``font_size``.

    A formula is typeset at :data:`TYPESET_SIZE` units. Scaling the whole box by
    ``font_size / TYPESET_SIZE`` scales the strokes with it, so the formula has
    the weight of the text beside it.

    Returns:
        The fragment, and its width and height in canvas units.
    """
    left, top, width, height = result.bbox
    scale = font_size / TYPESET_SIZE
    drawn_width, drawn_height = round(width * scale, 3), round(height * scale, 3)
    inner = _svg_children(result.svg)
    fragment = (
        f'<svg x="{x:g}" y="{y:g}" width="{drawn_width:g}" height="{drawn_height:g}" '
        f'viewBox="{left:g} {top:g} {width:g} {height:g}" overflow="visible" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'ph-formula="{html.escape(normalize_latex(latex), quote=True)}">{inner}</svg>'
    )
    return fragment, drawn_width, drawn_height


def extract_formulas(text: str) -> list[str]:
    """Extract all ``$...$`` inline math expressions from a label.

    Args:
        text: A spec label, e.g. ``"Output $\\hat{y}$"`` or ``"$\\mathcal{L}$"``.

    Returns:
        The LaTeX source of each formula, without delimiters.
    """
    # Match $...$ but not escaped \$ and not $$
    return re.findall(r"(?<!\\)\$(?!\$)([^\$]+)\$", text)
