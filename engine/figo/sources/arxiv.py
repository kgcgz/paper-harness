"""arXiv as an input: an ID in, a paper's metadata, PDF, and LaTeX source out.

``arxiv.org`` serves three things this module uses, all over plain HTTPS:

* the Atom API (``export.arxiv.org/api/query``): title, authors, abstract, and
  the paper's current version;
* ``/pdf/<id>``: the compiled paper;
* ``/e-print/<id>``: the author's source package, which is a gzipped tarball
  for a project and a bare gzipped file for a single ``.tex``. A paper
  submitted as a PDF only has no source; the endpoint then returns the PDF.

arXiv asks programmatic clients to wait three seconds between requests, so
:class:`ArxivClient` spaces them out, and it caches every download under the
user's data directory by *versioned* ID: a rerun, a second mask variant, or
three runs of one paper download once, and the pack records the
exact version it was built from.

A source package is untrusted input from the network. Unpacking refuses
anything that would write outside its directory (absolute paths, ``..``,
links), and caps the number and total size of files before writing any.
"""

from __future__ import annotations

import gzip
import re
import tarfile
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

import httpx

from figo import __version__
from figo.utils.io import write_bytes_atomic
from figo.utils.logging import get_logger

logger = get_logger("arxiv")

API_URL = "https://export.arxiv.org/api/query"
PDF_URL = "https://arxiv.org/pdf/{id}"
SOURCE_URL = "https://arxiv.org/e-print/{id}"
#: arXiv's request: no more than one request every three seconds.
MIN_INTERVAL_S = 3.0
USER_AGENT = f"Figo/{__version__} (+https://github.com/jzx05/PaperHarness)"
#: Seconds to wait for a connection, and for the rest of a response.
CONNECT_TIMEOUT_S, READ_TIMEOUT_S = 15.0, 180.0
#: A busy arXiv answers 429 or 503; wait as it asks, a few times, then give up.
RETRIES = 3
MAX_RETRY_WAIT_S = 60.0
#: Failures of the connection itself, not of the request: a dropped handshake, a
#: stream cut mid-download, a timeout. They pass, so they are tried again; a
#: malformed URL or an unsupported scheme would not, so they are not.
_TRANSIENT = (
    httpx.ConnectError,
    httpx.TimeoutException,
    httpx.ReadError,
    httpx.WriteError,
    httpx.RemoteProtocolError,
)

#: Limits on an unpacked source package, checked before anything is written.
MAX_FILES = 5_000
MAX_FILE_BYTES = 150 * 1024 * 1024
MAX_TOTAL_BYTES = 400 * 1024 * 1024

_NEW_ID = r"\d{4}\.\d{4,5}"
_OLD_ID = r"[a-z]+(?:-[a-z]+)*(?:\.[A-Z]{2})?/\d{7}"
_ID = re.compile(rf"(?P<base>{_NEW_ID}|{_OLD_ID})(?:v(?P<version>\d+))?", re.IGNORECASE)
_URL = re.compile(
    r"^(?:https?://)?(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|e-print|src|html)/"
    r"(?P<id>[^?#\s]+?)(?:\.pdf)?(?:[?#].*)?$",
    re.IGNORECASE,
)
_ATOM = {
    "a": "http://www.w3.org/2005/Atom",
    "x": "http://arxiv.org/schemas/atom",
}


class ArxivError(RuntimeError):
    """arXiv could not give what was asked: no such paper, no source, or no network."""


@dataclass(frozen=True)
class ArxivId:
    """An arXiv identifier, with the version if one was given."""

    base: str
    version: int | None = None

    @property
    def text(self) -> str:
        return self.base if self.version is None else f"{self.base}v{self.version}"

    @property
    def directory(self) -> str:
        """The ID as one path component (old IDs contain a slash)."""
        return self.text.replace("/", "_")

    def with_version(self, version: int) -> ArxivId:
        return ArxivId(self.base, version)

    @classmethod
    def parse(cls, text: str) -> ArxivId | None:
        """The ID in ``text``: ``2605.11987``, ``2605.11987v2``, ``arXiv:...``, or a URL.

        Returns ``None`` when ``text`` is not an arXiv ID, which is how the
        command line tells an ID from a file name.
        """
        candidate = text.strip()
        if match := _URL.match(candidate):
            candidate = match["id"]
        candidate = re.sub(r"^arxiv:\s*", "", candidate, flags=re.IGNORECASE)
        found = _ID.fullmatch(candidate)
        if found is None:
            return None
        version = found["version"]
        return cls(found["base"], int(version) if version else None)


