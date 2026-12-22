"""What the page shows from packs: projects, candidates, runs, files, report.

Read-only: the page never writes a pack (a run does, through pi and figo).
Every path the page asks for is resolved and checked against the folder it
must stay in, so ``..``, an absolute path, or a symlink cannot reach outside.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: A run's own folders and caches: shown by :func:`runs`, not in the tree.
HIDDEN = (".figo/runs", ".figo/cache", "sessions")


def pack_kind(pack: Path) -> str:
    """What kind of pack ``pack`` is: ``"edit"`` (an ``edit.json``), ``"poster"``
    (a ``pack.json`` of kind poster), or ``"figure"``."""
    if (pack / "edit.json").is_file():
        return "edit"
    meta = _json(pack / "pack.json")
    if isinstance(meta, dict) and meta.get("kind") == "poster":
        return "poster"
    return "figure"


class NotFound(Exception):
    """No such figure, run, or file inside the packs folder."""


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _inside(path: Path, root: Path) -> Path:
    """``path`` resolved, if it stays under ``root``; symlinks are followed
    first, so a link that points out is refused."""
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise NotFound(str(path))
    return resolved


def _state(meta: dict) -> str:
    status = (meta.get("result") or {}).get("status")
    if status:
        return status
    return "started" if meta.get("sessions") else "new"


def _digits(name: str) -> int:
    """The number in a file or folder name (``v2``, ``r010``, ``005``)."""
    digits = "".join(c for c in name if c.isdigit())
    return int(digits) if digits else 0


def _edit_figures(folder: Path) -> list[dict]:
    """The edit packs under ``root/edit``: one figure each, titled by its last
    request, its state the last round's outcome."""
    found = []
    for pack in sorted(folder.iterdir()) if folder.is_dir() else ():
        meta_path = pack / "edit.json"
        meta = _json(meta_path)
        if not isinstance(meta, dict):
            continue
        rounds = [r for r in (meta.get("rounds") or []) if isinstance(r, dict)]
        last = str(rounds[-1].get("status") or "") if rounds else ""
        state = {
            "kept": "edited",
            "failed": "failed",
            "discarded": "failed",
        }.get(last, "started" if rounds else "new")
        request = next(
            (str(r["request"]) for r in reversed(rounds) if r.get("request")), ""
        )
        found.append({
            "id": f"edit/{pack.name}",
            "kind": "edit",
            "path": str(pack),
            "title": request or Path(str(meta.get("source", ""))).name or pack.name,
            "state": state,
            "chosen": None,
            "cost": 0.0,
            "updated": meta_path.stat().st_mtime,
        })  # fmt: skip
    return found


def _poster_state(meta: dict, pack: Path) -> str:
    """Where a poster pack stands, as :attr:`figo.poster.pack.PosterPack.status`
    puts it: the fill's outcome, else the template, else the spec and look."""
    fill = meta.get("fill")
    if fill is not None:
        return "passed" if fill.get("passed") else "needs_decision"
    if meta.get("template") is not None:
        return "filling"
    if meta.get("spec") is None:
        return "new"
    records = _json(pack / "style.json") or []
    complete = bool(records) and all(
        isinstance(r, dict) and "reference" in r for r in records
    )
    return "styled" if complete else "spec_ready"


def _poster_figures(folder: Path) -> list[dict]:
    """The poster packs under ``root/poster``: one figure each, titled by its
    frozen header."""
    found = []
    for pack in sorted(folder.iterdir()) if folder.is_dir() else ():
        meta_path = pack / "pack.json"
        meta = _json(meta_path)
        if not isinstance(meta, dict) or meta.get("kind") != "poster":
            continue
        header = _json(pack / "header.json") or {}
        found.append({
            "id": f"poster/{pack.name}",
            "kind": "poster",
            "path": str(pack),
            "title": header.get("title") or pack.name,
            "state": _poster_state(meta, pack),
            "chosen": None,
            "cost": round(sum(s.get("cost_usd") or 0 for s in meta.get("sessions", [])), 4),
            "updated": meta_path.stat().st_mtime,
        })  # fmt: skip
    return found


