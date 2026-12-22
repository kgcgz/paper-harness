"""Workflow 2B (/figo-edit Reconstruct): pixel-to-SVG compilation, 22 FigureToolkit tools, 25 Hard Gates, residual rounds, and SVG/PDF/PNG/draw.io exports."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from figo.assets import background
from figo.assets.provenance import Provenance
from figo.canvas.render import open_renderer
from figo.canvas.svg import iter_elements
from figo.edit.pack import EditPack
from figo.edit.reconstruct import pipeline as recon_pipe
from figo.edit.reconstruct import session as recon_sess
from figo.edit.reconstruct.gate import measures
from figo.figure.pack import Pack, Project
from figo.ocr import read_text
from figo.session.run_record import RunRecord
from figo.tools.file_tools import png_bytes
from figo.utils.images import image_size
from figo.utils.io import read_json, write_bytes_atomic
from figo.vector.object_tools import ObjectTools, parse_fragment
from figo.vector.pipeline import deliver

from agy_figo.edit_ops import resolve_edit_pack
from agy_figo.runtime import configured_image_settings, effective_config, ensure_home, save_tool_result

_ASSET_ID_RE = re.compile(r"^asset-[a-z0-9][a-z0-9-]*$")


def resolve_svg_pack(target: str | Path, *, create_if_needed: bool = False) -> Pack:
    """Resolve or create an SVG reconstruction Pack from an svg pack, edit pack, figure pack, project, or raw image."""
    ensure_home()
    p = Path(target).expanduser().resolve()
    if Pack.is_pack(p):
        meta = read_json(p / "pack.json")
        # Distinguish a reconstruction svg pack (holds target hash) vs a paper figure pack
        if meta.get("target") or (meta.get("inputs") or {}).get("kind") == "image":
            return Pack.open(p)
        # Otherwise p is a paper figure pack -> open/create its EditPack, then its svg_pack
        edit_pack = resolve_edit_pack(p, create_if_needed=create_if_needed)
        return recon_pipe.svg_pack(edit_pack)

    if Project.is_project(p) or EditPack.is_pack(p) or p.is_file():
        edit_pack = resolve_edit_pack(p, create_if_needed=create_if_needed)
        return recon_pipe.svg_pack(edit_pack)

    raise FileNotFoundError(f"Cannot resolve an SVG reconstruction pack from {p}")


def _build_toolkit(pack: Pack, renderer: Any):
    tk = recon_sess.toolkit_for(pack, renderer)
    # Wire configured API asset model if available so `generate_asset` works in API mode too
    cfg = effective_config()
    settings = configured_image_settings(cfg)
    api_models = [m for m in settings.models if getattr(m, "api_key", "")]
    if api_models:
        # Update AssetTools._model if registered
        for tool_decl in tk.list_tools():
            if tool_decl.name == "generate_asset":
                bound_self = getattr(tool_decl.handler, "__self__", None)
                if bound_self is not None and hasattr(bound_self, "_model"):
                    bound_self._model = api_models[0]
    return tk


def svg_init(source: str) -> dict[str, Any]:
    """Initialize an SVG reconstruction pack (`svg/v<N>/`) with frozen RapidOCR target.json."""
    pack = resolve_svg_pack(source, create_if_needed=True)
    bp_size = image_size(pack.blueprint_path)
    canvas = recon_sess.canvas_of(bp_size)
    targets = [t.to_dict() for t in recon_sess.targets(pack)]
    return {
        "ok": True,
        "svg_pack": str(pack.root),
        "blueprint_png": str(pack.blueprint_path),
        "blueprint_size_px": list(bp_size),
        "canvas_size_units": list(canvas),
        "source_svg": str(pack.source_path),
        "layout_json": str(pack.layout_path),
        "layout_frozen": pack.layout_frozen,
        "target_lines_count": len(targets),
        "target_lines": targets,
        "has_paper_context": (pack.root / "context").is_dir(),
    }


def svg_list_tools(pack_target: str) -> dict[str, Any]:
    """List all tools registered in FigureToolkit with their JSON schemas."""
    pack = resolve_svg_pack(pack_target, create_if_needed=True)
    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            tools = [
                {
                    "name": t.name,
                    "readonly": t.readonly,
                    "description": t.description,
                    "input_schema": t.input_schema,
                }
                for t in tk.list_tools()
            ]
        finally:
            tk.close()
    return {"ok": True, "svg_pack": str(pack.root), "tools_count": len(tools), "tools": tools}


def svg_call_tool(
    pack_target: str,
    tool_name: str,
    *,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute any FigureToolkit tool (`read_blueprint`, `preview_layout`, `submit_layout`, `trace_part`, `measure_region`, `compare_region`, `diff_region`, `set_attributes`, `draw_arrow`, `place_formulas`, `find_icons`, `place_icon`, `place_crop`, `generate_asset`, `render`, etc.) and persist output images."""
    pack = resolve_svg_pack(pack_target, create_if_needed=True)
    out_dir = pack.root / ".figo" / "tool_outputs"
    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            res = tk.execute_tool(tool_name, arguments or {})
            payload = save_tool_result(res, out_dir, f"svg_{tool_name}")
            latest = pack.history.latest()
            if latest is not None:
                rev_dir = pack.history.directory(latest.index)
                rev_imgs = {
                    name: str(rev_dir / name)
                    for name in ("compare.png", "render.png", "overlay.png")
                    if (rev_dir / name).is_file()
                }
                payload["latest_revision"] = {
                    "index": latest.index,
                    "action": latest.action,
                    "images": rev_imgs,
                }
        finally:
            tk.close()
    return payload


