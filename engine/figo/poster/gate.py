"""The gate: what is wrong with the poster, each finding naming the card and amount.

Three sources, in the order a reader is hurt by them: geometry (overflow,
hidden ink, blank, spread, small text; from the browser's measurements), the
page's static lint, and the frozen spec (claims, numbers, figures, words).
The poster passes when the list is empty.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from figo.poster import limits
from figo.poster.measure import CardFill
from figo.poster.spec import PosterSpec

WORD_RE = re.compile(r"[A-Za-z0-9][\w.%×+-]*")

LATEX_RE = re.compile(
    r"\\(?:cite[pt]?|ref|eqref|autoref|cref|label|textbf|textit|emph|url|footnote"
    r"|section|subsection|begin|end)\b|~\\cite"
)
PLACEHOLDER_RE = re.compile(
    r"\b(?:TODO|TBD|FIXME|XXX|lorem ipsum)\b|\[placeholder\]", re.IGNORECASE
)
MATH_RE = re.compile(r"\\\(.*?\\\)|\\\[.*?\\\]|\$[^$]+\$", re.DOTALL)
# Text in these elements is not read on the poster.
_HIDDEN = {"script", "style", "template", "noscript"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
         "source", "track", "wbr"}  # fmt: skip
# The page's frame: text placed directly in one of these is in no box a reader
# expects words in.
_FRAME_TAGS = {"", "html", "body"}
_FRAME_ROLES = {"poster", "column"}


class _Poster(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.roles: list[tuple[str, int]] = []
        self.cards: list[tuple[str, int]] = []
        self.images: list[tuple[str, int]] = []
        self.text: list[tuple[str, int]] = []
        # Text whose own element is the page's frame (body, the poster, a
        # column): no card, header, or figure holds it, so it is markup that
        # leaked, e.g. the tail of a comment whose opening was cut.
        self.loose: list[tuple[str, int]] = []
        # Open elements: (tag, its data-measure-role or "").
        self._stack: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        line = self.getpos()[0]
        role = a.get("data-measure-role", "")
        if role:
            self.roles.append((role, line))
            if role == "card":
                self.cards.append((a.get("data-section", ""), line))
        if tag == "img":
            self.images.append((a.get("src", ""), line))
        if tag not in _VOID:
            self._stack.append((tag, role))

    def handle_endtag(self, tag: str) -> None:
        if any(open_tag == tag for open_tag, _ in self._stack):
            while self._stack.pop()[0] != tag:
                pass

    def handle_data(self, data: str) -> None:
        if not data.strip() or _HIDDEN.intersection(t for t, _ in self._stack):
            return
        line = self.getpos()[0]
        self.text.append((data, line))
        parent, role = self._stack[-1] if self._stack else ("", "")
        if parent in _FRAME_TAGS or role in _FRAME_ROLES:
            self.loose.append((data, line))


def lint_poster(html: Path) -> list[str]:
    """What is wrong with the poster's HTML at ``html``, one finding per problem."""
    parser = _Poster()
    parser.feed(html.read_text(encoding="utf-8"))
    parser.close()
    roles = {role for role, _ in parser.roles}
    out = [
        f'no element has data-measure-role="{role}"; nothing can be measured'
        for role in ("poster", "column", "card")
        if role not in roles
    ]
    seen: dict[str, int] = {}
    for card, line in parser.cards:
        if not card:
            out.append(f"line {line}: a card has no data-section id")
        elif card in seen:
            out.append(f"line {line}: card id '{card}' repeats line {seen[card]}")
        else:
            seen[card] = line
    for data, line in parser.text:
        plain = MATH_RE.sub(" ", data)
        out.extend(
            f"line {line}: leftover text '{match.group(0)}' in \"{_clip(data)}\""
            for match in (*LATEX_RE.finditer(plain), *PLACEHOLDER_RE.finditer(plain))
        )
    for data, line in parser.loose:
        out.append(f'line {line}: text outside every card and header: "{_clip(data)}"')
    for src, line in parser.images:
        missing = _missing_image(src, html.parent)
        if missing:
            out.append(f"line {line}: image {missing}")
    return out


def _missing_image(src: str, base: Path) -> str | None:
    """Why the image at ``src`` cannot show, or ``None`` if it can (or is remote)."""
    if not src.strip():
        return "has no src"
    parts = urlsplit(src)
    if parts.scheme in {"http", "https", "data"}:
        return None
    path = Path(unquote(parts.path))
    path = path if path.is_absolute() else base / path
    return None if path.is_file() else f"'{src}' does not exist"


