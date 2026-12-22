"""Input sources: papers (PDF, arXiv, LaTeX) and ideas (Markdown), extracted into sections."""

from figo.sources.paper import (
    Mask,
    Paper,
    PaperAuthor,
    PaperFigure,
    PaperSection,
    PaperTools,
    crop_page,
    extract_pdf,
    load_idea,
    split_markdown,
)

__all__ = [
    "Mask",
    "Paper",
    "PaperAuthor",
    "PaperFigure",
    "PaperSection",
    "PaperTools",
    "crop_page",
    "extract_pdf",
    "load_idea",
    "split_markdown",
]
