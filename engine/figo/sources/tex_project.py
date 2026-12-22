"""A LaTeX project on disk: which file is the paper, and its text made plain.

``load_project`` turns a project directory into one string a parser can read:

1. the main file is found (arXiv's ``00README.json`` names it; otherwise it is
   the file with ``\\begin{document}`` that no other file includes);
2. comments are removed, and so are ``comment`` environments and ``\\iffalse``
   blocks: authors hide text this way, and a commented ``\\input`` must not be
   followed;
3. ``\\input``, ``\\include`` and ``\\subfile`` are replaced by the files they
   name;
4. the author's own macros (``\\newcommand``, ``\\def``,
   ``\\DeclareMathOperator``) are expanded, in text and in math alike, so
   ``\\ours`` reads as the method's name and a formula does not carry a macro
   our TeX has never heard of.

The project is untrusted: a file outside the project directory is never read,
whatever an ``\\input`` says, and expansion has a size limit.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from figo.utils.logging import get_logger

logger = get_logger("tex_project")

#: ``\input`` inside ``\input`` this deep is a cycle or a mistake.
MAX_INCLUDE_DEPTH = 20
#: Macros that expand to macros: how many rounds before giving up on a cycle.
MAX_MACRO_DEPTH = 6
#: The expanded paper may not grow past this: a macro bomb stops here.
MAX_TEXT_CHARS = 8_000_000
#: Names a paper may "define" that would change typesetting, not content.
_STRUCTURAL = frozenset(
    [
        "section",
        "subsection",
        "subsubsection",
        "paragraph",
        "subparagraph",
        "chapter",
        "part",
        "caption",
        "figurename",
        "tablename",
        "thefigure",
        "thetable",
        "thesection",
        "maketitle",
        "abstractname",
        "bibname",
        "refname",
        "baselinestretch",
        "arraystretch",
        "tabcolsep",
    ]
)


class LatexSourceError(ValueError):
    """The project has no paper in it, or its text cannot be made plain."""


@dataclass
class TexProject:
    """A project's paper as one plain string."""

    root: Path
    #: The main file, relative to ``root``, as a POSIX path.
    main: str
    #: Includes, comments, and user macros dealt with; see the module docstring.
    text: str
    #: Files that were included, relative to ``root``.
    included: list[str] = field(default_factory=list)

    @property
    def base(self) -> Path:
        """The directory relative paths (graphics, includes) start from."""
        return (self.root / self.main).parent


# ---------------------------------------------------------------------------
# The main file
# ---------------------------------------------------------------------------

_INCLUDE = re.compile(
    # The lookahead keeps \includegraphics, \includeonly and \inputenc out.
    r"\\(?P<command>input|include|subfile)(?![a-zA-Z@])\s*"
    r"(?:\{\s*(?P<braced>[^{}]*?)\s*\}|(?P<bare>[^\s{}\\]+))"
)


def find_main(root: Path) -> str:
    """The main ``.tex`` file of the project at ``root``, relative to it.

    Raises:
        LatexSourceError: If there is no LaTeX file, or no way to tell which is the paper.
    """
    readme = root / "00README.json"
    if readme.is_file():
        try:
            declared = json.loads(readme.read_text(encoding="utf-8")).get("sources", [])
        except (ValueError, OSError):
            declared = []
        for source in declared if isinstance(declared, list) else []:
            if not isinstance(source, dict) or source.get("usage") != "toplevel":
                continue
            name = source.get("filename")
            if isinstance(name, str) and _is_file_inside(root, root / name):
                return Path(name).as_posix()
    files = sorted(p for p in root.rglob("*.tex") if _inside(root, p))
    if not files:
        raise LatexSourceError("the project has no .tex file")
    texts = {p: _read(p) for p in files}
    candidates = [
        p for p, text in texts.items() if r"\begin{document}" in strip_comments(text)
    ]
    if not candidates:
        if len(files) == 1:
            return files[0].relative_to(root).as_posix()
        raise LatexSourceError(
            "no .tex file has \\begin{document}; name the main file in 00README.json"
        )
    if len(candidates) > 1:
        included = {
            target
            for text in texts.values()
            for match in _INCLUDE.finditer(strip_comments(text))
            if (target := _resolve(root, root, match["braced"] or match["bare"]))
            is not None
        }
        candidates = [
            p for p in candidates if p.resolve() not in included
        ] or candidates
    named = [
        p
        for p in candidates
        if p.stem.lower() in {"main", "paper", "ms", "manuscript", "article"}
    ]
    best = max(named or candidates, key=lambda p: p.stat().st_size)
    return best.relative_to(root).as_posix()