def svg_capture(pack_target: str) -> dict[str, Any]:
    """Re-render, measure, check, and record a revision after direct edits to figure.svg."""
    pack = resolve_svg_pack(pack_target)
    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            feedback = tk.after_edit(pack.source_path)
            verdict = tk.verdict()
            latest = pack.history.latest()
            rev_imgs: dict[str, str] = {}
            if latest is not None:
                rev_dir = pack.history.directory(latest.index)
                rev_imgs = {
                    name: str(rev_dir / name)
                    for name in ("compare.png", "render.png", "overlay.png")
                    if (rev_dir / name).is_file()
                }
        finally:
            tk.close()
    return {
        "ok": verdict.passed,
        "feedback": feedback,
        "verdict": verdict.to_dict(limit=30),
        "revision_images": rev_imgs,
    }


def svg_register_asset(
    pack_target: str,
    *,
    asset_id: str,
    image_path: str,
    into: str,
    x: float,
    y: float,
    width: float,
    height: float,
    prompt: str = "",
    clear_bg: bool = True,
    allow_text: bool = False,
    model_name: str = "antigravity-generate-image",
) -> dict[str, Any]:
    """Dual-mode equivalent of `generate_asset`: clear background, verify zero text via RapidOCR, place into figure.svg, record provenance, and capture revision."""
    if not _ASSET_ID_RE.fullmatch(asset_id):
        raise ValueError(f"asset_id must match 'asset-<lowercase-words>', got {asset_id!r}")
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")

    pack = resolve_svg_pack(pack_target)
    raw = png_bytes(Path(image_path).expanduser().resolve())
    if not allow_text:
        ocr_lines = read_text(raw)
        found_words = [l.text for l in ocr_lines if len(l.text.strip()) >= 2]
        if found_words:
            return {
                "ok": False,
                "error": f"Generated asset contains text {found_words!r}; isolated SVG assets must hold no text (redraw without text, or pass --allow-text).",
            }

    cleaned = background.clear_background(raw) if clear_bg else raw
    dest = pack.generated_dir / f"{asset_id}.png"
    write_bytes_atomic(dest, cleaned)
    rel_file = pack.relative(dest)

    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            ops = ObjectTools(tk)
            root = ops.load()
            parents = {child: parent for parent in iter_elements(root) for child in parent}
            target = next((e for e in iter_elements(root) if e.get("id") == into), None)
            if target is None:
                return {"ok": False, "error": f"No element in figure.svg with id {into!r}"}
            for el in [e for e in parents if e.get("id") == asset_id]:
                parents[el].remove(el)
            element_xml = (
                f'<image id="{asset_id}" href="{rel_file}" x="{x:g}" y="{y:g}" '
                f'width="{width:g}" height="{height:g}" preserveAspectRatio="xMidYMid meet" '
                f'ph-source="generated:{asset_id}"/>'
            )
            target.append(parse_fragment(root, element_xml))
            ops.save(root)
            Provenance(pack.provenance_path).add(
                asset_id,
                kind="generated",
                file=rel_file,
                api="antigravity",
                model=model_name,
                prompt=prompt,
            )
            rev = tk.capture("register_asset", {"id": asset_id, "into": into})
            verdict = tk.verdict()
        finally:
            tk.close()

    return {
        "ok": True,
        "placed": asset_id,
        "file": rel_file,
        "revision": rev.index,
        "verdict": verdict.to_dict(limit=20),
    }