@dataclass
class ArxivRecord:
    """What the arXiv API knows about a paper."""

    id: ArxivId
    title: str
    abstract: str
    authors: list[str]
    categories: list[str] = field(default_factory=list)
    published: str = ""
    updated: str = ""
    comment: str = ""
    journal_ref: str = ""
    doi: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id.text,
            "title": self.title,
            "authors": self.authors,
            "abstract": self.abstract,
            "categories": self.categories,
            "published": self.published,
            "updated": self.updated,
            "comment": self.comment,
            "journal_ref": self.journal_ref,
            "doi": self.doi,
        }


class ArxivClient:
    """Fetch papers from arXiv politely, and keep what was fetched.

    Args:
        cache_dir: Where downloads are kept, one directory per versioned ID.
        transport: HTTP transport, for tests; they never reach the network.
        sleep: Called to wait out the request interval; tests pass a recorder.
        clock: Monotonic seconds, for the request interval.
        interval_s: Minimum time between two requests.
    """

    def __init__(
        self,
        cache_dir: Path,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        interval_s: float = MIN_INTERVAL_S,
    ) -> None:
        self._cache = cache_dir
        self._transport = transport
        self._sleep = sleep
        self._clock = clock
        self._interval = interval_s
        self._last_request: float | None = None
        #: One request at a time: the interval is per client, not per thread.
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # What to fetch
    # ------------------------------------------------------------------

    def record(self, arxiv_id: ArxivId) -> ArxivRecord:
        """The paper's metadata; its ``id`` carries the exact version.

        Raises:
            ArxivError: If there is no such paper, or arXiv cannot be reached.
        """
        wanted = arxiv_id.text
        if (path := self._cache / arxiv_id.directory / "meta.xml").is_file():
            return parse_record(path.read_text(encoding="utf-8"), arxiv_id)
        body = self._get(
            API_URL, params={"id_list": wanted}, what="the paper's record"
        ).text
        record = parse_record(body, arxiv_id)
        # Cached under the exact version, so an unversioned request never
        # serves a version that has since been replaced.
        self._write(record.id, "meta.xml", body.encode("utf-8"))
        return record

    def fetch_pdf(self, arxiv_id: ArxivId) -> Path:
        """The compiled paper, downloaded once.

        Raises:
            ArxivError: If arXiv does not return a PDF.
        """
        return self._fetch(arxiv_id, "paper.pdf", PDF_URL, b"%PDF", "the PDF")

    def fetch_source(self, arxiv_id: ArxivId) -> Path:
        """The author's source package (a gzip file), downloaded once.

        Raises:
            ArxivError: If the paper has no LaTeX source (a PDF-only
                submission) or arXiv does not return one.
        """
        return self._fetch(
            arxiv_id, "source.gz", SOURCE_URL, b"\x1f\x8b", "the LaTeX source"
        )

    # ------------------------------------------------------------------
    # Download and cache
    # ------------------------------------------------------------------

    def _fetch(
        self, arxiv_id: ArxivId, name: str, url: str, magic: bytes, what: str
    ) -> Path:
        path = self._cache / arxiv_id.directory / name
        if path.is_file():
            return path
        data = self._get(url.format(id=arxiv_id.text), what=what).content
        if not data.startswith(magic):
            if data.startswith(b"%PDF"):
                raise ArxivError(
                    f"arXiv:{arxiv_id.text} has no LaTeX source: it was submitted as a PDF only"
                )
            raise ArxivError(f"arXiv did not return {what} for {arxiv_id.text}")
        return self._write(arxiv_id, name, data)

    def _write(self, arxiv_id: ArxivId, name: str, data: bytes) -> Path:
        return write_bytes_atomic(self._cache / arxiv_id.directory / name, data)

    def _get(
        self, url: str, *, what: str, params: dict[str, str] | None = None
    ) -> httpx.Response:
        """One GET with arXiv's request interval, redirects, and patient retries."""
        timeout = httpx.Timeout(READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S)
        for attempt in range(RETRIES + 1):
            with self._lock:
                self._wait_for_turn()
                try:
                    with httpx.Client(
                        transport=self._transport,
                        timeout=timeout,
                        follow_redirects=True,
                        headers={"User-Agent": USER_AGENT},
                    ) as client:
                        response = client.get(url, params=params)
                except _TRANSIENT as exc:
                    if attempt >= RETRIES:
                        raise ArxivError(
                            f"could not reach arXiv for {what}: {exc}"
                        ) from exc
                    # The request interval still applies before the next attempt.
                    logger.warning(
                        "connection to arXiv failed (%s); trying again",
                        type(exc).__name__,
                    )
                    continue
                except httpx.HTTPError as exc:
                    raise ArxivError(
                        f"could not reach arXiv for {what}: {exc}"
                    ) from exc
                finally:
                    self._last_request = self._clock()
            if response.status_code in (429, 503) and attempt < RETRIES:
                wait = _retry_after(response, default=self._interval * (attempt + 2))
                logger.warning(
                    "arXiv is busy (%d); waiting %.0f s", response.status_code, wait
                )
                self._sleep(wait)
                continue
            if response.status_code == 404:
                raise ArxivError(f"arXiv has no {what} for this ID (HTTP 404)")
            if response.status_code != 200:
                raise ArxivError(
                    f"arXiv answered HTTP {response.status_code} for {what}"
                )
            return response
        raise ArxivError(
            f"arXiv stayed busy; try {what} again later"
        )  # pragma: no cover

    def _wait_for_turn(self) -> None:
        if self._last_request is None:
            return
        remaining = self._interval - (self._clock() - self._last_request)
        if remaining > 0:
            self._sleep(remaining)


