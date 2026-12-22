"""LaTeX to a :class:`~figo.sources.paper.Paper`: sections, math, figures.

The text an agent reads should be what the PDF says, with the math left as
LaTeX: a spec label such as ``Latent state $z_t$`` is typeset from exactly that
source (``figo.fonts``). So the converter keeps ``$...$`` as it is,
writes display math as ``$$...$$``, and resolves what a reader would see rather
than what the source says: ``\\ref{fig:a}`` is the figure's number, ``\\cite``
is the key, a figure or table is a one-line placeholder with its caption, and
``\\section`` starts a section instead of printing a heading.

``pylatexenc`` does the parsing and the conversion of ordinary text (accents,
ligatures, ``\\textbf``); this module supplies what it leaves out. Two of its
defaults matter: an unknown macro is dropped *with* its arguments, and an
unknown environment's arguments leak into the text. So the macros and
environments of real papers (``\\caption``, ``\\paragraph``, ``wrapfigure``,
``minipage``) are declared here, with how many arguments they take.

Conversion never fails a paper for one odd construct: a section that raises is
kept as its raw LaTeX, and the paper is still read.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, cast

from pylatexenc.latex2text import EnvironmentTextSpec, LatexNodes2Text, MacroTextSpec
from pylatexenc.latex2text import get_default_latex_context_db as text_context_db
from pylatexenc.latexwalker import (
    LatexEnvironmentNode,
    LatexGroupNode,
    LatexMacroNode,
    LatexMathNode,
    LatexNode,
    LatexWalker,
)
from pylatexenc.latexwalker import get_default_latex_context_db as walker_context_db
from pylatexenc.macrospec import EnvironmentSpec, MacroSpec

from figo.sources.paper import Paper, PaperFigure, PaperSection
from figo.utils.logging import get_logger

logger = get_logger("latex")

FIGURE_ENVS = frozenset(
    [
        "figure",
        "figure*",
        "wrapfigure",
        "wrapfigure*",
        "teaserfigure",
        "SCfigure",
        "sidewaysfigure",
    ]
)
TABLE_ENVS = frozenset(["table", "table*", "wraptable", "sidewaystable"])
LIST_ENVS = frozenset({"itemize", "enumerate", "description"})
HEADINGS = {"section": 1, "subsection": 2, "subsubsection": 3}
MATH_ENVS = frozenset(
    [
        "equation",
        "equation*",
        "align",
        "align*",
        "alignat",
        "alignat*",
        "gather",
        "gather*",
        "multline",
        "multline*",
        "eqnarray",
        "eqnarray*",
        "flalign",
        "flalign*",
        "displaymath",
    ]
)
#: Environments inside a figure that hold sub-figures, whose captions are not the figure's.
SUB_FIGURE_ENVS = frozenset({"subfigure", "subfloat"})
CITE_MACROS = [
    "cite",
    "citep",
    "citet",
    "citealp",
    "citealt",
    "citeauthor",
    "citeyear",
    "parencite",
    "textcite",
    "autocite",
    "footcite",
    "Cite",
    "Citep",
    "Citet",
]
REF_MACROS = {
    "ref": False,
    "eqref": False,
    "pageref": False,
    "autoref": True,
    "cref": True,
    "Cref": True,
    "vref": True,
}
_KINDS = {"fig": "Figure", "table": "Table", "section": "Section", "eq": "Eq."}
#: The title block: templates differ in what they call it and in whether it sits
#: before or after ``\begin{document}``, and none of it is the paper's text.
#: ``\maketitle`` would print the title, the authors, and today's date.
TITLE_BLOCK_MACROS = {
    "maketitle": "",
    "title": "[{",
    "author": "{",
    "date": "{",
    "institute": "{",
    "authorrunning": "{",
    "titlerunning": "{",
    "email": "{",
    "inst": "{",
    "orcidID": "{",
    "keywords": "{",
    "affiliation": "{",
    "icmlauthor": "{{",
    "icmlaffiliation": "{{",
    "icmltitle": "{",
    "icmlkeywords": "{",
    "icmlcorrespondingauthor": "{{",
    "tableofcontents": "",
    "listoffigures": "",
    "listoftables": "",
}
#: Macros whose argument is the text, though ``pylatexenc`` does not know them
#: and would drop it.
KEEP_ARGUMENT_MACROS = [
    "texttt",
    "textsf",
    "textnormal",
    "textup",
    "textmd",
    "textsuperscript",
    "textsubscript",
    "underline",
    "uline",
    "mbox",
    "fbox",
    "framebox",
    "hl",
    "st",
    "sout",
]


def _macro(name: str, arguments: str) -> MacroSpec:
    # pylatexenc takes the argument spec as a string, though its stubs ask for a parser.
    return MacroSpec(name, cast(Any, arguments))


def _environment(name: str, arguments: str) -> EnvironmentSpec:
    return EnvironmentSpec(name, cast(Any, arguments))


def _declarations() -> tuple[list[MacroSpec], list[EnvironmentSpec]]:
    """How many arguments the macros and environments papers use take, for the parser."""
    macros = [
        _macro(name, spec)
        for name, spec in {
            "caption": "*[{",
            "paragraph": "*[{",
            "subparagraph": "*[{",
            "href": "{{",
            "textcolor": "{{",
            "colorbox": "{{",
            "thanks": "{",
            **{
                name: spec
                for name, spec in TITLE_BLOCK_MACROS.items()
                if name not in ("title", "author", "maketitle")
            },
            "bibliography": "{",
            "bibliographystyle": "{",
            "printbibliography": "[",
            "nocite": "{",
            "footnotetext": "[{",
            "autoref": "*{",
            "cref": "*{",
            "Cref": "*{",
            "vref": "*{",
            "pageref": "*{",
        }.items()
    ]
    macros += [_macro(name, "*[[{") for name in CITE_MACROS]
    macros += [_macro(name, "{") for name in KEEP_ARGUMENT_MACROS]
    environments = [
        _environment(name, spec)
        for name, spec in {
            "minipage": "[{",
            "wrapfigure": "[{{",
            "wrapfigure*": "[{{",
            "wraptable": "[{{",
            "subfigure": "[{",
            "multicols": "{",
            "adjustbox": "{",
            "thebibliography": "{",
        }.items()
    ]
    return macros, environments


_WALKER_DB = walker_context_db()
_macros, _environments = _declarations()
_WALKER_DB.add_context_category("figo", macros=_macros, environments=_environments)


def parse_latex(source: str, *, title: str = "", abstract: str = "") -> Paper:
    """Read a paper from its LaTeX text (a merged project; see ``tex_project``).

    Args:
        source: The whole paper as one string, includes already expanded.
        title: Used when the source has no ``\\title``.
        abstract: Used when the source has no ``abstract`` environment.
    """
    walker = LatexWalker(source, latex_context=_WALKER_DB, tolerant_parsing=True)
    nodes, _, _ = walker.get_latex_nodes()
    at = next(
        (
            index
            for index, node in enumerate(nodes)
            if isinstance(node, LatexEnvironmentNode)
            and node.environmentname == "document"
        ),
        None,
    )
    preamble = nodes[:at] if at is not None else []
    body = list(nodes[at].nodelist) if at is not None else nodes
    reader = _Reader()
    reader.number(body)
    paper_title = reader.title([*preamble, *body]) or title
    reader.read(body, abstract)
    return Paper(
        title=paper_title,
        sections=reader.sections,
        figures=reader.figures,
    )


class _Text(LatexNodes2Text):
    """The converter, with math written the way a spec label writes it."""

    def math_node_to_text(self, node: LatexNode) -> str:
        text = node.latex_verbatim()
        if isinstance(node, LatexEnvironmentNode):
            name = node.environmentname
            body = text[len(rf"\begin{{{name}}}") : len(text) - len(rf"\end{{{name}}}")]
            return _display(body)
        math = cast(LatexMathNode, node)
        opening, closing = math.delimiters
        body = text[len(opening) : len(text) - len(closing)]
        return _display(body) if math.displaytype == "display" else f"${body.strip()}$"


def _display(body: str) -> str:
    """Display math as its own block: ``$$ ... $$``, without numbering commands."""
    body = re.sub(r"\\(?:label|tag)\s*\{[^{}]*\}|\\nonumber|\\notag", "", body)
    rows = [" ".join(row.split()) for row in re.split(r"\\\\(?:\[[^\]]*\])?", body)]
    rows = [row for row in rows if row]
    return "\n\n$$ " + " \\\\\n".join(rows) + " $$\n\n"


class _Reader:
    """One paper's pass: number its floats and sections, then read it section by section."""

    def __init__(self) -> None:
        self.sections: list[PaperSection] = []
        self.figures: list[PaperFigure] = []
        #: ``id(node)`` of a float -> its number.
        self._numbers: dict[int, int] = {}
        #: label -> (kind, number or title), what ``\ref`` prints.
        self._labels: dict[str, tuple[str, str]] = {}
        self._scope: tuple[str, str] = ("section", "")
        self._section_id = "s0"
        self._text = _Text(
            latex_context=self._text_context(),
            math_mode="verbatim",
            keep_comments=False,
        )

    # ------------------------------------------------------------------
    # Pass one: what the numbers are, so a \ref before a figure can name it
    # ------------------------------------------------------------------

    def number(self, nodes: list[LatexNode]) -> None:
        counters = {"fig": 0, "table": 0}
        sections = [0, 0, 0]
        appendix = False

        def label_of(node: LatexNode) -> str:
            argument = _argument(node, -1)
            return argument.strip() if argument else ""

        def walk(items: list[LatexNode]) -> None:
            nonlocal appendix
            for node in items:
                if isinstance(node, LatexMacroNode):
                    name = node.macroname
                    if name == "appendix":
                        appendix, sections[:] = True, [0, 0, 0]
                    elif name in HEADINGS and not _starred(node):
                        level = HEADINGS[name] - 1
                        sections[level] += 1
                        sections[level + 1 :] = [0] * (2 - level)
                        numbers = [
                            chr(ord("A") + sections[0] - 1)
                            if appendix and i == 0
                            else str(sections[i])
                            for i in range(level + 1)
                        ]
                        self._scope = ("section", ".".join(numbers))
                    elif name == "label":
                        self._labels[label_of(node)] = self._scope
                elif (
                    isinstance(node, LatexEnvironmentNode)
                    and node.environmentname in MATH_ENVS
                ):
                    outer = self._scope
                    self._scope = ("eq", "")
                    walk(list(_children(node)))
                    self._scope = outer
                    continue
                elif isinstance(node, LatexEnvironmentNode) and (
                    node.environmentname in FIGURE_ENVS | TABLE_ENVS
                ):
                    kind = "fig" if node.environmentname in FIGURE_ENVS else "table"
                    outer = self._scope
                    if _caption(node) is not None:
                        counters[kind] += 1
                        self._numbers[id(node)] = counters[kind]
                        self._scope = (kind, str(counters[kind]))
                    walk(list(_children(node)))
                    self._scope = outer
                    continue
                walk(list(_children(node)))

        walk(nodes)
        self._scope = ("section", "")

    # ------------------------------------------------------------------
    # Pass two: the text
    # ------------------------------------------------------------------

    def title(self, nodes: list[LatexNode]) -> str:
        """The paper's ``\\title``, wherever the template put it."""
        for node in _walk(nodes):
            if isinstance(node, LatexMacroNode) and node.macroname == "title":
                argument = _argument_node(node, -1)
                if argument is not None:
                    return self._inline([argument])
        return ""

    def read(self, body: list[LatexNode], abstract: str) -> None:
        """Split the body at its headings and convert each part."""
        has_abstract = any(
            isinstance(node, LatexEnvironmentNode)
            and node.environmentname == "abstract"
            for node in body
        )
        if abstract and not has_abstract:
            # The abstract of the arXiv record stands in for one the source lacks;
            # it comes first, so the ids of the sections after it are final.
            self.sections.append(PaperSection("s1", "Abstract", 1, abstract))
        pending: list[LatexNode] = []
        heading: tuple[str, int] | None = None

        def flush() -> None:
            nonlocal heading
            if heading is not None or pending:
                title, level = heading or ("", 1)
                self._section(title, level, pending)
            pending.clear()
            heading = None

        for node in body:
            if isinstance(node, LatexMacroNode) and node.macroname in HEADINGS:
                flush()
                argument = _argument_node(node, -1)
                title = self._inline([argument]) if argument is not None else ""
                heading = (title, HEADINGS[node.macroname])
            elif (
                isinstance(node, LatexEnvironmentNode)
                and node.environmentname == "abstract"
            ):
                flush()
                self._section("Abstract", 1, list(node.nodelist))
            else:
                pending.append(node)
        flush()

    def _section(self, title: str, level: int, nodes: list[LatexNode]) -> None:
        section_id = f"s{len(self.sections) + 1}"
        self._section_id = section_id  # the figures converted below belong to it
        try:
            text = _tidy(self._text.nodelist_to_text(nodes))
        except Exception:
            # One construct must not cost the whole section: keep its LaTeX.
            logger.warning(
                "could not convert section %r; kept as LaTeX", title, exc_info=True
            )
            text = "".join(node.latex_verbatim() for node in nodes).strip()
        if not text:
            return
        # Text before the first heading is the paper's front matter.
        self.sections.append(
            PaperSection(section_id, title or "Front matter", level, text)
        )

    def _inline(self, nodes: list[LatexNode]) -> str:
        return " ".join(self._text.nodelist_to_text(nodes).split())

    # ------------------------------------------------------------------
    # How each construct reads
    # ------------------------------------------------------------------

    def _text_context(self):
        db = text_context_db()
        db.add_context_category(
            "figo",
            macros=[
                *(MacroTextSpec(name, simplify_repl=self._ref) for name in REF_MACROS),
                *(
                    MacroTextSpec(name, simplify_repl=self._cite)
                    for name in CITE_MACROS
                ),
                MacroTextSpec("paragraph", simplify_repl=self._run_in_heading),
                MacroTextSpec("subparagraph", simplify_repl=self._run_in_heading),
                MacroTextSpec(
                    "href",
                    simplify_repl=lambda n, l2tobj: l2tobj.node_arg_to_text(n, 1),
                ),
                MacroTextSpec(
                    "textcolor",
                    simplify_repl=lambda n, l2tobj: l2tobj.node_arg_to_text(n, 1),
                ),
                MacroTextSpec(
                    "colorbox",
                    simplify_repl=lambda n, l2tobj: l2tobj.node_arg_to_text(n, 1),
                ),
                *(MacroTextSpec(name, discard=False) for name in KEEP_ARGUMENT_MACROS),
                *(MacroTextSpec(name, discard=True) for name in TITLE_BLOCK_MACROS),
                *(
                    MacroTextSpec(name, discard=True)
                    for name in (
                        "footnote",
                        "footnotetext",
                        "thanks",
                        "label",
                        "caption",
                        "bibliography",
                        "bibliographystyle",
                        "printbibliography",
                        "nocite",
                        "includegraphics",
                    )
                ),
            ],
            environments=[
                *(
                    EnvironmentTextSpec(name, simplify_repl=self._figure)
                    for name in FIGURE_ENVS
                ),
                *(
                    EnvironmentTextSpec(name, simplify_repl=self._table)
                    for name in TABLE_ENVS
                ),
                *(
                    EnvironmentTextSpec(name, simplify_repl=self._list)
                    for name in LIST_ENVS
                ),
                EnvironmentTextSpec("algorithm", simplify_repl=self._algorithm),
                *(
                    EnvironmentTextSpec(name, discard=True)
                    for name in (
                        "thebibliography",
                        "tabular",
                        "tabular*",
                        "tikzpicture",
                        "algorithmic",
                    )
                ),
            ],
            prepend=True,
        )
        return db

    def _ref(self, node: LatexMacroNode) -> str:
        """What the reader sees for ``\\ref``: the number, with its name for ``\\autoref``."""
        named = REF_MACROS.get(node.macroname, False)
        argument = _argument(node, -1) or ""
        parts = []
        for key in (item.strip() for item in argument.split(",") if item.strip()):
            kind, value = self._labels.get(key, ("", ""))
            if node.macroname == "eqref":
                parts.append(f"({key})")
            elif not kind:
                parts.append(f"[{key}]")
            elif kind == "eq":
                parts.append(f"({key})")
            else:
                parts.append(
                    f"{_KINDS[kind]} {value}" if named else value or f"[{key}]"
                )
        return ", ".join(parts)

    def _cite(self, node: LatexMacroNode) -> str:
        keys = [
            key.strip() for key in (_argument(node, -1) or "").split(",") if key.strip()
        ]
        return f"[{', '.join(keys)}]" if keys else ""

    def _run_in_heading(self, node: LatexMacroNode, l2tobj: LatexNodes2Text) -> str:
        return f"\n\n**{cast(str, l2tobj.node_arg_to_text(node, 2)).strip()}** "

    def _figure(self, node: LatexEnvironmentNode, l2tobj: LatexNodes2Text) -> str:
        caption = _caption(node)
        if caption is None:
            return ""
        text = " ".join(l2tobj.nodelist_to_text([_argument_node(caption, -1)]).split())
        # Sub-captions ((a), (b)) belong to the figure; they come after its caption.
        sub = [
            " ".join(l2tobj.nodelist_to_text([_argument_node(item, -1)]).split())
            for item in _captions(node, sub_figures=True)
        ]
        full = " ".join(
            [text, *(f"({chr(97 + i)}) {line}" for i, line in enumerate(sub))]
        )
        number = self._numbers.get(id(node), 0)
        files = [
            argument
            for item in _walk(list(_children(node)))
            if isinstance(item, LatexMacroNode)
            and item.macroname == "includegraphics"
            and (argument := _argument(item, -1))
        ]
        label = next(
            (
                argument.strip()
                for item in _walk(list(_children(node)))
                if isinstance(item, LatexMacroNode)
                and item.macroname == "label"
                and (argument := _argument(item, -1))
            ),
            "",
        )
        self.figures.append(
            PaperFigure(
                number=number,
                caption=full,
                label=label,
                files=[file.strip() for file in files],
                section=self._section_id,
            )
        )
        return f"\n\n[Figure {number}: {full}]\n\n"

    def _table(self, node: LatexEnvironmentNode, l2tobj: LatexNodes2Text) -> str:
        caption = _caption(node)
        if caption is None:
            return ""
        text = " ".join(l2tobj.nodelist_to_text([_argument_node(caption, -1)]).split())
        return f"\n\n[Table {self._numbers.get(id(node), 0)}: {text}]\n\n"

    def _algorithm(self, node: LatexEnvironmentNode, l2tobj: LatexNodes2Text) -> str:
        """An algorithm is named by its caption; its steps are in the paper's text."""
        caption = _caption(node)
        if caption is None:
            return ""
        text = " ".join(l2tobj.nodelist_to_text([_argument_node(caption, -1)]).split())
        return f"\n\n[Algorithm: {text}]\n\n"

    def _list(self, node: LatexEnvironmentNode, l2tobj: LatexNodes2Text) -> str:
        items: list[tuple[LatexNode | None, list[LatexNode]]] = []
        for child in node.nodelist:
            if isinstance(child, LatexMacroNode) and child.macroname == "item":
                items.append((_argument_node(child, 0), []))  # \item[term]
            elif items:
                items[-1][1].append(child)
        ordered = node.environmentname == "enumerate"
        lines = []
        for index, (term, parts) in enumerate(items, start=1):
            text = " ".join(l2tobj.nodelist_to_text(parts).split())
            if term is not None:
                text = f"**{' '.join(l2tobj.nodelist_to_text([term]).split())}** {text}"
            lines.append(f"{index}. {text}" if ordered else f"- {text}")
        return "\n\n" + "\n".join(lines) + "\n\n"


