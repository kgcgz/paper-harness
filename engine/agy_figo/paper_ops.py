"""Workflow 1 (/figo-paper): paper extraction, frozen FigureSpec, style/exemplars, and dual-mode blueprint candidates."""

from __future__ import annotations

import io
import shutil
from pathlib import Path
from typing import Any

from figo.figure import blueprint as bp_mod
from figo.figure import candidates as cand_mod
from figo.figure.exemplars import exemplar_inputs
from figo.figure.measure import screen, screening_line
from figo.figure.pack import Pack, Project
from figo.figure.pipeline import add_figure, create_pack, deliver_blueprint
from figo.figure.spec import load_spec
from figo.figure.spec_tools import SpecTools
from figo.figure.style import add_reference, builtin_styles, style_inputs
from figo.figure.style_tools import ExemplarTools
from figo.figure.web_tools import WebTools
from figo.imagegen import ImageSettings
from figo.library.store import Library
from figo.ocr import read_text
from figo.sources.paper import Mask, PaperTools
from figo.tools.file_tools import png_bytes
from figo.utils.clock import now
from figo.utils.io import read_json, write_bytes_atomic, write_json_atomic, write_text_atomic

from agy_figo.runtime import (
    apply_palette_to_home,
    closest_aspect_str,
    configured_image_settings,
    effective_config,
    ensure_home,
    image_generation_mode,
    parse_aspect_arg,
    save_tool_result,
)


def resolve_figure_pack(target: str | Path) -> Pack:
    """Open a Figure Pack directly or via a Project's current figure."""
    p = Path(target).expanduser().resolve()
    if Pack.is_pack(p):
        return Pack.open(p)
    if Project.is_project(p):
        proj = Project.open(p)
        current = proj.meta.get("current")
        for item in proj.figures:
            if item["id"] == current:
                return Pack.open(proj.root / item["path"])
        if proj.figures:
            return Pack.open(proj.root / proj.figures[-1]["path"])
    raise FileNotFoundError(
        f"{p} is neither a Figo figure pack (pack.json) nor a paper project (project.json)"
    )


def parse_mask(mask_str: str | None) -> Mask | None:
    """Parse 'PAGE:L,T,R,B' into a Figo Mask."""
    if not mask_str:
        return None
    page_part, box_part = mask_str.split(":", 1)
    coords = [float(x) for x in box_part.split(",")]
    if len(coords) != 4:
        raise ValueError(f"mask must be PAGE:L,T,R,B, got {mask_str!r}")
    return Mask(page=int(page_part), box=(coords[0], coords[1], coords[2], coords[3]))


