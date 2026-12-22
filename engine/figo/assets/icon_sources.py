"""Where the icon library comes from: icon sets at pinned versions.

Two kinds of source, both read at a fixed version, so a build is
reproducible:

- Iconify's packages (``@iconify-json/<prefix>``): one JSON file holds a set's
  icons as SVG bodies on a shared grid, with aliases (other names for the same
  icon) and, in ``metadata.json``, categories. ``info.json`` names the license
  and the author.
- Bioicons, a GitHub repository of science illustrations at one commit, read
  as one archive from GitHub:
  ``static/icons/<license>/<Category>/<author>/<Name>.svg``, so each file's
  path carries its license, category, and author.

:data:`SOURCES` is the library's content, in search order: sets drawn as
recolorable lines first (they take the figure's ink), then logos, then
colored illustrations.
"""

from __future__ import annotations

import io
import re
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from figo.utils.logging import get_logger

logger = get_logger("icons")

TIMEOUT_S = 60.0
SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg"'


@dataclass(frozen=True)
class Entry:
    """One icon as a source gives it, before cleaning."""

    set: str
    name: str
    svg: str
    #: Other names for it (Iconify aliases), searched like its name.
    aliases: tuple[str, ...] = ()
    category: str = ""
    license: str = ""
    author: str = ""
    #: Where it was read, for the pack's provenance.
    url: str = ""

    @property
    def ref(self) -> str:
        return f"{self.set}/{self.name}"


def slug(text: str) -> str:
    """A name as icon refs spell it: lowercase words joined by hyphens."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", text)
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@dataclass(frozen=True)
class IconifySet:
    prefix: str
    version: str
    #: What the set is for, shown to nobody but a reader of this list.
    note: str = field(default="", compare=False)

    @property
    def name(self) -> str:
        return self.prefix

    def _url(self, file: str) -> str:
        return f"https://cdn.jsdelivr.net/npm/@iconify-json/{self.prefix}@{self.version}/{file}"

    def entries(self, client: httpx.Client) -> Iterator[Entry]:
        data = _json(client, self._url("icons.json"))
        info = _json(client, self._url("info.json"))
        metadata = _json(client, self._url("metadata.json"), missing_ok=True) or {}
        category = {
            icon: name
            for name, icons in (metadata.get("categories") or {}).items()
            for icon in icons
        }
        aliases: dict[str, list[str]] = {}
        for alias, target in (data.get("aliases") or {}).items():
            # An alias that rotates or flips its parent is another drawing; skip it.
            if set(target) == {"parent"}:
                aliases.setdefault(target["parent"], []).append(alias)
        license_ = (info.get("license") or {}).get("spdx", "")
        author = (info.get("author") or {}).get("name", "")
        width, height = data.get("width", 16), data.get("height", 16)
        for name, icon in data["icons"].items():
            box = (icon.get("left", 0), icon.get("top", 0),
                   icon.get("width", width), icon.get("height", height))  # fmt: skip
            svg = f'{SVG_OPEN} viewBox="{" ".join(f"{v:g}" for v in box)}">{icon["body"]}</svg>'
            yield Entry(
                set=self.prefix, name=name, svg=svg,
                aliases=tuple(aliases.get(name, ())), category=category.get(name, ""),
                license=license_, author=author,
                url=self._url(f"icons.json#{name}"),
            )  # fmt: skip


@dataclass(frozen=True)
class Bioicons:
    commit: str
    repo: str = "duerrsimon/bioicons"
    name: str = "bioicons"

    def entries(self, client: httpx.Client) -> Iterator[Entry]:
        # One archive of the repository at the commit (about 230 MB, a minute),
        # read as a stream: thousands of single-file requests time out.
        url = f"https://codeload.github.com/{self.repo}/tar.gz/{self.commit}"
        with client.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            with tarfile.open(
                fileobj=_Stream(response.iter_bytes()), mode="r|gz"
            ) as tar:
                for member in tar:
                    # <repo>-<commit>/static/icons/<license>/<Category>/[<author>/]<Name>.svg
                    parts = member.name.split("/")[1:]
                    if not (member.isfile() and parts[:2] == ["static", "icons"]
                            and member.name.endswith(".svg") and len(parts) >= 5):  # fmt: skip
                        continue
                    file = tar.extractfile(member)
                    if file is None:
                        continue
                    license_, category, *rest = parts[2:]
                    author = rest[0] if len(rest) > 1 else ""
                    path = "/".join(parts)
                    yield Entry(
                        set=self.name, name=slug(rest[-1][:-4]),
                        svg=file.read().decode("utf-8", "replace"),
                        category=category.replace("_", " ").replace("-", " "),
                        license=license_, author=author.replace("_", " "),
                        url=f"https://github.com/{self.repo}/blob/{self.commit}/{quote(path)}",
                    )  # fmt: skip


class _Stream(io.RawIOBase):
    """Response chunks as a readable file, for ``tarfile``'s streaming mode."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks
        self._left = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        while not self._left:
            try:
                self._left = next(self._chunks)
            except StopIteration:
                return 0
        n = min(len(buffer), len(self._left))
        buffer[:n] = self._left[:n]
        self._left = self._left[n:]
        return n


def _json(client: httpx.Client, url: str, *, missing_ok: bool = False) -> dict:
    response = client.get(url, follow_redirects=True)
    if missing_ok and response.status_code == 404:
        return {}
    response.raise_for_status()
    return response.json()


#: The library, in search order, each set at a pinned version.
SOURCES: tuple[IconifySet | Bioicons, ...] = (
    IconifySet(
        "mdi", "1.2.3", "Material Design: the widest set, science and computing"
    ),
    IconifySet("carbon", "1.2.30", "IBM Carbon: AI, data, and cloud"),
    IconifySet("tabler", "1.2.46", "general line icons"),
    IconifySet("lucide", "1.2.157", "general line icons"),
    IconifySet("healthicons", "1.2.18", "medicine and health"),
    Bioicons("30f1dd71314bf99d22668318769e5f91834660ee"),
    IconifySet("simple-icons", "1.2.103", "brand logos, one color"),
    IconifySet("logos", "1.2.20", "brand logos, in color"),
    IconifySet("icon-park", "1.2.4", "colored icons"),
    IconifySet("fluent-emoji-flat", "1.2.6", "flat colored illustrations"),
)


def read_all(
    sources: tuple[IconifySet | Bioicons, ...] = SOURCES,
    transport: httpx.BaseTransport | None = None,
) -> Iterator[Entry]:
    """Every icon of ``sources``, set by set."""
    with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
        for source in sources:
            logger.info("reading the %s icons", source.name)
            yield from source.entries(client)
