"""Every threshold of the poster task, in one place (design §18.5).

Docs refer to these names instead of copying the numbers; Reel's README and
code disagreed on its fill bands, and this module exists so Figo's cannot.
"""

# A card's fill is judged by the blank space under its ink, inside its padding
# box: what the eye sees at the card's bottom, whatever the padding. (Reel's
# ratio of ink bottom to card height caps a short card below its FULL band:
# a 348 px card with 43 px padding reaches 0.88 filled to the last line.)
#   OVERFLOW   ink past the card's border
#   SPILLAGE   ink into the card's bottom padding
#   FULL       blank space at most the larger of FULL_SLACK_LINES lines of the
#              card's text and FULL_SLACK_FRACTION of its padding box
#   SPARSE     blank space up to SPARSE_SLACK_FRACTION of the padding box
#   EMPTY      more
FULL_SLACK_LINES = 1.0
FULL_SLACK_FRACTION = 0.06
SPARSE_SLACK_FRACTION = 0.30
# Blank space between two blocks of a card's ink, in lines of its text: more
# reads as a card spread thin, not filled (a stretched gap, an empty block).
# The template's own spacing stays under it: its widest, heading to body, is
# about 1.05 lines on the A0 portrait template; stretched gaps came to 1.5-1.7.
INNER_VOID_LINES = 1.2

# A card's figure must span at least this fraction of the card's padding box
# on one axis (width or height), measured on the painted image, so
# ``object-fit: contain`` letterboxing does not count as figure.
FIGURE_MIN_FILL = 0.90
# Images narrower than this (CSS px) are icons or logos, not the card's figure.
FIGURE_MIN_WIDTH_PX = 50

# A painted block (background or border) may pass the card's padding box by
# this much before it counts as crowding: browser subpixel rounding.
PADDING_TOLERANCE_PX = 1.0

# Figure crops from PDF pages (Reel's ``extract_pdf.py``), in PDF points.
CROP_MIN_GRAPHIC_PT = 8.0  # smaller drawings are hairlines and bullets
CROP_CLUSTER_GAP_PT = 14.0  # drawings this close belong to one figure
CROP_PANEL_GAP_PT = 80.0  # sub-panels of one caption, side by side or stacked
CROP_LABEL_GAP_PT = 10.0  # text this close to the figure is its labels
CROP_PAD_PT = 4.0  # margin kept around the figure, inside its band
CROP_DPI = 300

# Text smaller than this (CSS px on the 96-px-per-inch canvas) is unreadable at
# poster distance: 24 pt, the usual floor for an A0 poster's smallest text.
MIN_TEXT_PX = 32.0

# The fill loop (design §18.7). Levers are continuous adjustments within
# (low, high). A card's own:
#   gap           space between the card's blocks, CSS px
#   figure_scale  the card's figure, times the size the template fits it to
#                 (the template's own data-fill-scale, which it clamps to 0.8-1)
CARD_LEVERS = {
    "gap": (0.0, 60.0),
    "figure_scale": (0.8, 1.0),
}
# The poster's, one value for every card:
#   font_scale    the cards' text size, times the template's. Poster-wide so the
#                 cards keep one body size; per card, an agent pushed each to its
#                 ceiling to fill it, and neighbouring cards read at different sizes.
POSTER_LEVERS = {
    "font_scale": (0.9, 1.1),
}
# A card this close to the FULL band (px) is closed by widening its gap,
# without a model round; a larger gap needs content, not stretched space.
AUTOFIT_MAX_PX = 60.0
# Fill rounds (measurements) before the run stops and is left to the user.
FILL_ROUNDS = 20
# How many of a card's latest measurements the oscillation check reads.
OSCILLATION_WINDOW = 3
# Pictures the agent sees: the whole poster with its long edge at this many px
# (what current Claude models read without downscaling), cards this wide.
FULL_VIEW_LONG_EDGE = 2576
CARD_VIEW_WIDTH = 1000

# The template step (design §18.8): a card's word range from its area. One word
# of body text takes about this many squared lines (calibrated on paper 001's
# A0 portrait: ~125 px per word on a ~70 px line, 125 × 70 / 70² ≈ 1.8), and a
# card holds this fraction of the words that would tile its text area: gaps
# between blocks, bullets, and ragged line ends take the rest.
WORD_AREA_LINES2 = 1.8
CAPACITY_WORDS = (0.55, 0.85)
# The portrait full layout's Method band spans the page; a figure narrower than
# this aspect (width / height) would leave it half empty.
WIDE_METHOD_ASPECT = 1.2