def projects(root: Path) -> list[dict]:
    """Every paper project, edit pack, and poster pack, the most recently
    changed first. A paper project's figures are its method figures; an edit
    or poster pack is one figure of its own."""
    paper = root / "paper"
    found = []
    for project in paper.iterdir() if paper.is_dir() else ():
        figures_dir = project / "figures"
        if not figures_dir.is_dir():
            continue
        titles = {
            f.get("id"): f.get("title", "")
            for f in (_json(project / "project.json") or {}).get("figures", [])
        }
        figures = []
        for fig in sorted(figures_dir.iterdir()):
            meta_path = fig / "pack.json"
            meta = _json(meta_path)
            if not isinstance(meta, dict):
                continue
            blueprint = meta.get("blueprint") or {}
            figures.append({
                "id": f"{project.name}/{fig.name}",
                "kind": "figure",
                "path": str(fig),
                "title": titles.get(fig.name, fig.name),
                "state": _state(meta),
                "chosen": blueprint.get("chosen"),
                "cost": round(sum(s.get("cost_usd") or 0 for s in meta.get("sessions", [])), 4),
                "updated": meta_path.stat().st_mtime,
            })  # fmt: skip
        if figures:
            found.append({
                "id": project.name,
                "kind": "paper",
                "figures": figures,
                "updated": max(f["updated"] for f in figures),
            })  # fmt: skip
    for kind, figures in (
        ("edit", _edit_figures(root / "edit")),
        ("poster", _poster_figures(root / "poster")),
    ):
        if figures:
            found.append({
                "id": kind,
                "kind": kind,
                "figures": figures,
                "updated": max(f["updated"] for f in figures),
            })  # fmt: skip
    return sorted(found, key=lambda p: p["updated"], reverse=True)


def figure_dir(root: Path, figure_id: str) -> Path:
    """The pack ``figure_id`` names: ``<project>/<figure>`` under ``root/paper``,
    or ``edit/<name>`` / ``poster/<name>`` for an edit or poster pack.

    Raises:
        NotFound: If it is not a pack inside the packs folder.
    """
    parts = figure_id.split("/")
    if len(parts) != 2 or any(p in ("", ".", "..") for p in parts):
        raise NotFound(figure_id)
    first, second = parts
    paper = root / "paper"
    fig = paper / first / "figures" / second
    if (fig / "pack.json").is_file():
        return _inside(fig, paper)
    if first in ("edit", "poster"):
        folder = root / first
        pack = _inside(folder / second, folder)
        meta = "edit.json" if first == "edit" else "pack.json"
        if (pack / meta).is_file() and pack_kind(pack) == first:
            return pack
    raise NotFound(figure_id)


