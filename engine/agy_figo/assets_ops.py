"""Palettes (22 cards), Icons (259 curated SVGs), Exemplar/Poster Libraries, Pack management, Web Workbench, and Doctor."""

from __future__ import annotations

import queue
import secrets
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from figo.assets.icons import IconLibrary
from figo.canvas.render import open_renderer
from figo.cli.catalog import choices as catalog_choices
from figo.edit.pack import EditPack
from figo.figure.pack import resolve_pack
from figo.figure.report import write_report
from figo.figure.style import add_favorite, builtin_styles, favorites, preferences_text
from figo.fonts import tex_available
from figo.library.posters import PosterLibrary
from figo.library.store import Library
from figo.poster.pack import PosterPack
from figo.utils.config import home_dir, packs_dir
from figo.utils.io import read_json, write_bytes_atomic, write_json_atomic
from figo.vector import pipeline as vec_pipe
from figo.vector.export import export_figure

from agy_figo.runtime import (
    ENGINE_ROOT,
    apply_palette_to_home,
    effective_config,
    ensure_home,
    image_generation_mode,
)
from agy_figo.svg_ops import svg_gate


# ---------------------------------------------------------------------------
# Palettes (22 journal, accessible, and pastel cards)
# ---------------------------------------------------------------------------


def palette_list() -> dict[str, Any]:
    """List all 22 bundled scientific, journal, accessible, and pastel palette cards."""
    ensure_home()
    palettes_root = ENGINE_ROOT / "preferences" / "palettes"
    cards = []
    for md_path in sorted(palettes_root.glob("*/*.md")):
        if md_path.name == "README.md":
            continue
        png_path = md_path.with_suffix(".png")
        first_line = md_path.read_text(encoding="utf-8").splitlines()[0].strip()
        cards.append(
            {
                "name": md_path.stem,
                "group": md_path.parent.name,
                "summary": first_line,
                "markdown_path": str(md_path),
                "preview_png": str(png_path) if png_path.is_file() else None,
            }
        )
    overview_png = palettes_root / "cards.png"
    return {
        "ok": True,
        "count": len(cards),
        "overview_png": str(overview_png) if overview_png.is_file() else None,
        "current_preferences": preferences_text(),
        "builtin_style_presets": [
            {"name": s.name, "title": s.title, "prompt": s.prompt}
            for s in builtin_styles().values()
        ],
        "palettes": cards,
    }


def palette_show(name: str) -> dict[str, Any]:
    """Show the full hex color block and PNG preview path of one palette."""
    palettes_root = ENGINE_ROOT / "preferences" / "palettes"
    matches = list(palettes_root.glob(f"*/{name}.md"))
    if not matches:
        available = sorted(
            p.stem for p in palettes_root.glob("*/*.md") if p.name != "README.md"
        )
        raise ValueError(f"Unknown palette {name!r}; choose from: {', '.join(available)}")
    md_path = matches[0]
    png_path = md_path.with_suffix(".png")
    return {
        "ok": True,
        "name": name,
        "group": md_path.parent.name,
        "markdown_path": str(md_path),
        "preview_png": str(png_path) if png_path.is_file() else None,
        "content": md_path.read_text(encoding="utf-8").strip(),
    }


def palette_apply(name: str) -> dict[str, Any]:
    """Activate a palette in preferences/preferences.md for subsequent figure runs."""
    res = apply_palette_to_home(name)
    return {"ok": True, **res}


# ---------------------------------------------------------------------------
# Vector Icons (259 curated SVGs across 10 sets & 93 concepts)
# ---------------------------------------------------------------------------


def icons_search(
    query: str, *, catalog: bool = False, sheet_out: str | None = None
) -> dict[str, Any]:
    """Search the curated 259-icon library (or full built catalog) and optionally render a numbered sheet PNG."""
    ensure_home()
    from figo.assets.icons import catalog_dir

    lib = IconLibrary(catalog_dir()) if catalog else IconLibrary.default()
    hits = lib.search(query)
    listed = [
        {
            "n": idx,
            "icon": ic.ref,
            "set": ic.set,
            "category": ic.category or None,
            "recolor": ic.recolor,
            "license": ic.license,
            "aliases": list(ic.aliases),
        }
        for idx, ic in enumerate(hits, 1)
    ]
    sheet_path = None
    if sheet_out and hits:
        out_p = Path(sheet_out).expanduser().resolve()
        with open_renderer() as renderer:
            png = lib.sheet(hits, renderer)
        if png:
            write_bytes_atomic(out_p, png)
            sheet_path = str(out_p)
    return {
        "ok": True,
        "query": query,
        "count": len(listed),
        "sheet_png": sheet_path,
        "icons": listed,
    }