def paper_init(
    source: str,
    *,
    figure: str | None = None,
    aspect: str | float | None = None,
    width_cm: float = 17.5,
    style: str = "",
    style_preset: str | None = None,
    palette: str | None = None,
    sketch: str | None = None,
    sketch_figure: str | None = None,
    spec_file: str | None = None,
    mask: str | None = None,
    references: list[str] | None = None,
    font: str | None = None,
    copy_to: str | None = None,
    pack_dir: str | None = None,
) -> dict[str, Any]:
    """Create a paper project & figure pack (or add a figure to an existing project)."""
    ensure_home()
    cfg = effective_config()
    palette_info = None
    if palette:
        palette_info = apply_palette_to_home(palette)

    aspect_float = parse_aspect_arg(aspect)
    from figo.figure.pack import FigureOptions
    from figo.figure.style import preset as load_preset
    from figo.fonts import get_font_set
    from figo.utils.config import get_font_set_name

    resolved_font = font or get_font_set_name(cfg)
    get_font_set(resolved_font)
    if style_preset:
        load_preset(style_preset)
    base_img = configured_image_settings(cfg)
    opts = FigureOptions(
        width_cm=width_cm,
        aspect_ratio=base_img.resolve_aspect(aspect_float),
        style=style,
        copy_to=copy_to,
        font=resolved_font,
        style_preset=style_preset or None,
    )
    sketch_path = Path(sketch).expanduser().resolve() if sketch else None
    spec_path = Path(spec_file).expanduser().resolve() if spec_file else None
    refs = references or []

    src_path = Path(source).expanduser()
    if src_path.exists() and Project.is_project(src_path.resolve()):
        if not figure:
            raise ValueError(
                f"{src_path} is an existing paper project; pass --figure 'Name' to add another figure."
            )
        proj = Project.open(src_path.resolve())
        pack = add_figure(
            proj,
            figure=figure,
            options=opts,
            sketch=sketch_path,
            sketch_figure=sketch_figure,
            spec=spec_path,
            references=refs,
        )
    else:
        root_arg = Path(pack_dir).expanduser().resolve() if pack_dir else None
        pack = create_pack(
            source,
            options=opts,
            sketch=sketch_path,
            sketch_figure=sketch_figure,
            spec=spec_path,
            mask=parse_mask(mask),
            root=root_arg,
            references=refs,
        )

    paper = pack.paper()
    pages = sorted(p.name for p in pack.pages_dir.glob("*.png")) if pack.pages_dir.is_dir() else []
    figs = sorted(p.name for p in pack.figures_dir.glob("*.png")) if pack.figures_dir.is_dir() else []

    return {
        "ok": True,
        "project_root": str(pack.project_root) if pack.project_root else None,
        "pack_root": str(pack.root),
        "title": paper.title,
        "sections": [
            {"id": s.id, "title": s.title, "chars": len(s.text)}
            for s in paper.sections
        ],
        "pages_count": len(pages),
        "pages_dir": str(pack.pages_dir) if pages else None,
        "extracted_figures": figs,
        "spec_frozen": pack.spec_frozen,
        "palette_applied": palette_info["palette"] if palette_info else None,
        "builtin_style_presets": list(builtin_styles().keys()),
        "image_mode": image_generation_mode(cfg),
    }


def paper_outline(pack_target: str) -> dict[str, Any]:
    """Return the extracted paper outline, sections, and page/figure paths."""
    pack = resolve_figure_pack(pack_target)
    tools = PaperTools(pack.paper())
    res = tools.paper_outline()
    return {
        "ok": not res.is_error,
        "pack_root": str(pack.root),
        "outline": res.data,
        "pages": sorted(str(p) for p in pack.pages_dir.glob("*.png"))
        if pack.pages_dir.is_dir()
        else [],
        "figures": sorted(str(p) for p in pack.figures_dir.glob("*.png"))
        if pack.figures_dir.is_dir()
        else [],
    }


def paper_read(pack_target: str, section: str | None = None) -> dict[str, Any]:
    """Read a specific section (or full paper.md) from the extracted paper."""
    pack = resolve_figure_pack(pack_target)
    tools = PaperTools(pack.paper())
    if section:
        res = tools.read_paper(section)
        return {"ok": not res.is_error, "data": res.data}
    text = pack.paper_path.read_text(encoding="utf-8") if pack.paper_path.is_file() else ""
    return {"ok": True, "paper_markdown": text}


def paper_crop_figure(
    pack_target: str, *, page: int, box: list[float], figure: str
) -> dict[str, Any]:
    """Crop an existing figure from the paper's PDF page into input/sketch.png."""
    pack = resolve_figure_pack(pack_target)
    st = SpecTools(pack=pack, paper=pack.paper(), asker=None)
    res = st.use_paper_figure(page=page, box=box, figure=figure)
    return save_tool_result(res, pack.root / ".figo" / "tool_outputs", "sketch_crop")