# ---------------------------------------------------------------------------
# Making the text plain
# ---------------------------------------------------------------------------

_VERBATIM = re.compile(
    r"\\begin\{(verbatim\*?|Verbatim|lstlisting|minted)\}.*?\\end\{\1\}", re.DOTALL
)
_COMMENT = re.compile(r"^((?:[^%\\\n]|\\.)*)%.*$", re.MULTILINE)
_COMMENT_ENV = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.DOTALL)
_IF = re.compile(r"\\(iffalse|if[a-zA-Z]*|fi)(?![a-zA-Z])")


def strip_comments(text: str) -> str:
    r"""``text`` without comments, ``comment`` environments, and ``\iffalse`` blocks.

    A ``%`` after an even number of backslashes starts a comment (``\%`` does
    not), a line that was only a comment disappears whole so it cannot turn into
    a paragraph break, and verbatim blocks are left as they are.
    """
    parts, last = [], 0
    for block in _VERBATIM.finditer(text):
        parts.append(_strip_plain(text[last : block.start()]))
        parts.append(block.group(0))
        last = block.end()
    parts.append(_strip_plain(text[last:]))
    return "".join(parts)


def _strip_plain(text: str) -> str:
    def drop(match: re.Match[str]) -> str:
        # A line of nothing but a comment leaves no line behind.
        return "\x00" if not match.group(1).strip() else match.group(1)

    text = _COMMENT.sub(drop, text)
    text = re.sub(r"\x00\n?", "", text)
    text = _COMMENT_ENV.sub("", text)
    return _strip_iffalse(text)


def _strip_iffalse(text: str) -> str:
    r"""Remove ``\iffalse ... \fi``, counting the conditionals nested inside."""
    out, position = [], 0
    while (start := text.find(r"\iffalse", position)) != -1:
        out.append(text[position:start])
        depth, cursor = 1, start + len(r"\iffalse")
        for match in _IF.finditer(text, cursor):
            depth += -1 if match.group(1) == "fi" else 1
            if depth == 0:
                cursor = match.end()
                break
        else:
            cursor = len(text)  # an \iffalse never closed hides the rest, as TeX would
        position = cursor
    out.append(text[position:])
    return "".join(out)


def load_project(root: Path, main: str | None = None) -> TexProject:
    """Read the paper of the LaTeX project at ``root``.

    Args:
        root: The project directory.
        main: The main file, relative to ``root``; found when not given.

    Raises:
        LatexSourceError: If there is no paper, an include cycle, or a macro bomb.
    """
    root = root.resolve()
    main = main or find_main(root)
    path = root / main
    if not path.is_file() or not _inside(root, path):
        raise LatexSourceError(f"the main file {main!r} is not in the project")
    included: list[str] = []
    merged = _expand_includes(root, path, [path.resolve()], included)
    macros = _collect_macros(merged, root, path.parent)
    text = _expand_macros(macros.text, macros.table)
    if len(text) > MAX_TEXT_CHARS:
        raise LatexSourceError("the paper expands to too much text (a runaway macro?)")
    return TexProject(root=root, main=main, text=text, included=included)