# ---------------------------------------------------------------------------
# Walking the node tree
# ---------------------------------------------------------------------------


def _children(node: LatexNode) -> Iterator[LatexNode]:
    """The nodes inside ``node``: a macro's and an environment's arguments, then its body."""
    argd = getattr(node, "nodeargd", None)
    if argd is not None and argd.argnlist:
        yield from (argument for argument in argd.argnlist if argument is not None)
    if isinstance(node, (LatexGroupNode, LatexEnvironmentNode, LatexMathNode)):
        yield from node.nodelist or []


def _walk(nodes: list[LatexNode]) -> Iterator[LatexNode]:
    """Every node under ``nodes``, in document order."""
    for node in nodes:
        yield node
        yield from _walk(list(_children(node)))


def _argument_node(node: LatexNode, index: int) -> LatexNode | None:
    argd = getattr(node, "nodeargd", None)
    if argd is None or not argd.argnlist:
        return None
    return argd.argnlist[index]


def _argument(node: LatexNode, index: int) -> str | None:
    """The source of an argument without its braces."""
    argument = _argument_node(node, index)
    if argument is None:
        return None
    text = argument.latex_verbatim()
    return text[1:-1] if isinstance(argument, LatexGroupNode) else text


def _starred(node: LatexMacroNode) -> bool:
    first = _argument_node(node, 0)
    return first is not None and first.latex_verbatim() == "*"