def svg_gate(pack_target: str, *, run_residual: bool = True) -> dict[str, Any]:
    """Run all 25 SVG + fidelity + frozen-integrity + provenance + PDF export hard gate checks, plus cell-grid residual comparison."""
    pack = resolve_svg_pack(pack_target)
    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            verdict = tk.final_verdict()
            residual_msg = tk.critique() if (verdict.passed and run_residual) else None
            measured = tk.measure(pack.read_source(), rasterize=True, overlay=False)
            fidelity = None
            if measured.scene is not None:
                ctx = tk.check_context
                ctx.render = measured.png
                fidelity = measures(measured.scene, ctx)
                pack.update(fidelity=fidelity)
            latest = pack.history.latest()
            rev_imgs: dict[str, str] = {}
            if latest is not None:
                rev_dir = pack.history.directory(latest.index)
                rev_imgs = {
                    name: str(rev_dir / name)
                    for name in ("compare.png", "render.png", "overlay.png")
                    if (rev_dir / name).is_file()
                }
        finally:
            tk.close()

    ready_to_export = verdict.passed and residual_msg is None
    return {
        "ok": ready_to_export,
        "gate_passed": verdict.passed,
        "ready_to_finish": ready_to_export,
        "verdict": verdict.to_dict(limit=50),
        "residual_critique": residual_msg,
        "residual_rounds": pack.meta.get("residual_rounds") or [],
        "fidelity": fidelity,
        "revision_images": rev_imgs,
    }


def svg_export(pack_target: str, *, summary: str = "Reconstructed editable SVG in Antigravity.") -> dict[str, Any]:
    """Deliver final exports (`exports/figure.{svg,pdf,png,drawio}`), run headless Chrome draw.io MathJax verification, and write report.md."""
    pack = resolve_svg_pack(pack_target)
    with open_renderer() as renderer:
        tk = _build_toolkit(pack, renderer)
        try:
            verdict = tk.final_verdict()
            measured = tk.measure(pack.read_source(), rasterize=True, overlay=False)
            if measured.scene is not None:
                ctx = tk.check_context
                ctx.render = measured.png
                pack.update(fidelity=measures(measured.scene, ctx))
        finally:
            tk.close()

        record = RunRecord(
            phase="reconstruct",
            run_id="antigravity-reconstruct",
            planner="antigravity",
            model="antigravity",
            pack=str(pack.root),
            elapsed_s=0.0,
            agent_finish={"status": "done" if verdict.passed else "incomplete", "summary": summary},
            agent_error=None,
            verdict=verdict.to_dict(limit=50),
        )
        pack.record_session(record)
        deliver(pack, renderer, record)

    res = pack.result or {}
    return {
        "ok": bool(verdict.passed),
        "status": res.get("status"),
        "gate_passed": verdict.passed,
        "svg_source": str(pack.source_path),
        "exports": [str(pack.root / name) for name in (res.get("exports") or [])],
        "drawio_warnings": res.get("drawio_warnings") or [],
        "fidelity": pack.meta.get("fidelity"),
        "report_md": str(pack.report_path),
    }