class _Card(HTMLParser):
    """The visible words, list items, images, and spec-marked elements' text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.words = 0
        self.bullets = 0
        self.images: list[str] = []
        self.marked: dict[str, str] = {}
        self._open: list[tuple[str, str | None]] = []  # (tag, spec id)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "li":
            self.bullets += 1
        if tag == "img":
            self.images.append(Path(a.get("src") or "").name)
        if tag in _VOID:
            return
        spec_id = a.get("data-spec-id")
        if spec_id:
            self.marked.setdefault(spec_id, "")
        self._open.append((tag, spec_id))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._open) - 1, -1, -1):
            if self._open[i][0] == tag:
                del self._open[i:]
                break

    def handle_data(self, data: str) -> None:
        self.words += len(WORD_RE.findall(data))
        for _, spec_id in self._open:
            if spec_id:
                self.marked[spec_id] += data


def spec_findings(spec: PosterSpec, cards: dict[str, str]) -> list[str]:
    """What the cards' fragments miss or overdo against the spec.

    Args:
        cards: Each card's fragment HTML, by card id.
    """
    out = []
    for section in spec.sections:
        name = f"card '{section.id}'"
        if section.id not in cards:
            out.append(f"{name} is in the spec but not in the template")
            continue
        parser = _Card()
        parser.feed(cards[section.id])
        parser.close()
        low, high = section.words or (0, parser.words)
        if parser.words < low:
            out.append(
                f"{name} has {parser.words} words; the spec asks for at least {low} "
                f"(add {low - parser.words})"
            )
        elif parser.words > high:
            out.append(
                f"{name} has {parser.words} words; the spec allows at most {high} "
                f"(cut {parser.words - high})"
            )
        if section.bullets_max is not None and parser.bullets > section.bullets_max:
            out.append(
                f"{name} has {parser.bullets} bullets; the spec allows "
                f"{section.bullets_max}"
            )
        for claim in section.claims:
            if claim.id not in parser.marked:
                out.append(
                    f"{name} does not make claim '{claim.id}' (\"{_clip(claim.text)}\"): "
                    f'mark the element that makes it with data-spec-id="{claim.id}"'
                )
                continue
            text = parser.marked[claim.id]
            missing = [n for n in claim.numbers if n not in text]
            if missing:
                out.append(
                    f"{name}'s claim '{claim.id}' lacks {', '.join(missing)} "
                    f"(the spec's numbers, verbatim)"
                )
        out.extend(
            f"{name} does not show figures/{figure}, which the spec puts there"
            for figure in section.figures
            if figure not in parser.images
        )
        known = {c.id for c in section.claims}
        out.extend(
            f'{name} marks data-spec-id="{spec_id}", which is not one of its '
            f"claims ({', '.join(sorted(known)) or 'none'})"
            for spec_id in parser.marked
            if spec_id not in known
        )
    return out


def _clip(text: str, size: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= size else text[: size - 1] + "…"


def judge(
    page: Path,
    cards: list[CardFill],
    spec: PosterSpec | None,
    fragments: dict[str, str],
) -> list[str]:
    """Every finding, ordered: lost content first, then underfill, then the rest."""
    findings = fill_findings(cards) + lint_poster(page)
    if spec is not None:
        findings += spec_findings(spec, fragments)
    return sorted(findings, key=_rank)


def _rank(finding: str) -> int:
    if any(word in finding for word in ("OVERFLOW", "SPILLAGE", " hides ")):
        return 0
    return 1 if (" is EMPTY" in finding or " is SPARSE" in finding) else 2


def fill_findings(cards: list[CardFill]) -> list[str]:
    """What is wrong with the cards' geometry, naming the card and the pixels."""
    out = []
    for c in cards:
        name = f"card '{c.id}'" if c.id else "a card without data-section"
        if c.verdict != "FULL":
            change = (
                f"cut {-c.need_px:.0f} px"
                if c.need_px < 0
                else f"add {c.need_px:.0f} px"
            )
            where = (
                f"leaves {c.slack_px:.0f} px blank at its bottom"
                if c.slack_px > 0
                else f"runs {-c.slack_px:.0f} px past its padding"
            )
            out.append(
                f"{name} is {c.verdict}: its content {where} (FULL leaves at most "
                f"{c.full_slack_px:.0f} px; {change})"
            )
        if c.painted_bottom is not None:
            past = c.painted_bottom - c.padding.y2
            if past > limits.PADDING_TOLERANCE_PX:
                out.append(
                    f"{name} has a painted block {past:.0f} px into its bottom padding"
                )
        for above, below, gap in c.voids:
            out.append(
                f"{name} has {gap:.0f} px blank between <{above['element']}> "
                f'"{above["text"][:24]}" and <{below["element"]}> "{below["text"][:24]}" '
                f"(at most {limits.INNER_VOID_LINES * c.line_px:.0f} px, "
                f"{limits.INNER_VOID_LINES:g} lines): the card is spread, not filled; "
                f"give it content or a smaller gap"
            )
        fill = c.figure_fill
        if c.figure and fill is not None and fill < limits.FIGURE_MIN_FILL:
            out.append(
                f"{name}'s figure {c.figure['src']} spans {fill:.1%} of the card on its "
                f"larger axis (at least {limits.FIGURE_MIN_FILL:.0%})"
            )
        if c.min_font and c.min_font["px"] < limits.MIN_TEXT_PX - 0.5:
            out.append(
                f'{name} sets "{c.min_font["text"]}" at {c.min_font["px"]:.0f} px '
                f"(at least {limits.MIN_TEXT_PX:.0f} px)"
            )
        for clip in c.clipped:
            # The card clipping its own overflow is the OVERFLOW reported above.
            if clip.get("self") and c.verdict in ("OVERFLOW", "SPILLAGE"):
                continue
            out.append(
                f"{name} hides {clip['px']:.0f} px of {clip['element']} "
                f'("{clip["text"]}") behind its overflow'
            )
    return out