def _retry_after(response: httpx.Response, *, default: float) -> float:
    """Seconds arXiv asked us to wait; ``Retry-After`` is seconds (dates are ignored)."""
    try:
        wait = float(response.headers.get("Retry-After", ""))
    except ValueError:
        wait = default
    return min(max(wait, 0.0), MAX_RETRY_WAIT_S)


def parse_record(body: str, asked: ArxivId) -> ArxivRecord:
    """Read the Atom response of ``export.arxiv.org/api/query`` for one paper.

    The ``id_list`` of a paper that does not exist still answers 200, with a
    single entry that describes the error.

    Raises:
        ArxivError: If the response has no such paper.
    """
    try:
        # The response comes from arXiv over HTTPS, not from the paper's author.
        feed = ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise ArxivError(f"arXiv's answer could not be read: {exc}") from exc
    entry = feed.find("a:entry", _ATOM)
    link = (
        entry.findtext("a:id", default="", namespaces=_ATOM)
        if entry is not None
        else ""
    )
    if entry is None or "/api/errors" in link:
        raise ArxivError(f"arXiv has no paper {asked.text!r}")
    found = ArxivId.parse(link.rsplit("/abs/", 1)[-1])
    if found is None:
        raise ArxivError(
            f"arXiv's answer for {asked.text!r} has no usable ID: {link!r}"
        )

    def text(path: str) -> str:
        return " ".join(entry.findtext(path, default="", namespaces=_ATOM).split())

    return ArxivRecord(
        id=found.with_version(asked.version)
        if found.version is None and asked.version
        else found,
        title=text("a:title"),
        abstract=text("a:summary"),
        authors=[
            " ".join(name.split())
            for name in (
                author.findtext("a:name", default="", namespaces=_ATOM)
                for author in entry.findall("a:author", _ATOM)
            )
            if name.strip()
        ],
        categories=[
            term
            for item in entry.findall("a:category", _ATOM)
            if (term := item.get("term"))
        ],
        published=text("a:published"),
        updated=text("a:updated"),
        comment=text("x:comment"),
        journal_ref=text("x:journal_ref"),
        doi=text("x:doi"),
    )


