"""The poster pack: one poster task's directory, and every read and write of it.

Posters live beside the method figures' projects, not inside them::

    <packs>/poster/<name>/
      pack.json          the task: inputs, the frozen spec's hash, the template
                         chosen, each session, the outcome
      input/             the paper (paper.pdf), and brief.json: the user's
                         answers (figo.ask)
      extracted/         the paper as text and sections (no page images); made
                         from input/ or, for a poster of a paper project, a link
                         to the project's extraction (``project`` in pack.json)
      notes/             questions.json, brief.md, and the agent's own notes
      poster_spec.json   frozen at submit: what each card must say (figo.poster.spec);
                         the harness adds each card's word range at the template step
      header.json        frozen with it: the titlebar and the Method band
      figures/           the paper's figures (cropped), the paper project's figo
                         method figures, the user's logos, the QR tiles
      style/             the looked-at posters of each layout, at 1600 px; after
                         delivery only the chosen template's direction stays
      previews/<n>/      the template candidates of round n, and previews.json
      template.html      frozen at the template step; each card's body is a {{CARD:<id>}} slot
      assets/fonts/      the fonts the template names
      paper.md           frozen: the paper's text, what every card's statement comes from
                         (extracted/ holds no page images: the poster reads text and figures)
      cards/<id>.html    the fill agent's fragments, the only files it writes
      levers.json        {card: {lever: value}, "poster": {...}}, set through set_lever
      poster.html        the page as last composed (for the browser, not the agent)
      history.json       each round's per-card distance to FULL and state digest
      revisions/NNN/     each round's fragments, levers, and measurements; only
                         the latest round's poster.png is kept
      faithfulness.json  the faithfulness reviews (figo.poster.fill.review)
      sessions/<stamp>-<phase>/  one agent session: prompts, transcript, result
      poster.pdf         the page as printed
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from figo import __version__
from figo.fonts.faces import FONTS_DIR
from figo.poster import limits
from figo.poster.compile import POSTER, Levers, card_ids
from figo.poster.spec import PosterSpec, load_spec
from figo.utils.clock import now
from figo.utils.io import (
    fresh_dir,
    read_json,
    sha256,
    write_bytes_atomic,
    write_json_atomic,
    write_text_atomic,
)

META_NAME = "pack.json"
KIND = "poster"
# Header placeholders, e.g. {{TITLE}} and {{LOGO_1}}; card slots are {{CARD:<id>}}.
PLACEHOLDER = re.compile(r"\{\{([A-Z_][A-Z0-9_]*)\}\}")
# An image placeholder left empty names no file: the tag goes, and the template's
# own rule hides whatever held it.
_EMPTY_IMAGE = re.compile(r'<img\b[^>]*\bsrc=""[^>]*>')
_FONT = re.compile(r"url\('assets/fonts/([^']+)'\)")


@dataclass(frozen=True)
class PosterPack:
    root: Path

    @staticmethod
    def is_pack(root: Path) -> bool:
        path = root / META_NAME
        return path.is_file() and read_json(path).get("kind") == KIND

    @classmethod
    def open(cls, root: Path) -> PosterPack:
        """Raises:
        ValueError: If ``root`` is not a poster pack."""
        root = root.resolve()
        if not cls.is_pack(root):
            raise ValueError(
                f"not a poster pack (no {META_NAME} of kind poster): {root}"
            )
        return cls(root)

    @classmethod
    def create(
        cls, root: Path, *, source: Mapping[str, Any], project_root: Path | None = None
    ) -> PosterPack:
        """Lay out a new pack in ``root``, which must not exist.

        Without ``project_root`` the caller extracts the paper into ``input/``
        and ``extracted/``; with it, ``extracted/`` links to that paper
        project's extraction, which is reused, not redone.
        """
        root = root.resolve()
        root.mkdir(parents=True)
        for name in ("input", "notes", "figures"):
            (root / name).mkdir()
        meta = {
            "figo": __version__,
            "kind": KIND,
            "created_at": now(),
            "source": dict(source),
        }
        if project_root is None:
            (root / "extracted").mkdir()
        else:
            project_root = project_root.resolve()
            Path(root / "extracted").symlink_to(
                os.path.relpath(project_root / "extracted", root)
            )
            meta["project"] = os.path.relpath(project_root, root)
        pack = cls(root)
        pack.save(meta)
        return pack

    # -- the task's record ----------------------------------------------

    @property
    def meta_path(self) -> Path:
        return self.root / META_NAME

    @property
    def meta(self) -> dict[str, Any]:
        return read_json(self.meta_path)

    def save(self, meta: dict[str, Any]) -> None:
        write_json_atomic(self.meta_path, meta)

    def update(self, **fields: Any) -> None:
        """Set top-level fields of ``pack.json``."""
        self.save({**self.meta, **fields})

    @property
    def project_root(self) -> Path | None:
        """The paper project this poster reuses, if it was made from one."""
        project = self.meta.get("project")
        return (self.root / project).resolve() if project else None

    @property
    def input_dir(self) -> Path:
        return self.root / "input"

    @property
    def paper_pdf(self) -> Path:
        """The paper the figures are cropped from: the project's, or the pack's own."""
        return (self.project_root or self.root) / "input" / "paper.pdf"

    @property
    def status(self) -> str:
        """``new``, ``spec_ready``, ``styled`` (the look is set and its reference
        picked), ``filling``, then the fill's outcome: ``passed`` or
        ``needs_decision``."""
        meta = self.meta
        if (fill := meta.get("fill")) is not None:
            return "passed" if fill.get("passed") else "needs_decision"
        if meta.get("template") is not None:
            return "filling"
        if not self.spec_frozen:
            return "new"
        # A run whose library offered no directions goes straight to the template.
        records = (
            json.loads(self.style_path.read_text(encoding="utf-8"))
            if (self.style_path.is_file())
            else []
        )
        complete = bool(records) and all("reference" in record for record in records)
        return "styled" if complete else "spec_ready"

    def record_session(self, phase: str, outcome: Mapping[str, Any]) -> None:
        """Keep one agent session's numbers in ``pack.json``."""
        stats = outcome.get("planner_stats") or {}
        entry = {"phase": phase, "at": now(), "elapsed_s": outcome.get("elapsed_s"),
                 "cost_usd": stats.get("total_cost_usd"), "session": outcome.get("session")}  # fmt: skip
        self.update(sessions=[*self.meta.get("sessions", []), entry])

    # -- the brief (figo.tools.brief_tools.BriefPack) -------------------

    @property
    def extracted_dir(self) -> Path:
        return self.root / "extracted"

    @property
    def notes_dir(self) -> Path:
        return self.root / "notes"

    @property
    def questions_path(self) -> Path:
        return self.notes_dir / "questions.json"

    @property
    def answers_path(self) -> Path:
        return self.root / "input" / "brief.json"

    @property
    def summary_path(self) -> Path:
        return self.notes_dir / "brief.md"

    @property
    def summary(self) -> dict[str, Any]:
        return self.meta.get("summary") or {}

    @property
    def spec_path(self) -> Path:
        return self.root / "poster_spec.json"

    @property
    def header_path(self) -> Path:
        return self.root / "header.json"

    @property
    def spec_frozen(self) -> bool:
        return self.meta.get("spec") is not None

    def freeze_spec(self, *, by: str) -> str:
        """Record the spec's and header's hash; from now on both are read-only
        to the agent, and :meth:`spec_intact` compares with it."""
        digest = self._spec_digest()
        self.update(spec={"sha256": digest, "by": by, "frozen_at": now()})
        return digest

    def spec_intact(self) -> bool:
        return self.spec_frozen and self._spec_digest() == self.meta["spec"]["sha256"]

    def _spec_digest(self) -> str:
        return sha256(self.spec_path.read_bytes() + self.header_path.read_bytes())

    def brief_protected(self) -> tuple[Path, ...]:
        """What the brief session may not write: everything but ``notes/`` and,
        until frozen, the spec and the header."""
        frozen = (self.spec_path, self.header_path) if self.spec_frozen else ()
        return (
            *frozen,
            self.meta_path,
            self.root / "input",
            self.figures,
            self.extracted_dir,
            self.style_path,
            self.style_dir,
        )

    # -- the template step ----------------------------------------------

    @property
    def previews_dir(self) -> Path:
        return self.root / "previews"

    def lay_out(
        self, page: str, header: Mapping[str, str], words: Mapping[str, tuple[int, int]],
        fragments: Mapping[str, str], parts: Mapping[str, Any],
    ) -> None:  # fmt: skip
        """Write the fill's inputs from the chosen template: the page with its
        header filled, its fonts, the paper's text, each card's first fragment,
        and each card's word range into the spec, which is frozen again.

        Args:
            page: The composed template (:func:`figo.poster.templates.page`).
            header: A value for each of its ``{{NAME}}`` placeholders.
            words: Each card's word range, by card id.
            parts: The parts it was composed from, kept in ``pack.json``.

        Raises:
            ValueError: If the header lacks a placeholder of the page.
        """
        if missing := set(PLACEHOLDER.findall(page)) - set(header):
            raise ValueError(f"the header lacks {', '.join(sorted(missing))}")
        self.copy_fonts(page)
        page = PLACEHOLDER.sub(lambda m: header[m.group(1)], page)
        write_text_atomic(self.root / "template.html", _EMPTY_IMAGE.sub("", page))
        shutil.copyfile(self.extracted_dir / "paper.md", self.root / "paper.md")
        shutil.rmtree(self.cards_dir, ignore_errors=True)
        self.cards_dir.mkdir()
        for card, text in fragments.items():
            (self.cards_dir / f"{card}.html").write_text(text + "\n", encoding="utf-8")
        write_text_atomic(self.root / "levers.json", "{}\n")
        raw = json.loads(self.spec_path.read_text(encoding="utf-8"))
        for section in raw["sections"]:
            if section["id"] in words:
                section["words"] = list(words[section["id"]])
        write_json_atomic(self.spec_path, raw)
        self.freeze_spec(by="harness")
        self.update(template={**parts, "chosen_at": now()})

    def copy_fonts(self, page: str) -> None:
        """Copy the fonts the page names, and no others: the template carries
        its face, and the rest of ``fonts/`` is for other tasks."""
        fonts = self.root / "assets" / "fonts"
        fonts.mkdir(parents=True, exist_ok=True)
        for name in sorted(set(_FONT.findall(page))):
            target = fonts / name
            if not target.is_file():
                shutil.copyfile(FONTS_DIR / name, target)

    def write_qr(self, name: str, link: str) -> str:
        """A QR tile for ``link`` in ``figures/qr-<name>.png``; its page path."""
        import segno

        buffer = io.BytesIO()
        segno.make(link, error="m").save(buffer, kind="png", scale=10, border=2)
        path = f"figures/qr-{name}.png"
        write_bytes_atomic(self.root / path, buffer.getvalue())
        return path

    def paper(self):
        """The project's extraction: ``sections.json`` as a :class:`Paper`."""
        from figo.sources.paper import Paper

        return Paper.from_dict(read_json(self.extracted_dir / "sections.json"))

    @property
    def style_path(self) -> Path:
        """Each direction's set and the look it shares (figo.poster.style)."""
        return self.root / "style.json"

    @property
    def style_dir(self) -> Path:
        """The copied posters, ``<direction>/<n>.jpg``; the user's pick is one."""
        return self.root / "style"

    @property
    def cards_dir(self) -> Path:
        return self.root / "cards"

    @property
    def pdf(self) -> Path:
        """The page as printed."""
        return self.root / "poster.pdf"

    def save_pdf(self, data: bytes) -> Path:
        """Write the printed page; returns its path."""
        return write_bytes_atomic(self.pdf, data)

    def new_session_dir(self, phase: str) -> Path:
        """A fresh ``sessions/<stamp>-<phase>/`` for one agent session."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        folder = fresh_dir(self.root / "sessions", f"{stamp}-{phase}")
        folder.mkdir(parents=True)
        return folder

    @property
    def faithfulness_path(self) -> Path:
        return self.root / "faithfulness.json"

    def faithfulness(self) -> list[dict[str, Any]]:
        """The faithfulness reviews so far; empty before the first."""
        path = self.faithfulness_path
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []

    def save_faithfulness(self, rounds: list[dict[str, Any]]) -> Path:
        """Keep the faithfulness reviews; returns the file."""
        return write_json_atomic(self.faithfulness_path, rounds)

    @property
    def figures(self) -> Path:
        return self.root / "figures"

    @property
    def page(self) -> Path:
        return self.root / "poster.html"

    def revision(self, index: int) -> Path:
        return self.root / "revisions" / f"{index:03d}"

    # -- frozen inputs --------------------------------------------------

    @property
    def template(self) -> str:
        return (self.root / "template.html").read_text(encoding="utf-8")

    @property
    def cards(self) -> list[str]:
        return card_ids(self.template)

    def spec(self) -> PosterSpec | None:
        return load_spec(self.spec_path) if self.spec_path.is_file() else None

    # -- the agent's state ----------------------------------------------

    def fragments(self) -> dict[str, str]:
        """Each card's fragment as the files hold it now ("" if not written)."""
        out = {}
        for card in self.cards:
            path = self.cards_dir / f"{card}.html"
            out[card] = path.read_text(encoding="utf-8") if path.is_file() else ""
        return out

    def levers(self) -> Levers:
        path = self.root / "levers.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def set_lever(self, target: str, name: str, value: float) -> None:
        """Set a card's lever, or with ``target`` "poster" a poster-wide one.

        Raises:
            ValueError: If the target, the lever, or the value is out of bounds.
        """
        if target == POSTER:
            bounds = limits.POSTER_LEVERS
        elif target in self.cards:
            bounds = limits.CARD_LEVERS
        else:
            raise ValueError(f"no card '{target}'; cards: {', '.join(self.cards)}, "
                             f"or '{POSTER}'")  # fmt: skip
        if name not in bounds:
            raise ValueError(f"'{target}' has no lever '{name}'; its levers: "
                             f"{', '.join(bounds)}")  # fmt: skip
        low, high = bounds[name]
        if not low <= value <= high:
            raise ValueError(f"{name} must be within {low}–{high}, not {value}")
        self.set_levers({target: {name: value}})

    def set_levers(self, values: Levers) -> None:
        """Merge ``values`` in, unchecked: for the harness's own adjustments."""
        levers = self.levers()
        for card, settings in values.items():
            levers.setdefault(card, {}).update(settings)
        _write_json(self.root / "levers.json", levers)

    def state(self, fragments: dict[str, str] | None = None) -> dict[str, str]:
        """A digest per card of its fragment and levers: did anyone touch it?

        Args:
            fragments: The fragments a round measured; the files now if omitted.
        """
        levers = self.levers()
        out = {}
        for card, text in (fragments or self.fragments()).items():
            # A poster-wide lever touches every card.
            settings = [levers.get(card, {}), levers.get(POSTER, {})]
            key = text + json.dumps(settings, sort_keys=True)
            out[card] = hashlib.sha1(key.encode()).hexdigest()[:10]
        return out

    # -- rounds ---------------------------------------------------------

    def history(self) -> list[dict[str, Any]]:
        path = self.root / "history.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []

    def changed(self) -> bool:
        """Whether a fragment or lever changed since the last round."""
        history = self.history()
        return not history or history[-1]["state"] != self.state()

    def record(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        """Append one round to the history; the whole history after it."""
        history = [*self.history(), entry]
        _write_json(self.root / "history.json", history)
        return history

    def save_revision(
        self, index: int, fragments: dict[str, str], png: bytes, measured: Any
    ) -> Path:
        """Keep what round ``index`` measured: fragments, levers, picture, numbers."""
        folder = self.revision(index)
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "cards").mkdir(parents=True)
        for card, text in fragments.items():
            (folder / "cards" / f"{card}.html").write_text(text, encoding="utf-8")
        _write_json(folder / "levers.json", self.levers())
        (folder / "poster.png").write_bytes(png)
        # Only the latest round keeps its picture; an older one is one
        # ``render`` away, and seventeen full pages made the pack 28 MB.
        for old in (self.root / "revisions").glob("*/poster.png"):
            if old.parent != folder:
                old.unlink(missing_ok=True)
        _write_json(folder / "measure.json", measured)
        return folder

    def restore(self, index: int) -> None:
        """Make revision ``index``'s fragments and levers current again.

        Raises:
            ValueError: If there is no such revision.
        """
        folder = self.revision(index)
        if not folder.is_dir():
            raise ValueError(f"no revision {index}")
        shutil.rmtree(self.cards_dir, ignore_errors=True)
        shutil.copytree(folder / "cards", self.cards_dir)
        shutil.copy(folder / "levers.json", self.root / "levers.json")


def _write_json(path: Path, data: Any) -> None:
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")
