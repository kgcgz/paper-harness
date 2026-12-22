"""What the spec session found on the web, and whether it looked at other papers' figures.

Looking up how other papers draw the same parts gives better figures, so the
spec session is told to research before it writes the brief (the spec prompt
and the ``web-research`` skill): open the closest prior work's method figure
and a reference for each concrete thing, and cite them in ``notes/sources.md``.
It is an instruction, not a gate: ``submit_spec`` freezes the spec either way, and
:func:`research_note` says in its result when no other paper was looked at.

The evidence is the fetch log (:class:`FetchLog`), which only the web tools
write, under the pack's harness state: a line in ``sources.md`` counts only
when its URL was really opened in this pack. A page of the paper being drawn
does not count: it answers what the paper says, not how others drew it. A
``## Searched`` section (the queries, and why their results were not used)
also counts as research done.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

#: How much one spec session may look up (a cap on lookups per spec session): enough
#: for a baseline and each concrete entity, not an open-ended crawl.
MAX_SEARCHES = 8
MAX_FETCHES = 6

_URL = re.compile(r"https?://[^\s)>\]]+")
_SEARCHED = re.compile(r"^##\s+searched\b", re.IGNORECASE | re.MULTILINE)
_ARXIV_ID = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b")


class FetchLog:
    """The URLs ``web_fetch`` opened and the searches made, one JSON line each.

    It lives in the pack's harness state, which the agent cannot write, so the
    spec's research check reads only what the tools did.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def entries(self) -> list[dict[str, str]]:
        if not self.path.is_file():
            return []
        lines = self.path.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def count(self, kind: str) -> int:
        return sum(1 for entry in self.entries() if entry["kind"] == kind)

    def fetched(self) -> set[str]:
        return {_normal(e["url"]) for e in self.entries() if e["kind"] == "fetch"}

    def record(self, kind: str, value: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        key = "url" if kind == "fetch" else "query"
        with self.path.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"kind": kind, key: value}, ensure_ascii=False) + "\n")


def research_note(sources: Path, log: FetchLog, *, own: OwnPaper) -> str | None:
    """A note for ``submit_spec``'s result when no other paper's figure or page
    was opened and cited; ``None`` when one was, or a search is recorded."""
    text = sources.read_text(encoding="utf-8") if sources.is_file() else ""
    cited = {_normal(url) for url in _URL.findall(text)}
    others = [url for url in cited & log.fetched() if not own.matches(url)]
    if others or _SEARCHED.search(text):
        return None
    return (
        "no other paper's figure was opened and cited in notes/sources.md; the "
        "`web-research` skill recommends it before the brief"
    )


class OwnPaper:
    """Recognizes a URL of the paper being drawn, by its arXiv id or title."""

    def __init__(self, *, arxiv: str | None, title: str) -> None:
        match = _ARXIV_ID.search(arxiv or "")
        self.arxiv = match.group(1) if match else None
        words = re.findall(r"[a-z0-9]+", title.lower())
        # A title too short to be distinctive ("Method") matches nothing.
        self.slug = "-".join(words) if len(words) >= 3 else None

    def matches(self, url: str) -> bool:
        if self.arxiv and self.arxiv in url:
            return True
        if self.slug is None:
            return False
        path = "-".join(re.findall(r"[a-z0-9]+", urlparse(url).path.lower()))
        return self.slug in path


def _normal(url: str) -> str:
    """A URL as cited and as fetched compare equal: no trailing punctuation or slash."""
    return url.rstrip(".,;:'\"").rstrip("/")
