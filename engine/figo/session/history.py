"""Revision history stored inside a pack.

Unlike RPent's per-session ``EnvState``, the history lives in the pack and
outlives any single agent session, so a figure can be checked again later and
revised from any earlier state. Every committed state becomes a numbered
revision under ``<pack>/.figo/revisions/`` holding the source snapshot
plus the render, scene, and check report: a session's baseline, the state
after a stateful tool call (``render``, a restore, a semantic edit) or an edit
with the agent's own tools, a verdict taken after unrendered edits, and the
final state.

The manifest ``revisions.json`` is the index: a revision exists once its entry
is written, and that happens only after all of its files are in place.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from figo.utils.clock import now
from figo.utils.io import (
    sha256,
    write_bytes_atomic,
    write_json_atomic,
    write_text_atomic,
)

#: Manifest of all revisions, rewritten in full on every change.
MANIFEST = "revisions.json"


def _write_artifact(path: Path, value: bytes | str | dict | list) -> None:
    """Store bytes as they are, text as UTF-8, and dicts and lists as JSON."""
    if isinstance(value, bytes):
        write_bytes_atomic(path, value)
    elif isinstance(value, str):
        write_text_atomic(path, value)
    else:
        write_json_atomic(path, value)


@dataclass
class Revision:
    """One committed state of the figure source."""

    index: int
    #: What produced it: ``baseline``, a stateful tool's name such as
    #: ``render``, ``verdict``, ``final``, or ``manual_check`` from the CLI.
    action: str
    source_name: str
    #: Hash of the source snapshot; tells whether the pack's source has
    #: changed since this revision.
    source_sha256: str
    #: Local time with UTC offset (ISO 8601).
    created_at: str
    #: Stored file names: the source snapshot first, then the artifacts.
    files: list[str] = field(default_factory=list)
    #: Small JSON summary kept in the manifest, e.g. check counts, renderer,
    #: geometry, and browser.
    summary: dict[str, Any] = field(default_factory=dict)
    #: The stateful tool call that produced it (``tool`` and ``arguments``), if any.
    command: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable copy."""
        return asdict(self)


class RevisionHistory:
    """Append-only revisions with a JSON manifest, safe across threads.

    Thread safety covers one instance: the manifest is read once at
    construction and rewritten from memory, so two instances (or processes)
    recording into one pack would overwrite each other's revisions.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._revisions: list[Revision] = []
        manifest = root / MANIFEST
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            self._revisions = [Revision(**item) for item in data.get("revisions", [])]

    def __len__(self) -> int:
        return len(self._revisions)

    def record(
        self,
        *,
        action: str,
        source_name: str,
        source: bytes,
        artifacts: Mapping[str, bytes | str | dict | list],
        summary: Mapping[str, Any] | None = None,
        command: Mapping[str, Any] | None = None,
    ) -> Revision:
        """Store the source snapshot and artifacts as the next revision.

        Args:
            action: What produced the revision, e.g. ``baseline`` or ``render``.
            source_name: Pack-relative name of the source file.
            source: Source bytes at commit time.
            artifacts: Extra files by name; dicts and lists are stored as JSON.
            summary: Small JSON summary kept in the manifest.
            command: The tool call that produced the revision, if any.

        Returns:
            The recorded revision.
        """
        with self._lock:
            index = len(self._revisions)
            directory = self.directory(index)
            directory.mkdir(parents=True, exist_ok=True)
            # Files first, manifest last. If a write fails, the revision never
            # reaches the manifest and the next record reuses its index and
            # directory.
            files = [source_name]
            write_bytes_atomic(directory / source_name, source)
            for name, value in artifacts.items():
                _write_artifact(directory / name, value)
                files.append(name)
            revision = Revision(
                index=index,
                action=action,
                source_name=source_name,
                source_sha256=sha256(source),
                created_at=now(),
                files=files,
                summary=dict(summary or {}),
                command=dict(command) if command is not None else None,
            )
            self._revisions.append(revision)
            self._write_manifest()
            return revision

    def amend(
        self,
        index: int,
        *,
        artifacts: Mapping[str, bytes | str | dict | list],
        summary: Mapping[str, Any] | None = None,
    ) -> Revision:
        """Add artifacts and summary fields to an existing revision.

        Used for artifacts produced after the revision was recorded, such as a
        printed PDF (``FigureToolkit.print_pdf``); the source snapshot never
        changes.
        """
        with self._lock:
            revision = self._revisions[index]
            directory = self.directory(revision.index)
            for name, value in artifacts.items():
                _write_artifact(directory / name, value)
                if name not in revision.files:
                    revision.files.append(name)
            revision.summary.update(summary or {})
            self._write_manifest()
            return revision

    def prune(self, names: set[str], *, keep: set[int]) -> int:
        """Delete the artifacts ``names`` from every revision not in ``keep``.

        Sources, scenes, and reports stay, so every revision can still be
        restored, diffed, and judged; only what can be rendered again from
        the source goes. Returns the bytes freed.
        """
        freed = 0
        with self._lock:
            for revision in self._revisions:
                if revision.index in keep:
                    continue
                for name in names & set(revision.files):
                    path = self.directory(revision.index) / name
                    if path.is_file():
                        freed += path.stat().st_size
                        path.unlink()
                    revision.files.remove(name)
            self._write_manifest()
        return freed

    def _write_manifest(self) -> None:
        write_json_atomic(
            self.root / MANIFEST,
            {"revisions": [item.to_dict() for item in self._revisions]},
        )

    def directory(self, index: int) -> Path:
        """Return the directory of revision ``index`` (not resolved)."""
        return self.root / "revisions" / f"r{index:03d}"

    def get(self, index: int = -1) -> Revision:
        """Return a revision by index; negative indices count from the end."""
        if not self._revisions:
            raise LookupError("no revisions recorded")
        try:
            return self._revisions[index]
        except IndexError:
            raise LookupError(
                f"revision {index} does not exist (have {len(self._revisions)})"
            ) from None

    def latest(self) -> Revision | None:
        """Return the newest revision, or ``None``."""
        return self._revisions[-1] if self._revisions else None

    def all(self) -> list[Revision]:
        """Return all revisions, oldest first."""
        return list(self._revisions)

    def path(self, index: int, name: str) -> Path:
        """Return the path of an artifact stored with a revision."""
        revision = self.get(index)
        if name not in revision.files:
            raise FileNotFoundError(f"revision {revision.index} has no {name!r}")
        return self.directory(revision.index) / name

    def read_bytes(self, index: int, name: str) -> bytes:
        """Read a stored artifact as bytes."""
        return self.path(index, name).read_bytes()

    def read_json(self, index: int, name: str) -> Any:
        """Read a stored JSON artifact."""
        return json.loads(self.path(index, name).read_text(encoding="utf-8"))
