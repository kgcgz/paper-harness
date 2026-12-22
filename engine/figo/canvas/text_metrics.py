"""How large and how heavy a line of text is, from its ink (for :mod:`figo.canvas.measure`).

The blueprint's text is drawn in an Arial-like face, so a line's font size
follows from its ink: its height over the text's height in em (by its
tallest and lowest letters), or its width over the text's width in Arial
(:func:`ink_width_em`, from the glyph table below). Pure functions of an ink
mask (a boolean array: which pixels are text) and the line's OCR text.

The table is LiberationSans-Regular's (Arial's widths): per printable ASCII
character, ``(advance, left bearing, right bearing)`` in thousandths of an em;
the ink of a string runs from the first glyph's left bearing to the last
glyph's right bearing. Read from the font file and checked
against a rendered string to within 1/1000 em. Kerning is ignored.
"""

from __future__ import annotations

from typing import Any

#: Height of a line's ink in em, by the tallest and lowest letters it holds,
#: for Arial-like faces (Liberation Sans: cap height 0.716, x-height 0.519,
#: descender 0.21). The font size is the ink height divided by this; the OCR
#: box itself pads the line by an amount that varies with size (1.1-1.4 em).
CAP_EM, X_EM, DESCENDER_EM = 0.716, 0.519, 0.21
#: Letters that reach the cap height or above, and letters with descenders.
TALL = set("ABCDEFGHIJKLMNOPQRSTUVWXYZbdfhijklt0123456789()[]{}/|!?")
LOW = set("gjpqy()[]{},;|")
#: Characters that mark an OCR line as a formula, and the fewest letters a
#: line needs to say what size the label is.
MATH = set("=−·×÷^_∈∑∏√≤≥∂∇∞") | {chr(c) for c in range(0x0370, 0x0400)}
MIN_LETTERS = 3


def line_size(far: Any, text: str, width_factor: float) -> float | None:
    """Font size of one OCR line from its ink mask: the smaller of two estimates.

    The ink's height over the text's height in em, and its width over the
    text's width in em (:func:`ink_width_em`,
    scaled by the blueprint font's ``width_factor``). The OCR box often takes
    in something besides the line (the row above, a frame's edge, an icon, a
    subscript), which only ever adds ink, so it makes an estimate too large
    and never too small: the smaller one is the one less disturbed.
    """
    by_height, by_width = estimates(far, text)
    if by_width:
        by_width /= width_factor
    return min(filter(None, (by_height, by_width)), default=None)


def estimates(far: Any, text: str) -> tuple[float | None, float | None]:
    """The size of ``text`` from its ink's height, and from its width in Arial."""
    import numpy as np

    def extent(axis: int) -> int:
        """Pixels from the first to the last row (axis 1) or column (axis 0) with ink."""
        hits = np.flatnonzero(far.any(axis=axis))
        return int(hits[-1] - hits[0] + 1) if len(hits) >= 2 else 0

    height, width, em = extent(1), extent(0), ink_width_em(text)
    return (
        height / ink_em(text) if height else None,
        width / em if width and em > 0 else None,
    )


def stem(far: Any, size: float) -> float | None:
    """Stroke thickness of a line's letters: the median horizontal ink run.

    Runs longer than half an em are not stems but rules, frame edges, or
    letters' bars, and are left out.
    """
    import numpy as np

    padded = np.pad(far.astype(np.int8), ((0, 0), (1, 1)))
    starts = np.argwhere(np.diff(padded, axis=1) == 1)
    ends = np.argwhere(np.diff(padded, axis=1) == -1)
    runs = (
        ends[:, 1] - starts[:, 1]
    )  # argwhere is row-major, so starts and ends pair up
    runs = runs[runs <= size / 2]
    return float(np.median(runs)) if len(runs) else None


def is_prose(text: str) -> bool:
    """Whether an OCR line reads as words, not a formula or a fragment."""
    letters = sum(c.isascii() and c.isalpha() for c in text)
    return letters >= MIN_LETTERS and not any(c in MATH for c in text)


def ink_em(text: str) -> float:
    """How tall the ink of ``text`` is, in em (see :data:`CAP_EM`)."""
    top = CAP_EM if any(c in TALL for c in text) else X_EM
    return top + (DESCENDER_EM if any(c in LOW for c in text) else 0.0)


