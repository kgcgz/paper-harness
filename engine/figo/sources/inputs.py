"""What the user gave as the paper: decide whether it is a PDF, an idea, LaTeX, or an arXiv ID.

``figo new`` and ``/figo-paper`` take one string. A path that exists is a
path, whatever it looks like: a folder named ``2605.11987`` is a project, not a
download. Only a string that is not a path and reads as an arXiv ID or URL goes
to arXiv. Anything else says what is accepted, so a typo in a file name is
reported as a missing file, not as an unknown arXiv paper.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from figo.sources.arxiv import ArxivId

Kind = Literal["pdf", "idea", "latex", "arxiv"]

IDEA_SUFFIXES = (".md", ".txt")
#: A file name that says nothing about which paper it is. A pack named after
#: one would be called ``method`` for every input that uses it, so the folder
#: the file sits in names the pack instead (``test/test_3/method.md`` is the
#: third test item).
GENERIC_STEMS = frozenset({"idea", "main", "method", "paper", "text"})
#: Files a folder keeps about itself, never the idea it holds.
FOLDER_NOTES = frozenset({"readme", "license", "changelog", "notes"})
#: A LaTeX project: a folder, an archive of one, or a single ``.tex`` file.
LATEX_SUFFIXES = (".tex", ".zip", ".tar", ".tgz", ".gz")
ACCEPTED = (
    "a paper PDF, an arXiv ID or URL, a LaTeX project (a folder, .zip, .tar.gz, "
    "or .tex), or an idea as .md or .txt"
)


@dataclass(frozen=True)
class PaperInput:
    """The paper the user named."""

    kind: Kind
    #: The file or folder; ``None`` for an arXiv paper, which is downloaded.
    path: Path | None = None
    arxiv: ArxivId | None = None

    @property
    def name(self) -> str:
        """A short name for logs and for the pack's directory."""
        if self.arxiv:
            return self.arxiv.text
        if self.path is None:
            return ""
        # A folder is already named for the paper; a file named ``method.md``
        # is named for its folder instead.
        if self.kind == "idea" and self.path.stem.lower() in GENERIC_STEMS:
            return self.path.parent.name
        return self.path.stem


def classify_input(text: str | Path) -> PaperInput:
    """The paper ``text`` names.

    Raises:
        FileNotFoundError: If ``text`` is neither an existing path nor an arXiv ID.
        ValueError: If it is a file of a kind that is not accepted.
    """
    path = Path(text).expanduser()
    try:
        exists = path.exists()
    except OSError:  # a name no file system accepts, such as a pasted paragraph
        exists = False
    if exists:
        return _from_path(path.resolve())
    if (arxiv := ArxivId.parse(str(text))) is not None:
        return PaperInput("arxiv", arxiv=arxiv)
    raise FileNotFoundError(f"no such file: {text}. Give {ACCEPTED}.")


def _from_path(path: Path) -> PaperInput:
    if path.is_dir():
        # A folder of LaTeX is a LaTeX project. A folder with no LaTeX that
        # holds one idea file is that idea (a benchmark item is
        # ``test/<id>/<paper title>.md`` beside its figure); a folder's own
        # notes (a README) are not an idea, and a folder of anything else
        # still has to be LaTeX.
        if not any(path.rglob("*.tex")):
            ideas = sorted(
                item
                for item in path.iterdir()
                if item.is_file()
                and item.suffix.lower() in IDEA_SUFFIXES
                and item.stem.lower() not in FOLDER_NOTES
            )
            if len(ideas) == 1:
                return PaperInput("idea", ideas[0])
        return PaperInput("latex", path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return PaperInput("pdf", path)
    if suffix in IDEA_SUFFIXES:
        return PaperInput("idea", path)
    if suffix in LATEX_SUFFIXES:
        return PaperInput("latex", path)
    raise ValueError(f"cannot use {path.name}: give {ACCEPTED}")