def candidates(fig: Path) -> dict:
    """The pack's candidates with pack-relative image paths for the file
    route: a figure's blueprint candidates and each direction's reference
    set, an edit pack's versions, a poster pack's latest template previews."""
    kind = pack_kind(fig)
    if kind == "edit":
        versions = (_json(fig / "edit.json") or {}).get("versions") or []
        listed = [
            {
                "name": Path(v["image"]).stem,
                "model": "",
                "image": v["image"],
                "prompt": None,
                "error": None,
                "parent": None,
                "feedback": v.get("summary"),
                "screening": None,
                "chosen": i == len(versions) - 1,
            }
            for i, v in enumerate(versions)
        ]
        chosen = listed[-1]["name"] if listed else None
        return {"kind": kind, "candidates": listed, "chosen": chosen, "references": []}
    if kind == "poster":
        previews = fig / "previews"
        rounds = (
            sorted(
                (p for p in previews.iterdir() if p.is_dir()),
                key=lambda p: _digits(p.name),
            )
            if previews.is_dir()
            else []
        )
        shown = (_json(rounds[-1] / "previews.json") or []) if rounds else []
        template = (_json(fig / "pack.json") or {}).get("template") or {}
        listed = [
            {
                "name": c.get("name", ""),
                "model": c.get("label", ""),
                "image": c.get("image"),
                "prompt": None,
                "error": None,
                "parent": None,
                "feedback": None,
                "screening": None,
                "chosen": bool(template.get("preview"))
                and c.get("image") == template.get("preview"),
            }
            for c in shown
        ]
        chosen = next((c["name"] for c in listed if c["chosen"]), None)
        return {"kind": kind, "candidates": listed, "chosen": chosen, "references": []}
    meta = _json(fig / "pack.json") or {}
    blueprint = meta.get("blueprint") or {}
    chosen = blueprint.get("chosen")
    listed = [
        {
            "name": c["name"],
            "model": c.get("model", ""),
            "image": c.get("image"),
            "prompt": c.get("prompt"),
            "error": c.get("error"),
            "parent": c.get("parent"),
            "feedback": c.get("feedback"),
            "screening": c.get("screening"),
            "chosen": c["name"] == chosen,
        }
        for c in blueprint.get("candidates", [])
    ]
    references = []
    for record in _json(fig / "exemplars" / "exemplars.json") or []:
        reference = record.get("reference")
        references.append({
            "direction": record.get("direction"),
            "structure": record.get("structure", ""),
            "ids": record["ids"],
            "images": [f"exemplars/{n}" for n in record.get("images", [])],
            "reference": f"exemplars/{reference}" if reference else None,
        })  # fmt: skip
    return {
        "kind": "figure",
        "candidates": listed,
        "chosen": chosen,
        "references": references,
    }


def _runs_dir(fig: Path) -> Path:
    """Where a pack keeps its agent sessions: ``.figo/runs`` for a figure or
    edit pack, ``sessions/`` for a poster pack."""
    folder = fig / ".figo" / "runs"
    if not folder.is_dir() and pack_kind(fig) == "poster":
        return fig / "sessions"
    return folder


def runs(fig: Path) -> list[dict]:
    """Every agent session of the pack, oldest first."""
    folder = _runs_dir(fig)
    found = []
    for run_dir in sorted(folder.iterdir()) if folder.is_dir() else ():
        result = _json(run_dir / "result.json") or {}
        verdict = result.get("verdict") or {}
        calls = result.get("tool_calls")
        if isinstance(calls, dict):
            calls = sum(v for v in calls.values() if isinstance(v, int))
        passed = verdict.get("passed") if verdict else result.get("passed")
        found.append({
            "id": run_dir.name,
            "phase": result.get("phase") or run_dir.name.rsplit("-", 1)[-1],
            "passed": passed,
            "elapsed_s": result.get("elapsed_s"),
            "tool_calls": calls,
            "error": result.get("agent_error"),
        })  # fmt: skip
    return found


def run(fig: Path, run_id: str) -> dict:
    """One session: its prompts, its tools, and every tool call it made
    (``trace.jsonl``, written by the toolkit as each call returns).

    Raises:
        NotFound: If there is no such run.
    """
    runs_dir = _runs_dir(fig)
    run_dir = _inside(runs_dir / run_id, runs_dir)
    if not run_dir.is_dir() or run_dir == runs_dir.resolve():
        raise NotFound(run_id)
    calls = []
    trace = run_dir / "trace.jsonl"
    if trace.is_file():
        for line in trace.read_text(encoding="utf-8").splitlines():
            try:
                call = json.loads(line)
            except ValueError:
                continue
            calls.append({
                "tool": call.get("tool", ""),
                "arguments": call.get("arguments", {}),
                "error": call.get("error"),
                "elapsed_s": call.get("elapsed_s"),
                "revision": call.get("revision"),
                "time": call.get("time"),
            })  # fmt: skip
    tools = _json(run_dir / "tools.json") or []

    def text(name: str) -> str:
        path = run_dir / name
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    return {
        "id": run_dir.name,
        "result": _json(run_dir / "result.json") or {},
        "system_prompt": text("system_prompt.md"),
        "user_prompt": text("user_prompt.md"),
        "tools": [t.get("name", "") for t in tools if isinstance(t, dict)],
        "calls": calls,
    }


