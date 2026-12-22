"""The pack: one figure task, and the paper project that holds it.

A paper run creates one **project** and, inside it, one pack per figure
(``docs/architecture.md``)::

    <packs>/paper/<paper-slug>/
      project.json      the index: paper source, figures, current
      input/            shared paper: paper.pdf or idea.md
      extracted/        shared extraction: sections.json, paper.md, pages/, figures/
      figures/fig-<id>/
        input/          this figure's sketch.png and brief.json
        extracted -> ../../extracted
        figure_spec.json  the figure spec; frozen once submitted
        blueprint/      candidates/<name>.png|.txt|.json, blueprint.png (a copy of
                        the chosen one), ocr.json
        layout.json     the blueprint as a scene graph; frozen once submitted
        figure.svg      the editable source of truth
        assets/         images the SVG references
        notes/          the agent's own notes and plans
        exports/        figure.pdf, figure.png, figure.drawio
        report.md       the final report
        pack.json       metadata: inputs, options, spec hash, stage results, the decision
        .figo/          harness-owned: revisions/, runs/<stamp>-<phase>/, figo.log

The paper line stops after ``blueprint/``; the layout, SVG, assets, exports,
and gate belong to ``/figo-edit``, which makes an edit pack under ``edits/``.
A standalone pack, one with no project, keeps ``input/`` and ``extracted/`` as
real directories.

The pack is the agent's working directory. Everything except ``figure.svg``,
``assets/``, ``notes/``, and the spec and the layout before they are frozen is
read-only to the agent (:meth:`Pack.protected_paths`).
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

from figo import __version__
from figo.session.history import RevisionHistory
from figo.sources.paper import Paper
from figo.utils.clock import now
from figo.utils.config import run_stamp
from figo.utils.io import (
    fresh_dir,
    read_json,
    sha256,
    write_json_atomic,
    write_text_atomic,
)

if TYPE_CHECKING:
    from figo.session.run_record import RunRecord

STATE_DIR_NAME = ".figo"
META_NAME = "pack.json"
PROJECT_META_NAME = "project.json"
SOURCE_NAME = "figure.svg"
SPEC_NAME = "figure_spec.json"
LAYOUT_NAME = "layout.json"
#: Files frozen once submitted, by their ``pack.json`` key: the agent may not
#: change them afterwards, and the hash recorded there proves it did not.
FROZEN = {"spec": SPEC_NAME, "layout": LAYOUT_NAME}
#: Formats ``--copy-to`` and ``decide --copy-to`` deliver, by the target's suffix.
DELIVERABLES = (".pdf", ".png", ".svg", ".drawio")


@dataclass(frozen=True)
class FigureOptions:
    """What the user asked for; stored in ``pack.json`` and read by every stage."""

    #: Printed width in centimeters, recorded for the prompts and the report.
    #: The default is the full text width of a two-column paper.
    width_cm: float = 17.5
    #: Canvas width / height; ``None`` lets the agent propose one in the spec.
    aspect_ratio: float | None = None
    #: One line about the wanted style.
    style: str = ""
    #: Where the figure goes in the paper project once it passes or is
    #: accepted; the suffix picks the file (``.pdf``, ``.png``, or ``.svg``).
    copy_to: str | None = None
    #: Font set name for formulas (``figo.fonts``); ``None`` is the default set.
    font: str | None = None
    #: A built-in style (``figo/figure/styles.toml``), used when the run
    #: has no reference images and the user no favorites.
    style_preset: str | None = None


class Pack:
    """Paths, metadata, and source access for one figure task."""

    def __init__(self, root: Path, meta: dict[str, Any]) -> None:
        self.root = root.resolve()
        self.meta = meta
        #: Hashes of frozen files by ``(path, mtime_ns, size)``: the gate checks
        #: them on every verdict, and a file that was not touched need not be
        #: read again.
        self._digests: dict[tuple[Path, int, int], str] = {}

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    @property
    def input_dir(self) -> Path:
        """This figure's own inputs: its sketch and brief, not the shared paper."""
        return self.root / "input"

    @property
    def extracted_dir(self) -> Path:
        """The extracted paper: a symlink to the project root for a project figure."""
        return self.root / "extracted"

    @property
    def paper_input_dir(self) -> Path:
        """Where the paper file lives: the project root's input for a project figure."""
        root = self.project_root
        return root / "input" if root is not None else self.input_dir

    @property
    def shared_dirs(self) -> tuple[Path, ...]:
        """Read-only project directories a tool may read through this figure's symlink."""
        root = self.project_root
        return (root / "extracted",) if root is not None else ()

    @property
    def pages_dir(self) -> Path:
        return self.extracted_dir / "pages"

    @property
    def figures_dir(self) -> Path:
        """The paper's own figures, rendered from its LaTeX source (none for a PDF or an idea)."""
        return self.extracted_dir / "figures"

    @property
    def blueprint_dir(self) -> Path:
        return self.root / "blueprint"

    @property
    def formula_cache_dir(self) -> Path:
        """Typeset formulas, one ``<key>.svg`` each (``fonts.render_formula``)."""
        return self.assets_dir / "tex"

    @property
    def generated_dir(self) -> Path:
        """Pictures drawn for the figure by ``generate_asset``."""
        return self.assets_dir / "generated"

    @property
    def provenance_path(self) -> Path:
        """Where every placed icon and generated picture came from."""
        return self.assets_dir / "provenance.json"

    @property
    def styles_path(self) -> Path:
        """The styles measured from the blueprint's pixels when it was compiled."""
        return self.blueprint_dir / "style.json"

    @property
    def references_dir(self) -> Path:
        """This run's reference images (``--ref``), ``ref-<n>.png``."""
        return self.root / "references"

    @property
    def candidates_dir(self) -> Path:
        """Every candidate the image models drew: image, prompt, provenance."""
        return self.blueprint_dir / "candidates"

    def candidate_image(self, name: str) -> Path:
        """Candidate ``name``'s image."""
        return self.candidates_dir / f"{name}.png"

    @property
    def blueprint_path(self) -> Path:
        """The candidate the user chose; the SVG follows its layout and style."""
        return self.blueprint_dir / "blueprint.png"

    @property
    def blueprint_ocr_path(self) -> Path:
        """The blueprint's text lines, as the OCR read them."""
        return self.blueprint_dir / "ocr.json"

    @property
    def layout_path(self) -> Path:
        """The blueprint as a scene graph, written by the agent and then frozen."""
        return self.root / LAYOUT_NAME

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def notes_dir(self) -> Path:
        """Scratch space for the agent's own notes and plans."""
        return self.root / "notes"

    @property
    def sources_path(self) -> Path:
        """What the spec session took from the web, one line per source
        (``figo.figure.research``)."""
        return self.notes_dir / "sources.md"

    @property
    def research_log_path(self) -> Path:
        """Every search and fetch of the spec session, written by the web
        tools only; the agent cannot write the harness state."""
        return self.state_dir / "research.jsonl"

    @property
    def exemplars_dir(self) -> Path:
        """The library figures chosen for the image requests, copied as sent:
        ``set-<direction>-<n>.png``, :attr:`exemplars_path`, and
        :attr:`exemplars_analysis_path`."""
        return self.root / "exemplars"

    @property
    def exemplars_path(self) -> Path:
        """Each direction's set: ids, structure, images, contract, and
        ``reference`` (the picture the user picked, or null; absent until
        asked)."""
        return self.exemplars_dir / "exemplars.json"

    @property
    def exemplars_analysis_path(self) -> Path:
        """The spec agent's reading of each exemplar, for a person to check."""
        return self.exemplars_dir / "analysis.md"

    @property
    def exports_dir(self) -> Path:
        return self.root / "exports"

    @property
    def figure_pdf_path(self) -> Path:
        return self.exports_dir / "figure.pdf"

    @property
    def figure_png_path(self) -> Path:
        return self.exports_dir / "figure.png"

    @property
    def figure_drawio_path(self) -> Path:
        """The figure as a draw.io diagram (:mod:`figo.vector.drawio.compile`)."""
        return self.exports_dir / "figure.drawio"

    def deliverable(self, suffix: str) -> Path | None:
        """The delivered file of a format (:data:`DELIVERABLES`), or ``None``."""
        return {
            ".pdf": self.figure_pdf_path,
            ".png": self.figure_png_path,
            ".svg": self.source_path,
            ".drawio": self.figure_drawio_path,
        }.get(suffix.lower())

    def relative(self, path: Path) -> str:
        """``path`` relative to the pack, with ``/``: how ``pack.json`` and the
        report refer to files."""
        return path.relative_to(self.root).as_posix()

    @property
    def state_dir(self) -> Path:
        return self.root / STATE_DIR_NAME

    @property
    def runs_dir(self) -> Path:
        return self.state_dir / "runs"

    @property
    def pdf_path(self) -> Path:
        """The paper the agent reads; with a mask, the redacted copy."""
        return self.paper_input_dir / "paper.pdf"

    @property
    def idea_path(self) -> Path:
        return self.paper_input_dir / "idea.md"

    @property
    def sections_path(self) -> Path:
        """The frozen extraction: the paper's sections and page count."""
        return self.extracted_dir / "sections.json"

    @property
    def paper_path(self) -> Path:
        """The same sections as Markdown with section IDs, for file tools."""
        return self.extracted_dir / "paper.md"

    @property
    def source_name(self) -> str:
        return SOURCE_NAME

    @property
    def source_path(self) -> Path:
        return self.root / SOURCE_NAME

    @property
    def spec_path(self) -> Path:
        return self.root / SPEC_NAME

    @property
    def sketch_path(self) -> Path:
        return self.input_dir / "sketch.png"

    @property
    def questions_path(self) -> Path:
        """The spec session's clarifying questions, written before asking them."""
        return self.notes_dir / "questions.json"

    @property
    def summary_path(self) -> Path:
        """The agent's distilled summary once the questions are done; the user
        confirms it (``confirm_brief``) before the spec is written from it. Not
        to be confused with :attr:`answers_path`."""
        return self.notes_dir / "brief.md"

    @property
    def answers_path(self) -> Path:
        """The user's answers to the questions (``figo.ask.Brief``), one
        appended per answer so an interrupted run resumes."""
        return self.input_dir / "brief.json"

    @property
    def report_path(self) -> Path:
        return self.root / "report.md"

    @property
    def meta_path(self) -> Path:
        return self.root / META_NAME

    @property
    def project_root(self) -> Path | None:
        """The project containing this figure pack, if it belongs to one."""
        relative = self.meta.get("project")
        return (self.root / relative).resolve() if relative else None

    @property
    def project(self) -> Project | None:
        root = self.project_root
        return (
            Project.open(root)
            if root is not None and Project.is_project(root)
            else None
        )

    @cached_property
    def history(self) -> RevisionHistory:
        """The pack's revision history, loaded once per instance."""
        return RevisionHistory(self.state_dir)

    def protected_paths(self) -> tuple[Path, ...]:
        """Paths the agent may not write: inputs, harness outputs, harness state.

        The spec and the layout join them once frozen, so no code path lets the
        agent change them while drawing.
        """
        paths = [
            self.input_dir,
            self.references_dir,
            self.extracted_dir,
            self.blueprint_dir,
            self.exports_dir,
            self.state_dir,
            self.report_path,
            self.meta_path,
        ]
        paths += [self._frozen_path(key) for key in FROZEN if self.frozen(key)]
        if self.awaiting_layout:
            paths.append(self.source_path)
        return tuple(paths)

    @property
    def awaiting_layout(self) -> bool:
        """A blueprint is chosen but the layout is not submitted: ``submit_layout``
        compiles the first figure.svg, so until then the agent writes the layout,
        not the figure."""
        return self.blueprint_path.is_file() and not self.layout_frozen

    # ------------------------------------------------------------------
    # Source
    # ------------------------------------------------------------------

    def read_source(self) -> str:
        return self.source_path.read_text(encoding="utf-8")

    def source_bytes(self) -> bytes:
        """Raw source bytes; revisions snapshot and hash these, not decoded text."""
        return self.source_path.read_bytes()

    def write_source(self, text: str) -> None:
        """Write the source as UTF-8, atomically, so readers never see a partial file."""
        write_text_atomic(self.source_path, text)

    def source_sha256(self) -> str:
        """Hash compared with the latest revision to tell whether the source changed."""
        return sha256(self.source_bytes())

    # ------------------------------------------------------------------
    # Metadata and status
    # ------------------------------------------------------------------

    @property
    def options(self) -> FigureOptions:
        return FigureOptions(**self.meta["options"])

    @property
    def sketch(self) -> dict[str, Any] | None:
        """Where the sketch comes from: ``kind`` is ``image`` (a file the user
        gave) or ``paper_figure`` (a figure in the paper; ``hint`` says which,
        and ``page`` and ``box`` are set once the agent has cropped it)."""
        return self.meta["inputs"].get("sketch")

    # ------------------------------------------------------------------
    # Frozen files
    # ------------------------------------------------------------------

    def frozen(self, key: str) -> bool:
        """Whether the file under ``key`` (see :data:`FROZEN`) was frozen."""
        return self.meta.get(key) is not None

    def intact(self, key: str) -> bool:
        """Whether a frozen file still has the bytes it was frozen with."""
        path = self._frozen_path(key)
        return path.is_file() and self._digest(path) == self.meta[key]["sha256"]

    def _digest(self, path: Path) -> str:
        stat = path.stat()
        stamp = (path, stat.st_mtime_ns, stat.st_size)
        if stamp not in self._digests:
            self._digests[stamp] = sha256(path.read_bytes())
        return self._digests[stamp]

    def _freeze(self, key: str, **extra: str) -> str:
        """Record the file's hash under ``key``; from now on it is read-only to
        the agent (:meth:`protected_paths`), and the hash is what :meth:`intact`
        compares with."""
        digest = sha256(self._frozen_path(key).read_bytes())
        self.update(**{key: {"sha256": digest, **extra, "frozen_at": now()}})
        return digest

    def _frozen_path(self, key: str) -> Path:
        return self.root / FROZEN[key]

    @property
    def spec_frozen(self) -> bool:
        return self.frozen("spec")

    def freeze_spec(self, *, by: str) -> str:
        """Freeze the spec; ``by`` says who wrote it: ``agent`` or ``user``."""
        return self._freeze("spec", by=by)

    @property
    def layout_frozen(self) -> bool:
        return self.frozen("layout")

    def freeze_layout(self) -> str:
        return self._freeze("layout")

    def paper(self) -> Paper:
        """The extraction made when the pack was created."""
        return Paper.from_dict(read_json(self.sections_path))

    def new_run_dir(self, phase: str) -> Path:
        """A fresh ``.figo/runs/<stamp>-<phase>/`` for one agent session."""
        directory = fresh_dir(self.runs_dir, f"{run_stamp()}-{phase}")
        directory.mkdir(parents=True)
        return directory

    @property
    def status(self) -> str:
        """Where the task stands, in the order a run moves through them:
        ``new`` (no frozen spec), ``spec_ready`` (spec frozen, SVG not
        started), ``blueprint_ready`` (a chosen blueprint, no SVG), then
        ``passed`` or ``needs_decision`` (the gate on the final figure), and
        ``accepted`` or ``rejected`` (the user's decision)."""
        if decision := self.decision:
            return "accepted" if decision["choice"] == "accept" else "rejected"
        if result := self.result:
            return result["status"]
        return "spec_ready" if self.spec_frozen else "new"

    # Stage records of ``pack.json``. Each stage writes its record with
    # :meth:`update`; everyone else reads it through these, so the record's
    # shape lives here and in the stage that writes it.

    @property
    def result(self) -> dict[str, Any]:
        """The delivery (``status``, ``verdict``, ``exports``, ...); empty before."""
        return self.meta.get("result") or {}

    @property
    def gate_passed(self) -> bool | None:
        """Whether the delivered figure passed the gate; ``None`` before delivery."""
        return (self.result.get("verdict") or {}).get("passed")

    @property
    def decision(self) -> dict[str, Any]:
        """The user's ``accept`` or ``reject`` of the delivery; empty before."""
        return self.meta.get("decision") or {}

    @property
    def blueprint(self) -> dict[str, Any]:
        """The candidates, the rounds of choosing, and the chosen one; empty before."""
        return self.meta.get("blueprint") or {}

    @property
    def chosen(self) -> str | None:
        """The name of the candidate chosen as the blueprint."""
        return self.blueprint.get("chosen")

    @property
    def summary(self) -> dict[str, Any]:
        """The confirmation of :attr:`summary_path` (``rounds``, ``sha256``,
        ``confirmed``, ``correction``); empty before it is shown."""
        return self.meta.get("summary") or {}

    @property
    def sessions(self) -> list[dict[str, Any]]:
        """One record per agent session, in order."""
        return list(self.meta.get("sessions") or [])

    @property
    def cost_usd(self) -> float | None:
        """What the agent sessions cost, as they reported it; ``None`` before any."""
        sessions = self.sessions
        if not sessions:
            return None
        return sum(item.get("cost_usd") or 0 for item in sessions)

    @property
    def settled(self) -> bool:
        """Whether nothing is left to ask: the spec is frozen and unchanged, and
        the blueprint is chosen. A spec the user edited voids the blueprint."""
        return self.spec_frozen and self.intact("spec") and self.chosen is not None

    def record_session(self, record: RunRecord) -> None:
        """Keep a one-line summary of the session in ``pack.json`` for the report."""
        verdict = record.verdict or {}
        summary = {
            "phase": record.phase,
            "run_id": record.run_id,
            "planner": record.planner,
            # The model asked for, else the one the agent reported using.
            "model": record.model or record.planner_stats.get("model"),
            "elapsed_s": record.elapsed_s,
            "agent": (record.agent_finish or {}).get("status"),
            "agent_error": record.agent_error,
            "gate_passed": verdict.get("passed"),
            "gate_refusals": record.gate_refusals,
            "cost_usd": record.planner_stats.get("total_cost_usd"),
            "code": record.code,
        }
        self.update(sessions=[*self.sessions, summary])

    def update(self, **fields: Any) -> None:
        """Set top-level metadata fields and write ``pack.json``."""
        self.meta.update(fields)
        self.save()

    def save(self) -> None:
        """Write ``pack.json``. Its first write makes the directory a pack."""
        write_json_atomic(self.meta_path, self.meta)

    # ------------------------------------------------------------------
    # Creation
    # ------------------------------------------------------------------

    @staticmethod
    def is_pack(root: Path) -> bool:
        """Whether ``root`` holds a pack; ``pack.json`` marks one."""
        return (root / META_NAME).is_file()

    @classmethod
    def open(cls, root: Path) -> Pack:
        """Open an existing pack."""
        meta_path = root / META_NAME
        if not meta_path.is_file():
            raise FileNotFoundError(f"not a Figo pack (missing {meta_path})")
        return cls(root, read_json(meta_path))

    @classmethod
    def create(
        cls,
        root: Path,
        *,
        inputs: dict[str, Any],
        options: FigureOptions,
        project_root: Path | None = None,
    ) -> Pack:
        """Lay out a new pack; the caller fills its input and shared extraction, then saves.

        With ``project_root`` the project's ``input/`` and ``extracted/`` are
        made if needed, and this pack's ``extracted/`` is a symlink to the
        project's extraction; the caller writes only the figure's own input,
        assets, and notes.

        ``pack.json`` is written by the first :meth:`save`, so a creation that
        fails halfway leaves a directory that is not a pack and can be reused.

        Raises:
            FileExistsError: If ``root`` already holds a pack.
        """
        if cls.is_pack(root):
            raise FileExistsError(f"already a pack: {root}")
        meta = {
            "figo": __version__,
            "created_at": now(),
            "inputs": inputs,
            "options": asdict(options),
            # Filled as the run moves on: the frozen spec's hash, the
            # candidates and the chosen blueprint, the frozen layout's hash,
            # one summary per agent session, the delivered result, and the
            # user's decision.
            "spec": None,
            "blueprint": None,
            "layout": None,
            "sessions": [],
            "result": None,
            "decision": None,
        }
        if project_root is not None:
            project_root = project_root.resolve()
            meta["project"] = os.path.relpath(project_root, root.resolve())
        pack = cls(root, meta)
        for directory in (pack.input_dir, pack.assets_dir, pack.notes_dir):
            directory.mkdir(parents=True, exist_ok=True)
        if project_root is None:
            pack.extracted_dir.mkdir(parents=True, exist_ok=True)
        else:
            # The paper is shared by every figure in the project. The link keeps
            # the pack's existing ``extracted/...`` paths and lets a figure be
            # opened without knowing where the project root is.
            project_input = project_root / "input"
            project_extracted = project_root / "extracted"
            project_input.mkdir(parents=True, exist_ok=True)
            project_extracted.mkdir(parents=True, exist_ok=True)
            pack.extracted_dir.symlink_to(
                os.path.relpath(project_extracted, pack.root),
                target_is_directory=True,
            )
        return pack


