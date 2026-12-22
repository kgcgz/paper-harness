"""The figure's text faces, as files a figure embeds.

The figure task sets every label in Termes, a Times clone whose math companion
typesets the formulas (the ``tex-gyre-termes`` set), so text and math are one
family. A reconstruction picks one of six faces, the one closest to its
original's text. A figure must not depend on the viewer's installed fonts, so
each pack carries the chosen face's copies under ``assets/fonts/`` and its SVG
loads them with ``@font-face`` (:func:`font_face_css`); the PDF printed from it
embeds them.

The faces ship in ``figo/fonts/data/`` already converted to TrueType:
Chromium prints Termes's own CFF outlines as Type 3 fonts, which the gate
rejects (``figo/fonts/data/README.md`` says how they were made).
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

FONTS_DIR = Path(__file__).resolve().parent / "data"
#: Where a pack keeps its copies, relative to the pack.
PACK_DIR = "assets/fonts"


@dataclass(frozen=True)
class TextFace:
    """A face a figure's labels may be set in, with its files and metrics."""

    #: The family the SVG names; the ``@font-face`` rules define it from the
    #: pack's own files, and the fallbacks cover a viewer that ignores them.
    family: str
    fallbacks: str
    #: The files, by CSS weight.
    files: dict[int, str]
    #: Cap height in em (the OS/2 table's sCapHeight over unitsPerEm of the
    #: regular file): measured sizes, read off capitals, are converted with it.
    cap_em: float
    #: The font draw.io names for it: one every system has, of the same widths.
    drawio: str

    @property
    def css(self) -> str:
        return f"{self.family}, {self.fallbacks}"


#: The faces, by the name a layout chooses (``Layout.font``). Termes is the
#: figure task's: its math companion typesets the formulas, so text and math
#: are one family. A reconstruction picks the closest of these to its original's
#: text; serif (Termes) and latin-modern (Computer Modern) are the Roman ones.
TEXT_FACES = {
    "serif": TextFace(
        "PH Termes", "TeX Gyre Termes, Times New Roman, serif",
        {400: "texgyretermes-regular.ttf", 700: "texgyretermes-bold.ttf"},
        0.662, "Times New Roman",
    ),
    "sans": TextFace(
        "PH Arimo", "Arimo, Arial, Helvetica, sans-serif",
        {400: "Arimo-Regular.ttf", 700: "Arimo-Bold.ttf"}, 0.688, "Arial",
    ),
    "sans-modern": TextFace(
        "PH Inter", "Inter, Helvetica, Arial, sans-serif",
        {400: "Inter-Regular.ttf", 700: "Inter-Bold.ttf"}, 0.728, "Helvetica",
    ),
    "latin-modern": TextFace(
        "PH Latin Modern", "Latin Modern Roman, Computer Modern, serif",
        {400: "latinmodern-regular.ttf", 700: "latinmodern-bold.ttf"},
        0.683, "Times New Roman",
    ),
    "dejavu-sans": TextFace(
        "PH DejaVu Sans", "DejaVu Sans, Verdana, sans-serif",
        {400: "DejaVuSans.ttf", 700: "DejaVuSans-Bold.ttf"},
        0.729, "Verdana",
    ),
    "carlito": TextFace(
        "PH Carlito", "Carlito, Calibri, sans-serif",
        {400: "Carlito-Regular.ttf", 700: "Carlito-Bold.ttf"},
        0.642, "Calibri",
    ),
}  # fmt: skip
DEFAULT_FACE = "serif"
_TERMES = TEXT_FACES[DEFAULT_FACE]
#: The figure task's face, under the names its callers use.
FAMILY = _TERMES.family
FONT_FAMILY = _TERMES.css
FACES = _TERMES.files
CAP_EM = _TERMES.cap_em


def install_fonts(pack_root: Path, face: str = DEFAULT_FACE) -> None:
    """Copy a face's files into the pack, where its ``@font-face`` rules point."""
    target = pack_root / PACK_DIR
    target.mkdir(parents=True, exist_ok=True)
    for name in TEXT_FACES[face].files.values():
        if not (target / name).is_file():
            shutil.copyfile(FONTS_DIR / name, target / name)


def font_face_css(face: str = DEFAULT_FACE) -> str:
    """``@font-face`` rules defining a face's family from the pack's copies."""
    text = TEXT_FACES[face]
    return "".join(
        f"@font-face{{font-family:'{text.family}';font-weight:{weight};"
        f"src:url('{PACK_DIR}/{name}') format('truetype')}}"
        for weight, name in text.files.items()
    )


def drawio_font(css_family: str | None) -> str:
    """The draw.io font for an SVG ``font-family``: its face's, else Termes's."""
    for face in TEXT_FACES.values():
        if css_family and face.family in css_family:
            return face.drawio
    return _TERMES.drawio