def _expand_includes(
    root: Path, path: Path, stack: list[Path], included: list[str]
) -> str:
    text = strip_comments(_read(path))
    if len(stack) > MAX_INCLUDE_DEPTH:
        raise LatexSourceError(
            f"\\input nests more than {MAX_INCLUDE_DEPTH} deep at {path.name}"
        )

    def replace(match: re.Match[str]) -> str:
        name = match["braced"] or match["bare"]
        target = _resolve(root, path.parent, name)
        if target is None:
            logger.debug("no file for \\%s{%s}; left out", match["command"], name)
            return ""
        if target in stack:
            raise LatexSourceError(
                f"\\input cycle: {path.name} includes {target.name} again"
            )
        included.append(target.relative_to(root).as_posix())
        body = _expand_includes(root, target, [*stack, target], included)
        if match["command"] == "subfile":
            document = re.search(
                r"\\begin\{document\}(.*)\\end\{document\}", body, re.DOTALL
            )
            body = document.group(1) if document else body
        return f"\n{body}\n"

    return _INCLUDE.sub(replace, text)


def _resolve(root: Path, base: Path, name: str) -> Path | None:
    """The file ``\\input{name}`` means, if it is a file inside the project."""
    for directory in dict.fromkeys((base, root)):
        for candidate in (directory / name, directory / f"{name}.tex"):
            if _is_file_inside(root, candidate):
                return candidate.resolve()
    return None


def _is_file_inside(root: Path, path: Path) -> bool:
    """Whether ``path`` is a file under ``root``, once links are followed.

    A name no file system accepts (too long, a NUL byte) is simply not a file.
    """
    try:
        return path.is_file() and path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def _inside(root: Path, path: Path) -> bool:
    """Whether ``path`` is under ``root`` once links are followed."""
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def _read(path: Path) -> str:
    # arXiv sources come in UTF-8, Latin-1 and worse; a wrong guess for a
    # character is better than a paper that cannot be read.
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")  # every byte is a character in Latin-1


# ---------------------------------------------------------------------------
# The author's own macros
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Macro:
    """A user macro: how many arguments it takes, an optional first one's default, its body."""

    arity: int
    default: str | None
    body: str


@dataclass
class _Collected:
    text: str
    table: dict[str, Macro]


_DEFINITION = re.compile(
    r"\\(?P<kind>newcommand|renewcommand|providecommand|DeclareRobustCommand|def|gdef"
    r"|DeclareMathOperator)(?![a-zA-Z@])(?P<star>\*?)"
)
_MAKEATLETTER = re.compile(r"\\makeatletter.*?\\makeatother", re.DOTALL)
_USEPACKAGE = re.compile(r"\\usepackage(?:\[[^\]]*\])?\{([^}]*)\}")


def _collect_macros(text: str, root: Path, base: Path) -> _Collected:
    """The macro definitions in ``text`` and in the project's own style files, and ``text`` without them."""
    table: dict[str, Macro] = {}
    for package in _USEPACKAGE.finditer(text):
        for name in package[1].split(","):
            style = _resolve(root, base, f"{name.strip()}.sty")
            if style is not None:
                _definitions(strip_comments(_read(style)), table)
    text = _MAKEATLETTER.sub("", text)
    return _Collected(_definitions(text, table), table)


def _definitions(text: str, table: dict[str, Macro]) -> str:
    """Move the definitions in ``text`` into ``table``; return the text without them."""
    out, position = [], 0
    while match := _DEFINITION.search(text, position):
        parsed = _parse_definition(text, match)
        if parsed is None:
            out.append(text[position : match.end()])
            position = match.end()
            continue
        name, macro, end = parsed
        out.append(text[position : match.start()])
        position = end
        if name not in _STRUCTURAL and "@" not in name:
            table[name] = macro
    out.append(text[position:])
    return "".join(out)