def paper_research(
    pack_target: str, *, query: str | None = None, fetch_url: str | None = None
) -> dict[str, Any]:
    """Search academic papers/web or fetch a URL into notes/web/ via Figo's WebTools."""
    pack = resolve_figure_pack(pack_target)
    from figo.figure.research import FetchLog

    wt = WebTools(pack, log=FetchLog(pack.research_log_path))
    if query:
        res = wt.web_search(query)
        return save_tool_result(res, pack.root / ".figo" / "tool_outputs", "web_search")
    if fetch_url:
        res = wt.web_fetch(fetch_url)
        return save_tool_result(res, pack.root / ".figo" / "tool_outputs", "web_fetch")
    raise ValueError("Pass either --query or --fetch-url")


def paper_submit_spec(
    pack_target: str,
    *,
    spec_file: str | None = None,
    brief_file: str | None = None,
) -> dict[str, Any]:
    """Validate figure_spec.json against all Figo SpecTools gates and freeze it by SHA-256."""
    pack = resolve_figure_pack(pack_target)
    if brief_file:
        src_brief = Path(brief_file).expanduser().resolve()
        if src_brief != pack.summary_path.resolve():
            pack.notes_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_brief, pack.summary_path)
    if spec_file:
        src_spec = Path(spec_file).expanduser().resolve()
        if src_spec != pack.spec_path.resolve():
            shutil.copyfile(src_spec, pack.spec_path)

    if not pack.spec_path.is_file():
        return {
            "ok": False,
            "error": f"Missing {pack.spec_path}. Write figure_spec.json before submitting.",
        }

    # Match the number of layout directions in figure_spec.json unless explicitly pinned in config.toml
    cfg = effective_config()
    raw_spec = read_json(pack.spec_path)
    num_prompts = len(raw_spec.get("image_prompts") or []) or 1
    pinned_dirs = (cfg.get("image") or {}).get("directions")
    base_settings = configured_image_settings(cfg)
    images = ImageSettings(
        models=base_settings.models,
        fallbacks=base_settings.fallbacks,
        directions=int(pinned_dirs) if pinned_dirs is not None else num_prompts,
        aspects=base_settings.aspects,
        aspect=base_settings.aspect,
    )

    st = SpecTools(pack=pack, paper=pack.paper(), asker=None, images=images)
    res = st.submit_spec()
    out = save_tool_result(res, pack.root / ".figo" / "tool_outputs", "submit_spec")
    out["spec_path"] = str(pack.spec_path)
    out["spec_frozen"] = pack.spec_frozen
    return out


def paper_style_action(
    pack_target: str,
    action: str,
    *,
    query: str = "",
    topic: str | None = None,
    structure: str | None = None,
    exemplar_id: str = "",
    ids: list[str] | None = None,
    sets_file: str | None = None,
    direction: int = 1,
    reference: str | None = None,
    ref_files: list[str] | None = None,
) -> dict[str, Any]:
    """Run style & exemplar operations (add-ref, find-exemplars, view-exemplar, compare-exemplars, induce-style, pick-reference)."""
    ensure_home()
    pack = resolve_figure_pack(pack_target)

    if action == "add-ref":
        added = []
        for rf in ref_files or []:
            p = add_reference(pack, rf)
            added.append(str(p))
        pack.save()
        return {"ok": True, "added_references": added}

    if not pack.spec_frozen:
        raise ValueError("Freeze figure_spec.json with `submit-spec` before running exemplar library tools.")
    spec = load_spec(pack.spec_path)
    library = Library.default()
    et = ExemplarTools(
        pack,
        library,
        own_paper=pack.paper().title,
        directions=len(spec.image_prompts),
    )
    out_dir = pack.root / ".figo" / "tool_outputs"

    if action == "find-exemplars":
        res = et.find_exemplars(query=query, topic=topic, structure=structure)  # type: ignore[arg-type]
        return save_tool_result(res, out_dir, "find_exemplars")
    if action == "view-exemplar":
        res = et.view_exemplar(id=exemplar_id)
        return save_tool_result(res, out_dir, f"exemplar_{exemplar_id}")
    if action == "compare-exemplars":
        res = et.compare_exemplars(ids=ids or [])
        return save_tool_result(res, out_dir, "compare_exemplars")
    if action == "induce-style":
        if not sets_file:
            raise ValueError("--sets-file JSON path is required for induce-style")
        sets_data = read_json(Path(sets_file).expanduser().resolve())
        sets_list = sets_data["sets"] if isinstance(sets_data, dict) and "sets" in sets_data else sets_data
        res = et.induce_style(sets=sets_list)
        return save_tool_result(res, out_dir, "induce_style")
    if action == "pick-reference":
        ex_json = pack.root / "exemplars" / "exemplars.json"
        if not ex_json.is_file():
            raise FileNotFoundError(f"No induced style sets at {ex_json}")
        records = read_json(ex_json)
        matched = False
        for entry in records:
            if entry.get("direction") == direction:
                entry["reference"] = None if reference in (None, "", "none", "None") else reference
                matched = True
        if not matched:
            raise ValueError(f"Direction {direction} not found in {ex_json}")
        write_json_atomic(ex_json, records)
        return {"ok": True, "direction": direction, "reference": reference}

    raise ValueError(f"Unknown style action {action!r}")


