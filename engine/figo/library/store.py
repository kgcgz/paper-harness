"""Where exemplars live: ``<home>/library/paper/``, one PNG and one record each.

    library/paper/
      index.json                          every record, the search reads only this
      <topic>/<source>/<name>.png         the figure, under its primary topic
      unlabeled/<source>/<name>.png       a figure with no topic yet

The folders are for a person browsing the library; the index is the truth.
A figure's file follows its record: when its primary topic changes, the
next :meth:`Library.save` moves it.

A record holds what retrieval and the image model need: the caption, a
method excerpt, the paper, the labels. Ids are ``<source>/<name>``, unique
across sources; adding an id again replaces it.

Every figure is reviewed by a person before it is used: only those marked
``keep`` (:meth:`Library.usable`) are searched and sent to the image model.
An imported figure waits unreviewed; a blurry or badly cropped one is marked
``drop`` and stays out. The review is written into the index by hand.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args

from figo.utils.config import home_dir
from figo.utils.io import read_json, write_bytes_atomic, write_json_atomic

INDEX = "index.json"
#: The folder of figures with no topic yet.
UNLABELED = "unlabeled"


def library_dir() -> Path:
    """Where the user's libraries live: ``<home>/library``, with ``paper/``
    (method figures, this module) and ``poster/`` (:mod:`figo.library.posters`)."""
    return home_dir() / "library"


def paper_dir() -> Path:
    """Where the exemplar library of method figures lives: ``<home>/library/paper``."""
    return library_dir() / "paper"


#: A person's verdict on a figure; "" until reviewed.
Review = Literal["", "keep", "drop"]


@dataclass
class Exemplar:
    """One figure of another paper, with what it is about."""

    #: ``<source>/<name>``, e.g. ``paperbanana-ref/ref_1``.
    id: str
    #: The paper's title (or file name), used to keep a paper out of its own run.
    paper: str
    caption: str
    #: The method section the figure illustrates, trimmed.
    text: str = ""
    #: :data:`~figo.library.taxonomy.TOPICS` ids, primary first.
    topics: list[str] = field(default_factory=list)
    #: A :data:`~figo.library.taxonomy.STRUCTURES` id, or "" until labeled.
    structure: str = ""
    #: Where it came from, as the source gave it (venue, original category, URL).
    origin: dict[str, Any] = field(default_factory=dict)
    review: Review = ""
    #: How the figure is drawn, read once from the picture
    #: (:func:`figo.library.importers.analyze`); "" until read.
    analysis: str = ""

    @property
    def source(self) -> str:
        return self.id.split("/", 1)[0]

    @property
    def topic(self) -> str:
        return self.topics[0] if self.topics else ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Library:
    """The exemplars under ``root``, indexed in one JSON file."""

    def __init__(self, root: Path) -> None:
        self.root = root
        index = root / INDEX
        records = read_json(index) if index.is_file() else []
        self._items = {item["id"]: Exemplar(**item) for item in records}
        #: Where each figure's file is now; :meth:`save` moves the ones whose
        #: record says otherwise.
        self._files = {e.id: self._file(e) for e in self._items.values()}

    @classmethod
    def default(cls) -> Library:
        return cls(paper_dir())

    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> list[Exemplar]:
        return list(self._items.values())

    def usable(self) -> list[Exemplar]:
        """The figures a person kept: the only ones runs search and send."""
        return [e for e in self._items.values() if e.review == "keep"]

    def review(self, verdicts: Mapping[str, str]) -> dict[str, int]:
        """Record a person's verdicts and save; returns how many of each were
        applied. Unknown ids and verdicts are skipped, so a stale or edited
        verdict file cannot add anything."""
        applied = {"keep": 0, "drop": 0, "": 0, "skipped": 0}
        for exemplar_id, verdict in verdicts.items():
            exemplar = self._items.get(exemplar_id)
            if exemplar is None or verdict not in get_args(Review):
                applied["skipped"] += 1
                continue
            exemplar.review = verdict  # type: ignore[assignment]
            applied[verdict] += 1
        self.save()
        return applied

    def review_counts(self) -> dict[str, int]:
        """Figures per verdict, "" for those not reviewed yet."""
        counts = dict.fromkeys(get_args(Review), 0)
        for exemplar in self._items.values():
            counts[exemplar.review] += 1
        return counts

    def get(self, exemplar_id: str) -> Exemplar:
        """Raises: KeyError if there is no such exemplar."""
        return self._items[exemplar_id]

    def image_path(self, exemplar_id: str) -> Path:
        """The figure's file.

        Raises: KeyError if there is no such exemplar.
        """
        return self._files[exemplar_id]

    def _file(self, exemplar: Exemplar) -> Path:
        return self.root / (exemplar.topic or UNLABELED) / f"{exemplar.id}.png"

    def add(self, exemplar: Exemplar, png: bytes) -> None:
        """Store the figure and keep its record; call :meth:`save`
        after a batch. Importing a figure again keeps its review, labels, and
        analysis: work a person or a model did."""
        if previous := self._items.get(exemplar.id):
            exemplar.review = previous.review
            exemplar.structure = exemplar.structure or previous.structure
            exemplar.topics = exemplar.topics or previous.topics
            exemplar.analysis = exemplar.analysis or previous.analysis
            self._files[exemplar.id].unlink(missing_ok=True)
        path = self._file(exemplar)
        write_bytes_atomic(path, png)
        self._items[exemplar.id] = exemplar
        self._files[exemplar.id] = path

    def remove(self, exemplar_ids: Iterable[str]) -> int:
        """Delete these figures, file and record; returns how many. Call
        :meth:`save` after."""
        removed = 0
        for exemplar_id in exemplar_ids:
            if self._items.pop(exemplar_id, None) is not None:
                self._files.pop(exemplar_id).unlink(missing_ok=True)
                removed += 1
        return removed

    def update(self, exemplar: Exemplar) -> None:
        self._items[exemplar.id] = exemplar

    def save(self) -> None:
        """Write the index, and move each file whose topic changed to its folder."""
        for exemplar in self._items.values():
            target = self._file(exemplar)
            if self._files[exemplar.id] != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                self._files[exemplar.id].replace(target)
                self._files[exemplar.id] = target
        write_json_atomic(
            self.root / INDEX, [item.to_dict() for item in self._items.values()]
        )