# ---------------------------------------------------------------------------
# Unpacking an untrusted source package
# ---------------------------------------------------------------------------


class SourceError(ValueError):
    """The package is not a usable LaTeX source, or it is unsafe to unpack."""


def unpack_source(archive: Path, destination: Path) -> Path:
    """Unpack a LaTeX source package into the empty directory ``destination``.

    Understands what arXiv serves (a gzipped tarball, or one gzipped file) and
    what a user brings (``.tar``, ``.tar.gz``, ``.tgz``, ``.zip``, a ``.tex``).

    Returns:
        ``destination``, which then holds the project's files.

    Raises:
        SourceError: If the package would write outside ``destination``, holds
            too many or too large files, or is not a recognized archive.
    """
    destination.mkdir(parents=True, exist_ok=True)
    with archive.open("rb") as stream:
        head = stream.read(4)
    if zipfile.is_zipfile(archive):
        _unzip(archive, destination)
    elif _is_tar(archive):
        _untar(archive, destination)
    elif head.startswith(b"\x1f\x8b"):
        # A single gzipped file: arXiv's form of a paper that is one .tex.
        data = _gunzip(archive)
        (destination / "main.tex").write_bytes(data)
    elif archive.suffix.lower() == ".tex":
        (destination / archive.name).write_bytes(archive.read_bytes())
    else:
        raise SourceError(
            f"{archive.name} is not a LaTeX source: expected .tar.gz, .tgz, .tar, .zip, or .tex"
        )
    return destination


def _is_tar(path: Path) -> bool:
    try:
        return tarfile.is_tarfile(path)
    except OSError:
        return False


def _gunzip(path: Path) -> bytes:
    """A gzip file's content, refusing one that expands past the file limit."""
    with gzip.open(path) as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise SourceError(f"{path.name} expands to more than {MAX_FILE_BYTES >> 20} MB")
    return data


def _untar(archive: Path, destination: Path) -> None:
    with tarfile.open(archive) as tar:
        files: list[tuple[str, int]] = []
        for count, member in enumerate(tar, start=1):
            # Reading the index lazily lets a package of millions of entries stop
            # at the limit instead of filling memory first.
            if count > MAX_FILES:
                raise SourceError(f"the archive holds more than {MAX_FILES} entries")
            if not _inside(member.name):
                raise SourceError(f"unsafe path in the archive: {member.name!r}")
            if member.isfile():
                files.append((member.name, member.size))
        _check_sizes(files, count=0)
        # The "data" filter refuses links that leave the directory, device
        # files, and absolute names, and strips permission bits: PEP 706.
        tar.extractall(destination, filter="data")


def _unzip(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        _check_sizes(
            [(info.filename, info.file_size) for info in infos if not info.is_dir()],
            len(infos),
        )
        for info in infos:
            if not _inside(info.filename):
                raise SourceError(f"unsafe path in the archive: {info.filename!r}")
        bundle.extractall(destination)


def _inside(name: str) -> bool:
    """Whether an archive member stays under the directory it is extracted to."""
    path = PurePosixPath(name.replace("\\", "/"))
    return (
        not path.is_absolute()
        and ".." not in path.parts
        and not re.match(r"^[A-Za-z]:", name)
    )


def _check_sizes(files: list[tuple[str, int]], count: int) -> None:
    """Refuse too many entries (``count``), a file that is too large, or too much in all."""
    if count > MAX_FILES:
        raise SourceError(
            f"the archive holds {count} entries; the limit is {MAX_FILES}"
        )
    for name, size in files:
        if size > MAX_FILE_BYTES:
            raise SourceError(
                f"{name} is {size >> 20} MB; the limit is {MAX_FILE_BYTES >> 20} MB"
            )
    total = sum(size for _, size in files)
    if total > MAX_TOTAL_BYTES:
        raise SourceError(
            f"the archive unpacks to {total >> 20} MB; the limit is {MAX_TOTAL_BYTES >> 20} MB"
        )