def paper_prepare_prompts(pack_target: str) -> dict[str, Any]:
    """Compose the exact layered prompts and reference images for every layout direction.

    Used in Antigravity's zero-key built-in mode (`generate_image` tool) as well
    as for inspecting exact candidate prompts before API generation.
    """
    ensure_home()
    pack = resolve_figure_pack(pack_target)
    if not pack.spec_frozen:
        raise ValueError("figure_spec.json must be submitted and frozen first (`submit-spec`).")
    spec = load_spec(pack.spec_path)
    has_sketch = pack.sketch_path.is_file()
    style = style_inputs(pack)
    exemplars = exemplar_inputs(pack)

    pack.candidates_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = pack.root / ".figo" / "prompt_refs"
    staging_dir.mkdir(parents=True, exist_ok=True)

    # Materialize any reference bytes to disk paths so Antigravity's `generate_image`
    # tool can accept them directly via `ImagePaths` (max 3 images).
    style_ref_paths: list[str] = []
    for idx, (fname, data) in enumerate(style.images, 1):
        p = staging_dir / f"style-ref-{idx}-{Path(fname).stem}.png"
        write_bytes_atomic(p, data)
        style_ref_paths.append(str(p.resolve()))

    builtin_ratio = closest_aspect_str(spec.aspect_ratio, builtin=True)
    api_ratio = closest_aspect_str(spec.aspect_ratio, builtin=False)

    directions_out: list[dict[str, Any]] = []
    for d_idx, raw_direction in enumerate(spec.image_prompts):
        ex = exemplars.for_prompt(d_idx)
        default_look = not cand_mod.picture_sets_look(style, ex)
        sys_text = cand_mod.system_prompt(default_look=default_look)
        user_text = cand_mod.compose_prompt(
            raw_direction,
            style=style,
            sketch=has_sketch,
            exemplar=ex,
        )
        name = f"c{d_idx + 1}"
        prompt_txt_path = pack.candidates_dir / f"{name}.txt"
        write_text_atomic(prompt_txt_path, cand_mod.prompt_record(sys_text, user_text))

        dir_ref_paths: list[str] = []
        if has_sketch:
            dir_ref_paths.append(str(pack.sketch_path.resolve()))
        dir_ref_paths.extend(style_ref_paths)
        for e_idx, (efname, edata) in enumerate(ex.images, 1):
            ep = staging_dir / f"d{d_idx + 1}-exemplar-{e_idx}-{Path(efname).stem}.png"
            write_bytes_atomic(ep, edata)
            dir_ref_paths.append(str(ep.resolve()))

        # Combined single-string prompt for tools like Antigravity's built-in `generate_image`
        # that take a single `Prompt` string (no separate system field).
        combined = f"{sys_text}\n\n---\n\nBRIEF:\n{user_text}"
        directions_out.append(
            {
                "candidate_name": name,
                "direction": d_idx + 1,
                "aspect_ratio_numeric": round(spec.aspect_ratio, 4),
                "builtin_aspect_ratio": builtin_ratio,
                "gemini_api_aspect_ratio": api_ratio,
                "reference_image_paths": dir_ref_paths[:3],
                "prompt_record_file": str(prompt_txt_path),
                "combined_prompt": combined,
                "system_prompt": sys_text,
                "user_prompt": user_text,
                "style_source": style.source,
                "exemplar_id": ex.id,
            }
        )

    return {
        "ok": True,
        "pack_root": str(pack.root),
        "directions_count": len(directions_out),
        "directions": directions_out,
        "next_step": (
            "For each direction, call Antigravity's `generate_image` tool with "
            "`Prompt=combined_prompt`, `AspectRatio=builtin_aspect_ratio`, and "
            "`ImagePaths=reference_image_paths` (if non-empty), then register each "
            "generated image via `agy-figo paper register-candidate`."
        ),
    }