def run_figo_cli_passthrough(argv: list[str]) -> dict[str, Any]:
    """Delegate heavy dataset/icon maintenance subcommands (`library pull`, `icons build`, etc.) to `figo.cli.main`."""
    ensure_home()
    cmd = [sys.executable, "-m", "figo.cli.main", "--json", *argv]
    proc = subprocess.run(cmd, cwd=str(ENGINE_ROOT), capture_output=True, text=True)
    stdout = proc.stdout.strip()
    try:
        import json

        parsed = json.loads(stdout) if stdout else {}
    except Exception:
        parsed = {"raw_stdout": stdout}
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "result": parsed,
        "stderr": proc.stderr.strip() or None,
    }


# ---------------------------------------------------------------------------
# Pack Inspection & Operations
# ---------------------------------------------------------------------------


def pack_list() -> dict[str, Any]:
    """List all paper figure packs, edit packs, and poster packs."""
    ensure_home()
    return {
        "ok": True,
        "packs_root": str(packs_dir()),
        "paper_packs": catalog_choices("pack"),
        "edit_packs": catalog_choices("edit-pack"),
        "poster_packs": catalog_choices("poster-pack"),
        "favorites": [str(p) for p in favorites()],
    }


def pack_status(target: str) -> dict[str, Any]:
    """Inspect status of any paper project, figure pack, edit pack, or poster pack."""
    ensure_home()
    p = Path(target).expanduser().resolve()
    if EditPack.is_pack(p):
        ep = EditPack.open(p)
        return {"ok": True, "kind": "edit", "pack": str(ep.root), **ep.progress()}
    if PosterPack.is_pack(p):
        pp = PosterPack.open(p)
        from figo.poster.pipeline import progress

        return {"ok": True, "kind": "poster", "pack": str(pp.root), **progress(pp)}
    fp = resolve_pack(p)
    return {
        "ok": True,
        "kind": "figure",
        "pack": str(fp.root),
        "project": str(fp.project_root) if fp.project_root else None,
        "status": fp.status,
        "spec_frozen": fp.spec_frozen,
        "layout_frozen": fp.layout_frozen,
        "blueprint": str(fp.blueprint_path) if fp.blueprint_path.is_file() else None,
        "result": fp.result,
        "report": str(fp.report_path) if fp.report_path.is_file() else None,
    }


def pack_action(
    action: str,
    target: str,
    *,
    choice: str = "accept",
    note: str = "",
    copy_to: str | None = None,
    candidate: str | None = None,
) -> dict[str, Any]:
    """Run check, view, export, decide, favorite, or archive on a pack."""
    ensure_home()
    p = Path(target).expanduser().resolve()
    if action == "check":
        return svg_gate(str(p), run_residual=False)
    if action == "view":
        pack = resolve_pack(p)
        with open_renderer() as renderer:
            out = renderer.render_svg(
                pack.read_source(), base_dir=pack.root, scale=2.0, rasterize=True
            )
        if out.error or out.png is None:
            return {"ok": False, "error": out.error or "render returned no PNG"}
        view_png = pack.state_dir / "view.png"
        write_bytes_atomic(view_png, out.png)
        return {"ok": True, "view_png": str(view_png)}
    if action == "export":
        pack = resolve_pack(p)
        rev = (pack.result or {}).get("revision")
        if rev is None:
            latest = pack.history.latest()
            rev = latest.index if latest is not None else None
        if rev is None:
            raise ValueError(f"{pack.root} has no recorded SVG revision to export")
        with open_renderer() as renderer:
            written, warnings = export_figure(pack, renderer, rev)
        write_report(pack)
        return {
            "ok": True,
            "exports": [str(pack.root / w) for w in written],
            "drawio_warnings": warnings,
            "report_md": str(pack.report_path),
        }
    if action == "decide":
        pack = resolve_pack(p)
        cp_target = Path(copy_to).expanduser().resolve() if copy_to else None
        copied = vec_pipe.decide(pack, choice, note=note, copy_to=cp_target)
        return {
            "ok": True,
            "pack": str(pack.root),
            "decision": choice,
            "copied_to": str(copied) if copied else None,
            "report_md": str(pack.report_path),
        }
    if action == "favorite":
        pack = resolve_pack(p)
        kept = add_favorite(pack, candidate)
        return {"ok": True, "favorite": str(kept)}
    if action == "archive":
        for meta_name in ("pack.json", "edit.json"):
            mf = p / meta_name
            if mf.is_file():
                data = read_json(mf)
                data["archived"] = True
                write_json_atomic(mf, data)
                return {"ok": True, "archived": str(p)}
        pack = resolve_pack(p)
        pack.update(archived=True)
        return {"ok": True, "archived": str(pack.root)}
    raise ValueError(f"Unknown pack action {action!r}")


# ---------------------------------------------------------------------------
# Web Workbench (`agy-figo web` — works without `pi` via PassiveRelay!)
# ---------------------------------------------------------------------------