def _captions(node: LatexNode, *, sub_figures: bool) -> list[LatexMacroNode]:
    """The ``\\caption`` macros of a float; ``sub_figures`` picks those nested in sub-floats."""
    found: list[LatexMacroNode] = []

    def visit(items: list[LatexNode], inside: bool) -> None:
        for item in items:
            if (
                isinstance(item, LatexMacroNode)
                and item.macroname == "caption"
                and not _starred(item)
            ):
                if inside == sub_figures:
                    found.append(item)
                continue
            nested = (
                isinstance(item, LatexEnvironmentNode)
                and item.environmentname in SUB_FIGURE_ENVS
            )
            visit(list(_children(item)), inside or nested)

    visit(list(_children(node)), False)
    return found


def _caption(node: LatexNode) -> LatexMacroNode | None:
    """The float's own caption (the last one that is not a sub-figure's), if it has one."""
    captions = _captions(node, sub_figures=False)
    return captions[-1] if captions else None


# ---------------------------------------------------------------------------
# Tidying the converted text
# ---------------------------------------------------------------------------


def _tidy(text: str) -> str:
    """Reflow paragraphs, keep display math, lists and placeholders as blocks."""
    text = text.replace("\u00a0", " ").replace("\r", "")
    blocks = []
    for block in re.split(r"\n\s*\n", text):
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if not lines:
            continue
        keep = lines[0].startswith(
            ("$$", "- ", "[Figure", "[Table", "[Algorithm")
        ) or re.match(r"\d+\. ", lines[0])
        blocks.append("\n".join(lines) if keep else " ".join(" ".join(lines).split()))
    return "\n\n".join(blocks)