def _parse_definition(text: str, match: re.Match[str]) -> tuple[str, Macro, int] | None:
    """``(name, macro, end)`` of the definition that starts at ``match``, or ``None`` if malformed."""
    kind, cursor = match["kind"], match.end()
    cursor = _skip_space(text, cursor)
    if text.startswith("{", cursor):
        close = _balanced(text, cursor)
        name_text = text[cursor + 1 : close - 1].strip() if close else ""
        cursor = close or cursor
    else:
        name_match = re.compile(r"\\[a-zA-Z@]+|\\.").match(text, cursor)
        name_text = name_match.group(0) if name_match else ""
        cursor = name_match.end() if name_match else cursor
    if not re.fullmatch(r"\\[a-zA-Z@]+", name_text) or cursor is None:
        return None
    name = name_text[1:]
    arity, default = 0, None
    if kind in ("def", "gdef"):
        # \def\name#1#2{body}: the parameter text is #1#2.
        parameters = re.compile(r"(?:#\d)*").match(text, cursor)
        assert parameters is not None  # the pattern matches the empty string
        arity = len(re.findall(r"#\d", parameters.group(0)))
        cursor = parameters.end()
    elif kind != "DeclareMathOperator":
        cursor = _skip_space(text, cursor)
        if text.startswith("[", cursor):
            count = re.compile(r"\[\s*(\d)\s*\]").match(text, cursor)
            if count is None:
                return None
            arity, cursor = int(count.group(1)), count.end()
            cursor = _skip_space(text, cursor)
            if text.startswith("[", cursor):
                close = text.find("]", cursor)
                if close == -1:
                    return None
                default, cursor = text[cursor + 1 : close], close + 1
    cursor = _skip_space(text, cursor)
    if not text.startswith("{", cursor):
        return None
    close = _balanced(text, cursor)
    if close is None:
        return None
    body = text[cursor + 1 : close - 1]
    if kind == "DeclareMathOperator":
        body = rf"\operatorname{match['star']}{{{body}}}"
    return name, Macro(arity, default, body), close


def _expand_macros(text: str, table: dict[str, Macro]) -> str:
    if not table:
        return text
    names = "|".join(sorted(map(re.escape, table), key=len, reverse=True))
    pattern = re.compile(rf"\\({names})(?![a-zA-Z@])")
    for _ in range(MAX_MACRO_DEPTH):
        out, position, changed, produced = [], 0, False, 0
        while match := pattern.search(text, position):
            macro = table[match.group(1)]
            arguments, end = _arguments(text, match.end(), macro)
            if arguments is None:
                out.append(text[position : match.end()])
                position = match.end()
                continue
            body = macro.body
            for index in range(macro.arity, 0, -1):
                body = body.replace(f"#{index}", arguments[index - 1])
            body = body.replace(r"\xspace", "")
            if macro.arity == 0 and text.startswith("{}", end):
                end += 2  # \ours{} : the braces only protect the space after the name
            out.append(text[position : match.start()])
            out.append(body)
            produced += match.start() - position + len(body)
            position, changed = end, True
            if produced > MAX_TEXT_CHARS:
                raise LatexSourceError("macro expansion grows without end")
        out.append(text[position:])
        text = "".join(out)
        if not changed:
            break
    return text


def _arguments(text: str, cursor: int, macro: Macro) -> tuple[list[str] | None, int]:
    """The arguments a macro call takes from ``text`` at ``cursor``, and where the call ends."""
    arguments: list[str] = []
    for index in range(macro.arity):
        cursor = _skip_space(text, cursor)
        if index == 0 and macro.default is not None:
            if text.startswith("[", cursor) and (close := text.find("]", cursor)) != -1:
                arguments.append(text[cursor + 1 : close])
                cursor = close + 1
            else:
                arguments.append(macro.default)
            continue
        if text.startswith("{", cursor):
            close = _balanced(text, cursor)
            if close is None:
                return None, cursor
            arguments.append(text[cursor + 1 : close - 1])
            cursor = close
        elif token := re.compile(r"\\[a-zA-Z]+|\\.|.", re.DOTALL).match(text, cursor):
            arguments.append(token.group(0))  # an argument may be one bare token
            cursor = token.end()
        else:
            return None, cursor
    return arguments, cursor


def _skip_space(text: str, cursor: int) -> int:
    while cursor < len(text) and text[cursor] in " \t\r\n":
        cursor += 1
    return cursor


def _balanced(text: str, start: int) -> int | None:
    """The index just past the ``}`` that closes the ``{`` at ``start``; ``None`` if it never closes."""
    depth, cursor = 0, start
    while cursor < len(text):
        char = text[cursor]
        if char == "\\":
            cursor += 2
            continue
        depth += {"{": 1, "}": -1}.get(char, 0)
        cursor += 1
        if depth == 0:
            return cursor
    return None