def paper_register_candidate(
    pack_target: str,
    *,
    image_path: str,
    direction: int = 1,
    name: str | None = None,
    model_name: str = "antigravity-generate-image",
    parent: str | None = None,
    feedback: str | None = None,
) -> dict[str, Any]:
    """Ingest an externally/builtin-generated candidate image, run RapidOCR screening, and update pack.json."""
    ensure_home()
    pack = resolve_figure_pack(pack_target)
    if not pack.spec_frozen:
        raise ValueError("figure_spec.json must be frozen before registering candidates.")
    spec = load_spec(pack.spec_path)
    src_img = Path(image_path).expanduser().resolve()
    if not src_img.is_file():
        raise FileNotFoundError(f"Candidate image not found: {src_img}")

    png = png_bytes(src_img)
    existing: list[dict[str, Any]] = list(pack.blueprint.get("candidates") or [])
    if not name:
        if parent:
            kind = "e" if feedback else "r"
            taken = {c["name"] for c in existing}
            idx = 1
            while f"{parent}-{kind}{idx}" in taken:
                idx += 1
            name = f"{parent}-{kind}{idx}"
        else:
            name = f"c{direction}"

    pack.candidates_dir.mkdir(parents=True, exist_ok=True)
    d_zero = max(0, min(len(spec.image_prompts) - 1, direction - 1))
    style = style_inputs(pack)
    ex = exemplar_inputs(pack).for_prompt(d_zero)
    prompt_txt_path = pack.candidates_dir / f"{name}.txt"
    if not prompt_txt_path.is_file():
        default_look = not cand_mod.picture_sets_look(style, ex)
        sys_text = cand_mod.system_prompt(default_look=default_look)
        user_text = (
            cand_mod.compose_prompt(
                cand_mod.EDIT_TEMPLATE.format(feedback=feedback.strip())
            )
            if feedback
            else cand_mod.compose_prompt(
                spec.image_prompts[d_zero],
                style=style,
                sketch=pack.sketch_path.is_file(),
                exemplar=ex,
            )
        )
        write_text_atomic(prompt_txt_path, cand_mod.prompt_record(sys_text, user_text))
    else:
        user_text = spec.image_prompts[d_zero]

    target_png = pack.candidates_dir / f"{name}.png"
    write_bytes_atomic(target_png, png)
    lines = read_text(png)
    screening = screen(lines, spec)

    record: dict[str, Any] = {
        "name": name,
        "model": model_name,
        "api": "antigravity",
        "fallback": None,
        "direction": d_zero,
        "parent": parent,
        "feedback": feedback,
        "style": style.source,
        "exemplar": ex.id,
        "image": f"blueprint/candidates/{name}.png",
        "prompt": f"blueprint/candidates/{name}.txt",
        "error": None,
        "attempts": 1,
        "created_at": now(),
        "screening": screening,
    }
    write_json_atomic(
        pack.candidates_dir / f"{name}.json",
        {
            **record,
            "provenance": {
                "api": "antigravity",
                "model": model_name,
                "prompt": user_text,
                "source_file": str(src_img),
            },
            "ocr": [line.to_dict() for line in lines],
        },
    )

    updated = [c for c in existing if c["name"] != name] + [record]
    updated.sort(key=lambda c: c["name"])
    bp_state = dict(pack.blueprint)
    bp_state["candidates"] = updated
    bp_state.setdefault("chosen", None)
    bp_state.setdefault("rounds", [])
    pack.update(blueprint=bp_state)

    ranked_list = bp_mod.ranked(updated)
    return {
        "ok": True,
        "registered": record,
        "summary_line": screening_line(record),
        "ranked_candidates": [
            {
                "rank": idx,
                "name": c["name"],
                "summary": screening_line(c),
                "image_path": str(pack.root / c["image"]),
                "score": (c.get("screening") or {}).get("score"),
            }
            for idx, c in enumerate(ranked_list, 1)
        ],
    }