def tree(fig: Path) -> list[str]:
    """The pack's files, pack-relative, sorted; run records are left to :func:`runs`."""
    found = []
    for path in fig.rglob("*"):
        rel = path.relative_to(fig).as_posix()
        if any(rel == h or rel.startswith(h + "/") for h in HIDDEN):
            continue
        if path.is_file() and not path.is_symlink():
            found.append(rel)
    return sorted(found)


def safe_file(root: Path, rel: str) -> Path:
    """The file ``rel`` under ``root``.

    Raises:
        NotFound: If it is not a regular file inside ``root``.
    """
    if not rel or Path(rel).is_absolute():
        raise NotFound(rel)
    path = root / rel
    if path.is_symlink():
        raise NotFound(rel)
    resolved = _inside(path, root)
    if not resolved.is_file():
        raise NotFound(rel)
    return resolved


def report(fig: Path) -> str:
    path = fig / "report.md"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


#: Picture files a stage may show.
PICTURES = (".png", ".jpg", ".jpeg", ".webp")
#: How much of an idea the board shows while the paper is prepared.
IDEA_CHARS = 600


def figure_id(root: Path, pack: str) -> str | None:
    """The figure id of a pack the page can select: ``"<project>/<figure>"``
    for a figure pack under ``root/paper``, ``"edit/<name>"`` or
    ``"poster/<name>"`` for those packs; ``None`` for anything else (a pack
    not written yet, a path outside the packs)."""
    if not pack:
        return None
    path = Path(pack)
    resolved = path.resolve()
    try:
        parts = resolved.relative_to((root / "paper").resolve()).parts
    except ValueError:
        parts = ()
    if len(parts) == 3 and parts[1] == "figures" and (path / "pack.json").is_file():
        return f"{parts[0]}/{parts[2]}"
    try:
        parts = resolved.relative_to(root.resolve()).parts
    except ValueError:
        return None
    if len(parts) == 2 and parts[0] in ("edit", "poster"):
        meta = "edit.json" if parts[0] == "edit" else "pack.json"
        if (path / meta).is_file() and pack_kind(path) == parts[0]:
            return f"{parts[0]}/{parts[1]}"
    return None


def _pictures(folder: Path, *, by_time: bool = False) -> list[Path]:
    if not folder.is_dir():
        return []
    found = [
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PICTURES
    ]
    return sorted(
        found, key=lambda p: (p.stat().st_mtime, p.name) if by_time else p.name
    )


def _edit_assets(fig: Path, stage: str) -> dict[str, Any]:
    """An edit pack's stages: ``edit`` the kept versions beside each round's
    planned regions and pasted-back attempts (oldest first); ``reconstruct``
    the image to redraw, each revision's render, and the export."""
    images: list[Path] = []
    if stage == "edit":
        found = list((fig / "versions").glob("v*.png"))
        rounds = fig / "rounds"
        for folder in rounds.iterdir() if rounds.is_dir() else ():
            if not folder.is_dir():
                continue
            if (folder / "regions.png").is_file():
                found.append(folder / "regions.png")
            found += [p for p in _pictures(folder) if p.stem.isdigit()]
        images = sorted(found, key=lambda p: (p.stat().st_mtime, p.as_posix()))
    elif stage == "reconstruct":
        svg = fig / "svg"
        packs = (
            sorted(
                (p for p in svg.iterdir() if p.is_dir()), key=lambda p: _digits(p.name)
            )
            if svg.is_dir()
            else []
        )
        if packs:
            pack = packs[-1]
            blueprint = pack / "blueprint" / "blueprint.png"
            if blueprint.is_file():
                images.append(blueprint)
            revisions = pack / ".figo" / "revisions"
            for folder in (
                sorted(revisions.iterdir(), key=lambda p: _digits(p.name))
                if revisions.is_dir()
                else ()
            ):
                render = folder / "render.png"
                if render.is_file():
                    images.append(render)
            export = pack / "exports" / "figure.png"
            if export.is_file():
                images.append(export)
    return {"images": [str(p) for p in images], "text": None}


