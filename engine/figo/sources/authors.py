"""Authors and institutions from the LaTeX of a paper: only what the source says plainly.

Templates write authors in three families, and this module reads the two it can
read without guessing:

* ``\\author{A \\inst{1} \\and B \\inst{2}}`` with ``\\institute{X \\and Y}``
  (Springer ``llncs``, ECCV): the numbers in ``\\inst`` index the institutes;
* ``\\author{A \\\\ Dept \\\\ Univ \\And B \\\\ ...}`` (NeurIPS and its relatives):
  each author is a block; its first line is the name and the rest the affiliation.

A third family (IEEE ``\\IEEEauthorblockN``, ``\\icmlauthor``, ``\\affil``) is
not read: the result is empty, which is the honest answer.

A source can also hold the template's *placeholder* authors ("First Author",
"Springer Heidelberg"): the real GL-LFGNN source does. A placeholder is not the
paper's author, and an empty list is better than a confident wrong one, so any
result that looks like one is dropped.
"""

from __future__ import annotations

import re

from figo.sources.paper import PaperAuthor
from figo.sources.tex_project import _balanced

#: Names and institutions that templates ship as examples, and that authors
#: sometimes forget to replace.
_PLACEHOLDER_NAMES = re.compile(
    r"^(?:first|second|third|fourth|fifth|last|another|corresponding)\s+author$"
    r"|^author\s*(?:name|\d+|[a-e])$|^(?:your|anonymous)(?:\s+name|\s+author)?$|^name\s+surname$"
    r"|^john\s+doe$|^jane\s+doe$|^firstname\s+lastname$|^anonymous\s+authors?$",
    re.IGNORECASE,
)
_PLACEHOLDER_PLACES = re.compile(
    r"springer\s+heidelberg|abc\s+institute|princeton\s+university.*springer"
    r"|institution\s*(?:name|\d)?$|your\s+(?:institution|university)|university\s+name"
    r"|department\s+name|affiliation\s*\d?$|address\s*line|anonymous\s+institution",
    re.IGNORECASE,
)


#: Author macros of templates this module does not read. Their blocks have a
#: structure of their own, and reading them as the two plain families would glue
#: a name to its affiliation.
_UNREADABLE = re.compile(
    r"\\(?:IEEEauthorblock[NA]|IEEEauthorrefmark|IEEEmembership|affil|affiliation|"
    r"icmlauthor|icmlaffiliation|address|institution|orgname|orgdiv|name|surname)\b"
)


def parse_authors(source: str) -> list[PaperAuthor]:
    """Authors of the paper, with an affiliation where the source gives one plainly.

    Returns:
        An empty list when the template is not one of the two readable families,
        when no author block exists, or when what was found is template filler.
    """
    block = _command_argument(source, "author")
    if block is None or _UNREADABLE.search(block):
        return []
    authors = (
        _by_institute(block, _command_argument(source, "institute"))
        if re.search(r"\\inst\s*\{", block)
        or _command_argument(source, "institute") is not None
        else _by_blocks(block)
    )
    authors = [author for author in authors if _plausible(author.name)]
    if not authors or any(_is_placeholder(author) for author in authors):
        return []
    return authors


def _by_institute(block: str, institute: str | None) -> list[PaperAuthor]:
    """``\\author{A\\inst{1} \\and B\\inst{1,2}}`` with ``\\institute{X \\and Y}``."""
    institutes = [_plain(part) for part in _split(institute or "", r"\\and")]
    authors = []
    for part in _split(block, r"\\and"):
        numbers = re.search(r"\\inst\s*\{([^{}]*)\}", part)
        affiliation = ""
        if numbers:
            picked = [
                institutes[int(n) - 1]
                for n in re.findall(r"\d+", numbers.group(1))
                if 0 < int(n) <= len(institutes)
            ]
            affiliation = "; ".join(item for item in picked if item)
        elif len(institutes) == 1:
            affiliation = institutes[0]
        authors.append(PaperAuthor(_name(part), affiliation))
    return authors


def _by_blocks(block: str) -> list[PaperAuthor]:
    r"""``\author{A \\ Dept \\ Univ \And B \\ ...}``: the first line of a block is the name."""
    authors = []
    for part in _split(block, r"\\(?:And|AND|and)\b"):
        lines = [_plain(line) for line in re.split(r"\\\\", part)]
        lines = [line for line in lines if line]
        if not lines:
            continue
        affiliation = ", ".join(line for line in lines[1:] if "@" not in line)
        authors.append(PaperAuthor(lines[0], affiliation))
    return authors


def _is_placeholder(author: PaperAuthor) -> bool:
    return bool(
        _PLACEHOLDER_NAMES.match(author.name.strip())
        or _PLACEHOLDER_PLACES.search(author.affiliation)
    )


def _plausible(name: str) -> bool:
    """A person's name: some letters, not an e-mail address or a stray command."""
    return (
        bool(re.search(r"[^\W\d_]{2}", name)) and "@" not in name and "\\" not in name
    )


def _name(part: str) -> str:
    part = re.sub(
        r"\\(?:inst|orcidID|thanks|footnote|textsuperscript)\s*\{[^{}]*\}", "", part
    )
    part = re.sub(
        r"\$\^\{?[^$]*\}?\$|\\\\.*", "", part
    )  # $^1$ markers, and anything after a line break
    return _plain(part)


def _plain(text: str) -> str:
    from pylatexenc.latex2text import LatexNodes2Text  # optional: the ``latex`` extra

    text = re.sub(r"\\(?:email|url|texttt)\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", text)
    text = re.sub(r"\\(?:inst|orcidID)\s*\{[^{}]*\}", "", text)
    return " ".join(
        LatexNodes2Text().latex_to_text(text).replace("\\\\", " ").split()
    ).strip(" ,;")


def _split(text: str, separator: str) -> list[str]:
    """Split at a separator macro that is not inside braces."""
    parts, depth, start = [], 0, 0
    pattern = re.compile(separator)
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and depth == 0 and (found := pattern.match(text, index)):
            parts.append(text[start:index])
            index = start = found.end()
            continue
        if char == "\\":
            index += 2
            continue
        depth += {"{": 1, "}": -1}.get(char, 0)
        index += 1
    parts.append(text[start:])
    return [part for part in parts if part.strip()]


def _command_argument(source: str, name: str) -> str | None:
    """The last ``\\name{...}`` argument of ``source``, without its braces.

    TeX keeps the last definition of ``\\author`` and ``\\institute``, so a paper
    that sets them twice means the second.
    """
    matches = list(re.finditer(rf"\\{name}\s*(?:\[[^\]]*\])?\s*\{{", source))
    if not matches:
        return None
    start = matches[-1].end()  # just past the opening brace
    end = _balanced(source, start - 1)
    return source[start : end - 1] if end is not None else None