def paper_generate_candidates(pack_target: str) -> dict[str, Any]:
    """Draw all configured API models x layout directions in parallel + RapidOCR screening."""
    ensure_home()
    pack = resolve_figure_pack(pack_target)
    if not pack.spec_frozen:
        raise ValueError("figure_spec.json must be frozen before generating candidates.")
    spec = load_spec(pack.spec_path)
    cfg = effective_config()
    base = configured_image_settings(cfg)
    if not base.models or not any(getattr(m, "api_key", "") for m in base.models):
        raise ValueError(
            "No external image API key is configured in config.toml or GEMINI_API_KEY / OPENAI_API_KEY. "
            "Use `paper prepare-prompts` + Antigravity's built-in `generate_image` + `paper register-candidate` instead."
        )
    pinned_dirs = (cfg.get("image") or {}).get("directions")
    settings = ImageSettings(
        models=base.models,
        fallbacks=base.fallbacks,
        directions=int(pinned_dirs) if pinned_dirs is not None else len(spec.image_prompts),
        aspects=base.aspects,
        aspect=base.aspect,
    )
    records = cand_mod.make_candidates(pack, spec, settings)
    ranked_list = bp_mod.ranked(records)
    sheet_path = _render_candidates_sheet(pack, ranked_list)
    return {
        "ok": True,
        "pack_root": str(pack.root),
        "contact_sheet": str(sheet_path) if sheet_path else None,
        "ranked_candidates": [
            {
                "rank": idx,
                "name": c["name"],
                "summary": screening_line(c),
                "image_path": str(pack.root / c["image"]),
                "screening": c.get("screening"),
            }
            for idx, c in enumerate(ranked_list, 1)
        ],
    }


def _render_candidates_sheet(
    pack: Pack, candidates: list[dict[str, Any]]
) -> Path | None:
    """Create a labeled visual contact sheet of all drawn candidates."""
    from PIL import Image, ImageDraw

    drawn = [c for c in candidates if c.get("image") and (pack.root / c["image"]).is_file()]
    if not drawn:
        return None
    thumbs: list[tuple[str, Image.Image]] = []
    cell_w = 720
    for idx, c in enumerate(drawn, 1):
        im = Image.open(pack.root / c["image"]).convert("RGB")
        scale = cell_w / max(1, im.width)
        im = im.resize((cell_w, max(1, round(im.height * scale))), Image.Resampling.LANCZOS)
        rec_tag = " [RECOMMENDED]" if idx == 1 else ""
        scr = c.get("screening") or {}
        found = len(scr.get("found") or [])
        total = found + len(scr.get("misspelled") or []) + len(scr.get("missing") or [])
        label = f"#{idx} {c['name']} (dir {(c.get('direction') or 0) + 1}) — OCR {found}/{total} labels{rec_tag}"
        thumbs.append((label, im))

    cols = min(2, len(thumbs))
    rows = (len(thumbs) + cols - 1) // cols
    max_h = max(im.height for _, im in thumbs)
    pad = 20
    header_h = 36
    sheet_w = cols * cell_w + (cols + 1) * pad
    sheet_h = rows * (max_h + header_h) + (rows + 1) * pad
    canvas = Image.new("RGB", (sheet_w, sheet_h), (248, 250, 252))
    draw = ImageDraw.Draw(canvas)

    for i, (label, im) in enumerate(thumbs):
        r, col = divmod(i, cols)
        x = pad + col * (cell_w + pad)
        y = pad + r * (max_h + header_h + pad)
        draw.rectangle([x - 2, y + header_h - 2, x + im.width + 2, y + header_h + im.height + 2], outline=(148, 163, 184), width=2)
        draw.text((x + 4, y + 8), label, fill=(15, 23, 42))
        canvas.paste(im, (x, y + header_h))

    out_path = pack.blueprint_dir / "candidates_sheet.png"
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    write_bytes_atomic(out_path, buf.getvalue())
    return out_path