class _PassiveRelay:
    """Read-only / board-inspection Relay so `figo web` runs in Antigravity without `pi`."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[queue.Queue[dict[str, Any]]] = []

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue()
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def state(self) -> dict[str, Any]:
        return {
            "dialog": None,
            "history": [],
            "busy": False,
            "status": {"antigravity": "Antigravity PaperHarness Workbench"},
            "widgets": {},
            "pi": "running",
        }

    def prompt(self, text: str) -> None:
        raise RuntimeError(
            "Interactive runs are driven directly by Antigravity in chat; use this workbench to browse packs, candidates, files, and reports."
        )

    def request(self, command: dict[str, Any], timeout: float = 10.0) -> Any:
        if command.get("type") == "get_commands":
            return {"commands": []}
        return {}

    def new_session(self) -> bool:
        return True

    def abort(self) -> None:
        pass

    def answer(self, *args: Any, **kwargs: Any) -> None:
        pass


def serve_web(*, host: str = "127.0.0.1", port: int = 3090) -> None:
    """Launch Figo's FastAPI browser workbench to browse all paper, edit, and poster packs."""
    ensure_home()
    from figo.web.server import serve, url
    from figo.web.settings import Settings

    settings = Settings(
        host=host,
        port=port,
        token=secrets.token_urlsafe(18),
        packs=packs_dir(),
        uploads=home_dir() / "cache" / "uploads",
    )
    settings.packs.mkdir(parents=True, exist_ok=True)
    settings.uploads.mkdir(parents=True, exist_ok=True)
    sys.stdout.write(f"PaperHarness Web Workbench: {url(settings)}\n")
    sys.stdout.flush()
    serve(settings, _PassiveRelay())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Doctor (Antigravity-tailored full diagnostics)
# ---------------------------------------------------------------------------


def run_doctor() -> dict[str, Any]:
    """Verify every Python extra, browser renderer, OCR, PDF/LaTeX, TeX math, icons, palettes, library, and dual-mode image setup."""
    home = ensure_home()
    cfg = effective_config()
    checks: list[dict[str, Any]] = []

    # 1. Core & optional Python modules
    extras = {
        "render (playwright)": "playwright",
        "pdf (pymupdf + pymupdf4llm)": "pymupdf4llm",
        "latex (pylatexenc)": "pylatexenc",
        "blueprint (rapidocr + cv2 + PIL)": "rapidocr",
        "library (pyarrow)": "pyarrow",
        "poster (segno)": "segno",
        "web (fastapi + uvicorn)": "fastapi",
    }
    for label, mod in extras.items():
        try:
            __import__(mod)
            checks.append({"check": label, "ok": True, "detail": "installed"})
        except Exception as exc:
            checks.append({"check": label, "ok": False, "detail": str(exc)})

    # 2. Headless browser geometry measurement
    try:
        with open_renderer() as renderer:
            info = renderer.browser_info
        checks.append({"check": "browser_renderer", "ok": True, "detail": str(info)})
    except Exception as exc:
        checks.append({"check": "browser_renderer", "ok": False, "detail": str(exc)})

    # 3. TeX vector formula rendering (XeLaTeX + dvisvgm)
    has_tex = tex_available()
    checks.append(
        {
            "check": "tex_formulas (xelatex + dvisvgm)",
            "ok": True,
            "available": has_tex,
            "detail": (
                "XeLaTeX + dvisvgm ready for vector SVG math (`place_formulas`)"
                if has_tex
                else "Not installed (optional; falls back cleanly to Unicode math labels)"
            ),
        }
    )

    # 4. Curated icons & palettes
    icon_lib = IconLibrary.default()
    icon_count = len(list(icon_lib.root.glob("*/*.svg")))
    pal_count = len([p for p in (ENGINE_ROOT / "preferences" / "palettes").glob("*/*.md") if p.name != "README.md"])
    checks.append(
        {
            "check": "bundled_icons_and_palettes",
            "ok": icon_count > 0 and pal_count > 0,
            "detail": f"{icon_count} curated SVGs (indexed={icon_lib.built}), {pal_count} scientific/journal palettes",
        }
    )

    # 5. Optional 1.2GB exemplar & poster libraries
    paper_lib = Library.default()
    poster_lib = PosterLibrary.default()
    paper_count = len(paper_lib.all()) if hasattr(paper_lib, "all") else 0
    poster_count = len(poster_lib.all()) if hasattr(poster_lib, "all") else 0
    checks.append(
        {
            "check": "exemplar_libraries (optional)",
            "ok": True,
            "detail": (
                f"paper exemplars: {paper_count}, conference posters: {poster_count} "
                "(run `agy-figo library pull` anytime to download the 1.2GB dataset)"
            ),
        }
    )

    # 6. Dual-mode image generation
    img_mode = image_generation_mode(cfg)
    checks.append({"check": "image_generation", "ok": True, **img_mode})

    all_ok = all(item["ok"] for item in checks)
    return {
        "ok": all_ok,
        "engine_root": str(ENGINE_ROOT),
        "figo_home": str(home),
        "checks": checks,
    }