def _poster_assets(fig: Path, stage: str) -> dict[str, Any]:
    """A poster pack's stages: ``brief`` its brief as it is written; ``style``
    the posters it looked at; ``template`` the latest round's candidates;
    ``fill`` each revision's poster render."""
    images: list[Path] = []
    text = None
    if stage == "brief":
        brief = fig / "notes" / "brief.md"
        text = brief.read_text(encoding="utf-8") if brief.is_file() else None
    elif stage == "style":
        style = fig / "style"
        if style.is_dir():
            images = sorted(
                (
                    p
                    for p in style.rglob("*")
                    if p.is_file() and p.suffix.lower() in PICTURES
                ),
                key=lambda p: p.as_posix(),
            )
    elif stage == "template":
        previews = fig / "previews"
        rounds = (
            sorted(
                (p for p in previews.iterdir() if p.is_dir()),
                key=lambda p: _digits(p.name),
            )
            if previews.is_dir()
            else []
        )
        images = _pictures(rounds[-1]) if rounds else []
    elif stage == "fill":
        revisions = fig / "revisions"
        for folder in (
            sorted(
                (p for p in revisions.iterdir() if p.is_dir()),
                key=lambda p: _digits(p.name),
            )
            if revisions.is_dir()
            else ()
        ):
            poster = folder / "poster.png"
            if poster.is_file():
                images.append(poster)
    return {"images": [str(p) for p in images], "text": text}


def stage_assets(fig: Path, stage: str) -> dict[str, Any]:
    """What a run's stage has made so far, for the page's board: picture
    paths (absolute, for the packs-wide file route; the newest last) and a
    text when the stage makes words rather than pictures.

    A figure's stages: ``prepare`` shows the paper's pages or its own figures,
    or the idea's first lines; ``spec`` the figures of other papers the agent
    opened and the brief; ``style`` the exemplar sets; ``references`` the
    picked ones; ``blueprint`` the candidates as drawn; ``deliver`` the chosen
    blueprint. An edit's and a poster's are :func:`_edit_assets` and
    :func:`_poster_assets`.
    """
    kind = pack_kind(fig)
    if kind == "edit":
        return _edit_assets(fig, stage)
    if kind == "poster":
        return _poster_assets(fig, stage)
    project = fig.parent.parent
    images: list[Path] = []
    text = None
    if stage == "prepare":
        extracted = project / "extracted"
        images = _pictures(extracted / "pages") or _pictures(extracted / "figures")
        if not images:
            idea = next(
                (
                    p
                    for p in sorted((project / "input").glob("*"))
                    if p.suffix in (".md", ".txt")
                ),
                None,
            )
            text = idea.read_text(encoding="utf-8")[:IDEA_CHARS] if idea else None
    elif stage == "spec":
        images = _pictures(fig / "notes" / "web", by_time=True)
        brief = fig / "notes" / "brief.md"
        text = brief.read_text(encoding="utf-8") if brief.is_file() else None
    elif stage == "style":
        images = [p for p in _pictures(fig / "exemplars") if p.name.startswith("set-")]
    elif stage == "references":
        records = _json(fig / "exemplars" / "exemplars.json") or []
        images = [fig / "exemplars" / r["reference"] for r in records
                  if isinstance(r, dict) and r.get("reference")]  # fmt: skip
    elif stage == "blueprint":
        images = _pictures(fig / "blueprint" / "candidates", by_time=True)
    elif stage == "deliver":
        images = [p for p in [fig / "blueprint" / "blueprint.png"] if p.is_file()]
    return {"images": [str(p) for p in images], "text": text}