def paper_contact_sheet(pack_target: str) -> dict[str, Any]:
    """Render and return the ranked candidate contact sheet and OCR screening table."""
    pack = resolve_figure_pack(pack_target)
    candidates = list(pack.blueprint.get("candidates") or [])
    ranked_list = bp_mod.ranked(candidates)
    sheet = _render_candidates_sheet(pack, ranked_list)
    return {
        "ok": True,
        "contact_sheet": str(sheet) if sheet else None,
        "ranked_candidates": [
            {
                "rank": idx,
                "name": c["name"],
                "summary": screening_line(c),
                "image_path": str(pack.root / c["image"]),
                "screening": c.get("screening"),
            }
            for idx, c in enumerate(ranked_list, 1)
        ],
    }


def paper_select_blueprint(
    pack_target: str, *, candidate_name: str | None = None
) -> dict[str, Any]:
    """Select the winning candidate (or top-ranked default), write blueprint.png + ocr.json, and deliver report.md."""
    pack = resolve_figure_pack(pack_target)
    candidates = list(pack.blueprint.get("candidates") or [])
    ranked_list = bp_mod.ranked(candidates)
    if not ranked_list:
        raise ValueError("No drawn candidates exist in this pack yet.")

    if candidate_name:
        chosen = next((c for c in ranked_list if c["name"] == candidate_name), None)
        if chosen is None:
            known = [c["name"] for c in ranked_list]
            raise ValueError(f"Unknown candidate {candidate_name!r}; available: {known}")
        by = "user"
    else:
        chosen = ranked_list[0]
        by = "default"

    shutil.copyfile(pack.candidate_image(chosen["name"]), pack.blueprint_path)
    lines = cand_mod.candidate_file(pack, chosen["name"]).get("ocr", [])
    write_json_atomic(
        pack.blueprint_ocr_path, {"blueprint": chosen["name"], "lines": lines}
    )
    rounds = list(pack.blueprint.get("rounds") or [])
    rounds.append(
        {
            "question": f"q-blueprint-{len(rounds) + 1}",
            "options": [c["name"] for c in ranked_list[:4]],
            "chose": chosen["name"],
        }
    )
    pack.update(
        blueprint={
            **pack.blueprint,
            "rounds": rounds,
            "chosen": chosen["name"],
            "chosen_by": by,
        }
    )
    deliver_blueprint(pack)
    return {
        "ok": True,
        "status": "blueprint_ready",
        "chosen": chosen["name"],
        "chosen_by": by,
        "blueprint_png": str(pack.blueprint_path),
        "report_md": str(pack.report_path),
        "next_step": f"Run `agy-figo svg init {pack.project_root or pack.root}` to reconstruct editable SVG / PDF / draw.io, or `agy-figo edit init {pack.blueprint_path}` to revise regions.",
    }