#: ``(advance, left bearing, right bearing)`` per printable ASCII character.

_GLYPHS: dict[str, tuple[int, int, int]] = {
    "!": (278, 90, 91),
    '"': (355, 43, 43),
    "#": (556, 4, 5),
    "$": (556, 11, 16),
    "%": (889, 36, 35),
    "&": (667, 35, 16),
    "'": (191, 51, 50),
    "(": (333, 62, 6),
    ")": (333, 6, 62),
    "*": (389, 16, 16),
    "+": (584, 49, 49),
    ",": (278, 90, 90),
    "-": (333, 44, 44),
    ".": (278, 91, 91),
    "/": (278, 0, 0),
    "0": (556, 39, 39),
    "1": (556, 76, 49),
    "2": (556, 50, 50),
    "3": (556, 38, 44),
    "4": (556, 23, 29),
    "5": (556, 40, 42),
    "6": (556, 51, 44),
    "7": (556, 51, 50),
    "8": (556, 43, 43),
    "9": (556, 47, 47),
    ":": (278, 91, 91),
    ";": (278, 90, 90),
    "<": (584, 49, 49),
    "=": (584, 49, 49),
    ">": (584, 49, 49),
    "?": (556, 41, 37),
    "@": (1015, 79, 86),
    "A": (667, 2, 2),
    "B": (667, 82, 53),
    "C": (722, 51, 38),
    "D": (722, 82, 48),
    "E": (667, 82, 43),
    "F": (611, 82, 40),
    "G": (778, 50, 75),
    "H": (722, 82, 81),
    "I": (278, 92, 92),
    "J": (500, 16, 74),
    "K": (667, 82, 12),
    "L": (556, 82, 33),
    "M": (833, 82, 82),
    "N": (722, 82, 81),
    "O": (778, 47, 48),
    "P": (667, 82, 53),
    "Q": (778, 47, 48),
    "R": (722, 82, 47),
    "S": (667, 46, 46),
    "T": (611, 22, 23),
    "U": (722, 77, 77),
    "V": (667, 5, 5),
    "W": (944, 5, 4),
    "X": (667, 23, 21),
    "Y": (667, 22, 22),
    "Z": (611, 32, 31),
    "[": (278, 71, 8),
    "\\": (278, 0, 0),
    "]": (278, 8, 71),
    "^": (469, 5, 5),
    "_": (556, -15, -11),
    "`": (333, 52, 74),
    "a": (556, 42, 0),
    "b": (556, 65, 42),
    "c": (500, 42, 26),
    "d": (556, 42, 64),
    "e": (556, 42, 44),
    "f": (278, 14, -1),
    "g": (556, 42, 64),
    "h": (556, 69, 65),
    "i": (222, 67, 67),
    "j": (222, -24, 67),
    "k": (500, 67, -1),
    "l": (222, 67, 67),
    "m": (833, 66, 66),
    "n": (556, 66, 65),
    "o": (556, 42, 42),
    "p": (556, 65, 42),
    "q": (556, 42, 64),
    "r": (333, 66, 17),
    "s": (500, 28, 36),
    "t": (278, 15, 7),
    "u": (556, 65, 66),
    "v": (500, 4, 4),
    "w": (722, -1, -2),
    "x": (500, 12, 11),
    "y": (500, 3, 2),
    "z": (500, 24, 36),
    "{": (334, 17, 18),
    "|": (260, 89, 90),
    "}": (334, 17, 18),
    "~": (584, 45, 45),
}
_GLYPHS[" "] = (278, 0, 0)  # the space: advance only, no ink
#: Any other character (arrows, Greek, accented letters): a typical glyph.
OTHER = (556, 40, 40)


def ink_width_em(text: str) -> float:
    """Width of the ink of ``text`` set in Arial, in em; 0 for blank text."""
    text = text.strip()
    if not text:
        return 0.0
    advance = sum(_GLYPHS.get(c, OTHER)[0] for c in text)
    left = _GLYPHS.get(text[0], OTHER)[1]
    right = _GLYPHS.get(text[-1], OTHER)[2]
    return (advance - left - right) / 1000