class Project:
    """One paper project: shared paper input and extraction, and the figure
    packs under ``figures/``.

    ``project.json`` is the index. Each figure remains a normal :class:`Pack`;
    its ``extracted/`` is a symlink to the project's shared directory.
    """

    def __init__(self, root: Path, meta: dict[str, Any]) -> None:
        self.root = root.resolve()
        self.meta = meta

    @staticmethod
    def is_project(root: Path) -> bool:
        return (root / PROJECT_META_NAME).is_file()

    @classmethod
    def open(cls, root: Path) -> Project:
        meta_path = root / PROJECT_META_NAME
        if not meta_path.is_file():
            raise FileNotFoundError(f"not a Figo project (missing {meta_path})")
        return cls(root, read_json(meta_path))

    @classmethod
    def create(cls, root: Path, *, source: dict[str, Any]) -> Project:
        """Lay out a new project directory; figures are added as they are made."""
        if root.exists():
            raise FileExistsError(f"project directory already exists: {root}")
        root.mkdir(parents=True)
        project = cls(
            root,
            {
                "figo": __version__,
                "created_at": now(),
                "source": source,
                "figures": [],
                "current": None,
            },
        )
        project.input_dir.mkdir()
        project.extracted_dir.mkdir()
        project.figures_dir.mkdir()
        project.save()
        return project

    @property
    def meta_path(self) -> Path:
        return self.root / PROJECT_META_NAME

    @property
    def input_dir(self) -> Path:
        """The paper file shared by every figure: ``paper.pdf`` or ``idea.md``."""
        return self.root / "input"

    @property
    def extracted_dir(self) -> Path:
        """The paper extraction shared by every figure."""
        return self.root / "extracted"

    @property
    def figures_dir(self) -> Path:
        return self.root / "figures"

    @property
    def figures(self) -> list[dict[str, Any]]:
        return list(self.meta.get("figures") or [])

    @property
    def current(self) -> dict[str, Any] | None:
        name = self.meta.get("current")
        return next((item for item in self.figures if item["id"] == name), None)

    def figure_root(self, figure_id: str | None = None) -> Path:
        item = (
            self.current
            if figure_id is None
            else next(
                (figure for figure in self.figures if figure["id"] == figure_id), None
            )
        )
        if item is None:
            raise KeyError(f"no figure {figure_id!r} in {self.root}")
        return self.root / item["path"]

    def add_figure(
        self, pack_root: Path, *, figure_id: str, title: str = ""
    ) -> dict[str, Any]:
        """Register a figure pack, make it current, and save ``project.json``."""
        existing = {item["id"] for item in self.figures}
        if figure_id in existing:
            raise ValueError(f"figure id already used: {figure_id}")
        item = {
            "id": figure_id,
            "path": pack_root.resolve().relative_to(self.root).as_posix(),
            "title": title,
            "created_at": now(),
        }
        self.meta["figures"] = [*self.figures, item]
        self.meta["current"] = figure_id
        self.save()
        return item

    def save(self) -> None:
        write_json_atomic(self.meta_path, self.meta)

    def relative(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix()

    @classmethod
    def for_path(cls, path: Path) -> Project | None:
        """The project for a project root, a figure pack, or a file inside one."""
        path = path.resolve()
        if path.is_file():
            path = path.parent
        for candidate in (path, *path.parents):
            if cls.is_project(candidate):
                return cls.open(candidate)
            if Pack.is_pack(candidate):
                parent = candidate.parent.parent
                if cls.is_project(parent):
                    return cls.open(parent)
        return None


def resolve_pack(path: Path) -> Pack:
    """Open a figure pack, or the current figure of a project."""
    if Pack.is_pack(path):
        return Pack.open(path)
    project = Project.for_path(path)
    if project is None:
        raise FileNotFoundError(f"not a Figo pack or project: {path}")
    figure = project.current
    if figure is None:
        raise FileNotFoundError(f"the project has no figure: {project.root}")
    return Pack.open(project.figure_root(figure["id"]))


def figure_dir_name(title: str) -> str:
    """A readable, stable directory name for one figure."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].strip("-")
    return f"fig-{slug or 'method'}"
