"""Font sets for method figures: a text font and a math font for TeX-compiled formulas.

XeLaTeX (:mod:`figo.fonts.texrender`) loads every font through
``fontspec`` by name, so a set never holds a path. A name is either a family
that fontconfig knows (``Liberation Sans``) or a file name that TeX Live finds
in its own tree (``STIXTwoMath-Regular.otf``); which one a font needs depends on
how the distribution installs it. ``tests/unit_tests/figo/fonts``
compiles one formula per set, so a set this machine cannot load fails there.

The default, ``tex-gyre-termes``, is the figure's own text face: the SVG
draws its labels in Termes, embedded from the pack (:mod:`figo.fonts.faces`),
so labels and formulas are one typeface (``docs/fonts.md``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

#: The set used when neither ``--font`` nor ``config.toml`` names one.
DEFAULT_FONT = "tex-gyre-termes"


@dataclass(frozen=True)
class FontSet:
    """One text and math font pair for method figures."""

    #: Identifier used in ``config.toml`` and ``--font``.
    name: str
    display_name: str
    style: Literal["serif", "sans"]
    #: Text font: a fontconfig family name or a TeX file name.
    text_font: str
    #: OpenType math font, named the same way. It supplies the symbols, the
    #: operators, and the calligraphic and blackboard alphabets.
    math_font: str
    #: Faces of the text font; ``None`` lets ``fontspec`` pick them from the family.
    bold_font: str | None = None
    italic_font: str | None = None
    bold_italic_font: str | None = None
    #: A text font that draws the Latin and Greek letters and the digits of math
    #: in place of the math font, for sans sets (math fonts are serif). Upright
    #: letters use ``letters_font``, italic ones ``letters_italic_font``, and the
    #: bold alphabets (``\mathbf``, ``\bm``, ``\boldsymbol``) the two bold faces;
    #: without them, bold variables would come from the serif math font.
    letters_font: str | None = None
    letters_italic_font: str | None = None
    letters_bold_font: str | None = None
    letters_bold_italic_font: str | None = None


_SETS = (
    FontSet(
        name="liberation-sans",
        display_name="Liberation Sans",
        style="sans",
        text_font="Liberation Sans",
        math_font="Latin Modern Math",
        letters_font="Liberation Sans",
        letters_italic_font="Liberation Sans Italic",
        letters_bold_font="Liberation Sans Bold",
        letters_bold_italic_font="Liberation Sans Bold Italic",
    ),
    FontSet(
        name="stix-two",
        display_name="STIX Two",
        style="serif",
        text_font="STIXTwoText-Regular.otf",
        math_font="STIXTwoMath-Regular.otf",
        bold_font="STIXTwoText-Bold.otf",
        italic_font="STIXTwoText-Italic.otf",
        bold_italic_font="STIXTwoText-BoldItalic.otf",
    ),
    FontSet(
        name="latin-modern",
        display_name="Latin Modern",
        style="serif",
        text_font="lmroman10-regular.otf",
        math_font="latinmodern-math.otf",
        bold_font="lmroman10-bold.otf",
        italic_font="lmroman10-italic.otf",
        bold_italic_font="lmroman10-bolditalic.otf",
    ),
    FontSet(
        name="new-computer-modern",
        display_name="New Computer Modern",
        style="serif",
        text_font="NewCM10-Book.otf",
        math_font="NewCMMath-Book.otf",
        bold_font="NewCM10-Bold.otf",
        italic_font="NewCM10-Italic.otf",
        bold_italic_font="NewCM10-BoldItalic.otf",
    ),
    FontSet(
        name="tex-gyre-termes",
        display_name="TeX Gyre Termes",
        style="serif",
        text_font="texgyretermes-regular.otf",
        math_font="texgyretermes-math.otf",
        bold_font="texgyretermes-bold.otf",
        italic_font="texgyretermes-italic.otf",
        bold_italic_font="texgyretermes-bolditalic.otf",
    ),
    FontSet(
        name="libertinus",
        display_name="Libertinus",
        style="serif",
        text_font="LibertinusSerif-Regular.otf",
        math_font="LibertinusMath-Regular.otf",
        bold_font="LibertinusSerif-Bold.otf",
        italic_font="LibertinusSerif-Italic.otf",
        bold_italic_font="LibertinusSerif-BoldItalic.otf",
    ),
)

#: Every font set by name, in definition order.
FONT_SETS: dict[str, FontSet] = {font.name: font for font in _SETS}


def get_font_set(name: str | None) -> FontSet:
    """Return the font set called ``name``, or the default for ``None``.

    Raises:
        ValueError: If the name is not a registered font set.
    """
    name = name or DEFAULT_FONT
    if name not in FONT_SETS:
        raise ValueError(
            f"unknown font set {name!r}; choose from {', '.join(FONT_SETS)}"
        )
    return FONT_SETS[name]


def list_font_sets() -> list[FontSet]:
    """All registered font sets, in definition order."""
    return list(FONT_SETS.values())
