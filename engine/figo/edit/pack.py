"""The edit pack: one directory per image being edited.

Layout::

    <packs>/edit/<YYYYMMDD>-edit-<name>/
      edit.json         the versions, latest last, each with the round and the
                        attempt that made it; every round's request, the version
                        it edited, and how it ended (kept, discarded, failed,
                        cancelled, dropped); what the user chose to do
                        (``mode``) and the pi session it runs in
      versions/vN.png   v0 is the original as PNG; each kept edit adds one
      rounds/N/         one edit round:
        plan.json, questions.json   the agent's: its plan and its questions
        round.json                  figo's record (:class:`RoundRecord`): the
                                    answers, the confirmations, every attempt
        regions.png                 the plan's regions, numbered
        request/                    what every attempt sends: the prompt, and
                                    the canvas if the image was scaled or padded
        N.png, N-raw.png            attempt N pasted back, and as the model gave it
      .figo/            figo.log; runs/round<N>-plan/: each plan session's
                        prompts, tools, transcript, and result
      svg/vN/           the figure pack a reconstruction makes of version N

Its metadata is ``edit.json``, not ``pack.json``, so the figure task's
commands and pickers never take an edit pack for one of theirs.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from figo import __version__
from figo.session.history import RevisionHistory
from figo.tools.file_tools import png_bytes
from figo.utils.clock import now
from figo.utils.io import (
    new_pack_dir,
    read_json,
    sha256,
    write_bytes_atomic,
    write_json_atomic,
)

META_NAME = "edit.json"


class EditPack:
    """Paths and versions of one edit."""

    def __init__(self, root: Path, meta: dict[str, Any]) -> None:
        self.root = root.resolve()
        self.meta = meta

    @staticmethod
    def is_pack(path: Path) -> bool:
        return (path / META_NAME).is_file()

    @classmethod
    def open(cls, root: Path) -> EditPack:
        if not cls.is_pack(root):
            raise FileNotFoundError(f"not an edit pack (missing {root / META_NAME})")
        return cls(root, read_json(root / META_NAME))

    @classmethod
    def create(cls, image: Path, parent: Path, root: Path | None = None) -> EditPack:
        """A new pack whose version 0 is ``image`` (PNG or JPEG), at ``root``
        or in a fresh folder of ``parent``.

        Raises:
            FileExistsError: If ``root`` is a pack already.
        """
        if root is not None and cls.is_pack(root):
            raise FileExistsError(f"already an edit pack: {root}")
        root = root or new_pack_dir(parent, f"edit-{image.stem}")
        pack = cls(root, {
            "task": "edit", "created": now(), "figo_version": __version__,
            "source": str(image.resolve()), "versions": [], "rounds": [],
        })  # fmt: skip
        pack.add_version(png_bytes(image))
        return pack

    @property
    def state_dir(self) -> Path:
        return self.root / ".figo"

    def svg_dir(self, version: int) -> Path:
        """Where version ``version``'s reconstruction figure pack lives."""
        return self.root / "svg" / f"v{version}"

    @property
    def context_dir(self) -> Path:
        """Read-only context copied from the paper pack, when there is one."""
        return self.root / "context"

    def add_context(self, source: Any) -> None:
        """Copy the source figure's spec, brief, and method excerpt for reference.

        The image remains the standard; this context explains names and small
        modules that the image alone cannot spell out.
        """
        from figo.figure.pack import Pack

        assert isinstance(source, Pack)
        self.context_dir.mkdir(parents=True, exist_ok=True)
        files: dict[str, str] = {}
        for name, path in (
            ("figure_spec.json", source.spec_path),
            ("brief.md", source.summary_path),
            ("method.md", source.paper_path),
        ):
            if not path.is_file():
                continue
            target = self.context_dir / name
            shutil.copyfile(path, target)
            files[name] = sha256(target.read_bytes())
        paper = source.paper()
        method = [
            section
            for section in paper.sections
            if any(
                word in section.title.casefold()
                for word in ("method", "approach", "proposed")
            )
        ]
        if method:
            text = "\n\n".join(
                f"## {section.title}\n\n{section.text.strip()}" for section in method
            )
            (self.context_dir / "method.md").write_text(text + "\n", encoding="utf-8")
            files["method.md"] = sha256((self.context_dir / "method.md").read_bytes())
        self.meta["context"] = {"source_pack": str(source.root), "files": files}
        self.save()

    @classmethod
    def create_from_figure(
        cls, source: Any, parent: Path, *, root: Path | None = None
    ) -> EditPack:
        """An edit pack whose v0 is a figure pack's chosen blueprint, with context."""
        from figo.figure.pack import Pack

        assert isinstance(source, Pack)
        if not source.blueprint_path.is_file():
            raise FileNotFoundError(f"no blueprint in {source.root}")
        pack = cls.create(source.blueprint_path, parent, root=root)
        pack.add_context(source)
        return pack

    @property
    def versions(self) -> list[dict[str, Any]]:
        return self.meta["versions"]

    @property
    def rounds(self) -> list[dict[str, Any]]:
        return self.meta.setdefault("rounds", [])

    @property
    def history(self) -> RevisionHistory:
        """The agent sessions' revisions (none: a plan session edits no figure)."""
        return RevisionHistory(self.state_dir)

    def record_round(self, folder: Path, **outcome: Any) -> None:
        """Note how the round in ``folder`` ended (kept, discarded, failed,
        cancelled, dropped), and the version it edited."""
        self.rounds.append(
            {"folder": self.relative(folder), "version": self.version, **outcome}
        )
        self.save()

    @property
    def version(self) -> int:
        """The number of the latest version (0: the original)."""
        return len(self.versions) - 1

    def unfinished_round(self) -> Path | None:
        """The latest round's folder if its confirmed plan drew nothing, so a
        resumed run can draw it again; ``None`` otherwise.

        The latest round is the highest-numbered ``rounds/N``. It is offered if
        it ended ``failed``, or the run stopped before ``edit.json`` heard of
        it (the user quit at "No edit was drawn", pi died while drawing); no
        attempt holds an image (the image model never answered); its
        ``plan.json`` is still the one the user confirmed; and it edited the
        latest version: after an undo or a kept edit, its regions would point
        at another image.
        """
        rounds = self.root / "rounds"
        numbers = [int(p.name) for p in rounds.glob("*") if p.name.isdigit()]
        if not numbers:
            return None
        folder = rounds / str(max(numbers))
        entry = self._entry(folder)
        record = RoundRecord(folder).data
        if entry is not None and entry.get("status") != "failed":
            return None
        if self._edited(entry, record) != self.version:
            return None
        plan = folder / "plan.json"
        confirmed = (record["confirmations"] or [{}])[-1]
        if any(a.get("image") for a in record["attempts"]) or not plan.is_file():
            return None
        if confirmed.get("answer") != "yes":
            return None
        return (
            folder
            if confirmed.get("plan_sha256") == sha256(plan.read_bytes())
            else None
        )

    def _entry(self, folder: Path) -> dict[str, Any] | None:
        """The round's latest entry in ``edit.json`` (a failed round may later
        be dropped), or ``None`` if the run stopped before recording it."""
        name = self.relative(folder)
        return next((r for r in reversed(self.rounds) if r["folder"] == name), None)

    def _edited(
        self, entry: dict[str, Any] | None, record: dict[str, Any]
    ) -> int | None:
        """The version a round edited: from ``edit.json``, or from its
        ``round.json`` when the run stopped before ``edit.json`` heard of it. A
        round recorded before either named it can only have edited the
        original while no edit was ever kept."""
        if entry is not None and "version" in entry:
            return entry["version"]
        if "version" in record:
            return record["version"]
        never_kept = not any(r.get("status") == "kept" for r in self.rounds)
        return 0 if never_kept else None

    def request_of(self, folder: Path) -> str:
        """The user's words a round planned: its ``edit.json`` entry, or the
        ``request`` the harness wrote into its ``plan.json``."""
        entry = self._entry(folder)
        if entry is not None and entry.get("request"):
            return entry["request"]
        return json.loads((folder / "plan.json").read_text(encoding="utf-8"))["request"]

    def reconstructed(self) -> bool:
        """Whether the latest version's SVG reconstruction already passed."""
        meta = self.svg_dir(self.version) / "pack.json"
        if not meta.is_file():
            return False
        return (read_json(meta).get("result") or {}).get("status") == "passed"

    def progress(self) -> dict[str, Any]:
        """Where the edit stands, for a front end that resumes it: the latest
        version, each round's request and outcome, and what comes next."""
        mode = self.meta.get("mode")
        if mode == "svg" and not self.reconstructed():
            upcoming = "the SVG reconstruction"
        elif self.unfinished_round() is not None:
            upcoming = "the unfinished round: draw its confirmed plan again, or drop it"
        else:
            upcoming = "the next edit request"
        return {
            "status": f"version {self.version}",
            "next": upcoming,
            "blueprint": str(self.current),
            "mode": mode,
            "sessions": [
                {"phase": f"round {Path(r['folder']).name}", "request": r.get("request"),
                 "gate_passed": r.get("status") == "kept"}
                for r in self.rounds
            ],
        }  # fmt: skip

    @property
    def current(self) -> Path:
        """The latest version's image."""
        return self.root / self.versions[-1]["image"]

    def add_version(self, png: bytes, **made: Any) -> Path:
        """Keep ``png`` as the next version; ``made`` records how (instruction,
        region, candidate)."""
        number = len(self.versions)
        path = self.root / "versions" / f"v{number}.png"
        write_bytes_atomic(path, png)
        self.versions.append({"image": self.relative(path), **made})
        self.save()
        return path

    def undo(self) -> bool:
        """Drop the latest edit; False if only the original is left. The file
        stays on disk, so an undone version is not lost."""
        if len(self.versions) < 2:
            return False
        self.versions.pop()
        self.save()
        return True

    def new_round(self) -> Path:
        """A fresh folder for the next edit round. Its ``round.json`` names the
        version it edits at once, so a run that stops before ``edit.json``
        records the round still knows (:meth:`unfinished_round`)."""
        rounds = self.root / "rounds"
        number = len(list(rounds.glob("*"))) + 1 if rounds.is_dir() else 1
        path = rounds / str(number)
        path.mkdir(parents=True)
        record = RoundRecord(path)
        record.data["version"] = self.version
        record.save()
        return path

    def relative(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix()

    def save(self) -> None:
        write_json_atomic(self.root / META_NAME, self.meta)


class RoundRecord:
    """``rounds/N/round.json``: what figo recorded of one round.

    ``answers`` maps a question's id to the user's answer; ``confirmations``
    lists each answer to the plan in order (``yes``, ``cancel``, or the
    correction), the last ``yes`` with the hash of the plan it confirmed;
    ``attempts`` lists every drawing, failed ones too. The agent cannot write it.
    """

    def __init__(self, folder: Path) -> None:
        self.path = folder / "round.json"
        self.data: dict[str, Any] = (
            read_json(self.path) if self.path.is_file()
            else {"answers": {}, "confirmations": [], "attempts": []}
        )  # fmt: skip

    def add(self, key: str, value: Any) -> None:
        """Append ``value`` to the list ``key`` and save."""
        self.data[key].append(value)
        self.save()

    def answer(self, question_id: str, text: str) -> None:
        self.data["answers"][question_id] = text
        self.save()

    def save(self) -> None:
        write_json_atomic(self.path, self.data)
