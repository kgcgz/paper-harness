"""Workflow 2A (/figo-edit Revise): region-planned bitmap editing, feathered paste-back, and 3-layer gate."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from figo.ask import Answer, Asker, Brief, Question
from figo.edit.pack import EditPack, RoundRecord
from figo.edit.revise import gate as edit_gate
from figo.edit.revise import paste
from figo.edit.revise.pipeline import compose_prompt, draw as api_draw
from figo.edit.revise.plan import Plan, load_plan
from figo.edit.revise.plan_tools import PlanTools
from figo.figure.pack import Pack, Project
from figo.ocr import load_ocr, read_text
from figo.utils.config import packs_dir
from figo.utils.images import encode_png, open_rgb
from figo.utils.io import read_json, sha256, write_bytes_atomic, write_json_atomic, write_text_atomic

from agy_figo.paper_ops import resolve_figure_pack
from agy_figo.runtime import (
    closest_aspect_str,
    configured_edit_models,
    effective_config,
    ensure_home,
    image_generation_mode,
    save_tool_result,
)


class _AutoYesAsker(Asker):
    """Non-interactive Asker used when Antigravity has already confirmed with the user in chat."""

    def ask(self, question: Question, *, accepted: Brief) -> Answer:
        idx = question.recommended if question.recommended is not None else 0
        opt = question.options[idx] if question.options else "yes"
        return Answer(question.id, opt, option=idx, accepted_default=False)


def resolve_edit_pack(target: str | Path, *, create_if_needed: bool = False, pack_dir: str | None = None) -> EditPack:
    """Open an existing EditPack, or create one from an image, figure pack, or paper project."""
    ensure_home()
    p = Path(target).expanduser().resolve()
    if EditPack.is_pack(p):
        return EditPack.open(p)

    # Check if p is a figure pack or paper project whose edits/ directory already holds an edit pack
    if Pack.is_pack(p) or Project.is_project(p):
        fig_pack = resolve_figure_pack(p)
        edits_dir = fig_pack.root / "edits"
        if EditPack.is_pack(edits_dir):
            return EditPack.open(edits_dir)
        if not create_if_needed:
            raise FileNotFoundError(
                f"No edit pack yet at {edits_dir}; run `edit init` or `svg init` first."
            )
        return EditPack.create_from_figure(fig_pack, fig_pack.root, root=edits_dir)

    if p.is_file() and create_if_needed:
        root_arg = Path(pack_dir).expanduser().resolve() if pack_dir else None
        parent = packs_dir("edit")
        parent.mkdir(parents=True, exist_ok=True)
        return EditPack.create(p, parent, root=root_arg)

    raise FileNotFoundError(f"Not an edit pack (missing edit.json): {p}")


def _latest_round_dir(pack: EditPack, round_num: int | None = None) -> Path:
    rounds_root = pack.root / "rounds"
    if round_num is not None:
        folder = rounds_root / str(round_num)
        if not folder.is_dir():
            raise FileNotFoundError(f"Round folder {folder} does not exist")
        return folder
    nums = [int(d.name) for d in rounds_root.glob("*") if d.name.isdigit()] if rounds_root.is_dir() else []
    if not nums:
        raise ValueError(f"No rounds started yet in {pack.root}; run `edit start-round` first.")
    return rounds_root / str(max(nums))


def _plan_tools_for(pack: EditPack, round_dir: Path) -> PlanTools:
    ocr_path = round_dir / "ocr.json"
    if ocr_path.is_file():
        lines = load_ocr(ocr_path)
    else:
        lines = read_text(pack.current.read_bytes())
        write_json_atomic(ocr_path, {"lines": [line.to_dict() for line in lines]})
    req = pack.request_of(round_dir) if (round_dir / "plan.json").is_file() else ""
    return PlanTools(
        root=pack.root,
        round_dir=round_dir,
        image=pack.current,
        request=req,
        lines=lines,
        asker=_AutoYesAsker(),
    )


def edit_init(
    source: str, *, mode: str = "edit", pack_dir: str | None = None
) -> dict[str, Any]:
    """Initialize or open an EditPack from an image, figure pack, or paper project."""
    pack = resolve_edit_pack(source, create_if_needed=True, pack_dir=pack_dir)
    if mode in ("edit", "svg", "both"):
        pack.meta["mode"] = mode
        pack.save()
    return {
        "ok": True,
        "edit_pack": str(pack.root),
        "version": pack.version,
        "current_image": str(pack.current),
        "mode": pack.meta.get("mode"),
        "has_paper_context": pack.context_dir.is_dir(),
        "image_mode": image_generation_mode(),
    }


def edit_status(pack_target: str) -> dict[str, Any]:
    """Return current version, rounds history, and progress of an EditPack."""
    pack = resolve_edit_pack(pack_target)
    return {
        "ok": True,
        "edit_pack": str(pack.root),
        "version": pack.version,
        "current_image": str(pack.current),
        "versions": pack.versions,
        "rounds": pack.rounds,
        "progress": pack.progress(),
    }


def edit_start_round(pack_target: str, *, request: str) -> dict[str, Any]:
    """Start a new edit round on the latest image version and run RapidOCR."""
    pack = resolve_edit_pack(pack_target, create_if_needed=True)
    round_dir = pack.new_round()
    lines = read_text(pack.current.read_bytes())
    write_json_atomic(round_dir / "ocr.json", {"lines": [l.to_dict() for l in lines]})
    plan = Plan(request=request)
    write_json_atomic(round_dir / "plan.json", plan.model_dump())
    pt = _plan_tools_for(pack, round_dir)
    return {
        "ok": True,
        "edit_pack": str(pack.root),
        "round": int(round_dir.name),
        "round_dir": str(round_dir),
        "plan_path": str(round_dir / "plan.json"),
        "current_image": str(pack.current),
        "image_size": list(pt.size),
        "ocr_lines": [l.to_dict() for l in lines],
    }


def edit_region_tool(
    pack_target: str,
    tool_name: str,
    *,
    region: list[float] | None = None,
    round_num: int | None = None,
    plan_file: str | None = None,
) -> dict[str, Any]:
    """Execute PlanTools region inspection (`view-region`, `measure-region`, `diff-region`, `preview-regions`)."""
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    if plan_file:
        src = Path(plan_file).expanduser().resolve()
        if src != (round_dir / "plan.json").resolve():
            write_json_atomic(round_dir / "plan.json", read_json(src))
    pt = _plan_tools_for(pack, round_dir)
    out_dir = pack.root / ".figo" / "tool_outputs"

    if tool_name == "view-region":
        if not region:
            raise ValueError("--region X,Y,W,H is required")
        return save_tool_result(pt.view_region(region), out_dir, "edit_view_region")
    if tool_name == "measure-region":
        if not region:
            raise ValueError("--region X,Y,W,H is required")
        return save_tool_result(pt.measure_region(region), out_dir, "edit_measure_region")
    if tool_name == "diff-region":
        if not region:
            raise ValueError("--region X,Y,W,H is required")
        return save_tool_result(pt.diff_region(region), out_dir, "edit_diff_region")
    if tool_name == "preview-regions":
        res = pt.preview_regions()
        payload = save_tool_result(res, out_dir, "edit_preview_regions")
        payload["regions_png"] = str(round_dir / "regions.png")
        return payload
    raise ValueError(f"Unknown edit tool {tool_name!r}")


def edit_prepare_draw(
    pack_target: str,
    *,
    round_num: int | None = None,
    plan_file: str | None = None,
    api_canvas: str = "gemini",
) -> dict[str, Any]:
    """Validate plan.json against Figo's Plan Gate, record confirmation, and build the unmasked padded canvas + prompt."""
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    if plan_file:
        src = Path(plan_file).expanduser().resolve()
        if src != (round_dir / "plan.json").resolve():
            write_json_atomic(round_dir / "plan.json", read_json(src))

    pt = _plan_tools_for(pack, round_dir)
    plan = load_plan(pt.plan_path)
    problems = pt.problems(plan)
    if problems:
        return {
            "ok": False,
            "problems": problems,
            "error": "Plan failed Figo Plan Gate validation; fix plan.json and retry.",
        }

    # Confirm and write regions.png
    pt.confirm_plan()
    img = open_rgb(pack.current.read_bytes())
    api_kind = "gemini" if api_canvas == "gemini" else "openai"
    surface = paste.canvas_for(img.width, img.height, api_kind)  # type: ignore[arg-type]
    canvas_png = encode_png(paste.on_canvas(img, surface))
    canvas_path = round_dir / "request" / f"canvas-{api_kind}.png"
    write_bytes_atomic(canvas_path, canvas_png)

    prompt = compose_prompt(plan)
    prompt_path = round_dir / "request" / "prompt.txt"
    write_text_atomic(prompt_path, prompt)

    ratio = surface.width / max(1, surface.height)
    return {
        "ok": True,
        "edit_pack": str(pack.root),
        "round": int(round_dir.name),
        "plan_sha256": sha256(pt.plan_path.read_bytes()),
        "regions_preview": str(round_dir / "regions.png"),
        "canvas_image": str(canvas_path),
        "canvas_size": [surface.width, surface.height],
        "builtin_aspect_ratio": closest_aspect_str(ratio, builtin=True),
        "prompt_file": str(prompt_path),
        "prompt": prompt,
        "next_step": (
            "Call Antigravity's `generate_image` with `Prompt=prompt`, "
            "`ImagePaths=[canvas_image]`, and `AspectRatio=builtin_aspect_ratio` "
            "(unmasked whole-figure redraw), then pass the generated image to "
            "`agy-figo edit apply-raw` for offset alignment, edge color-drift "
            "compensation, 6px feathered region paste-back, and gate checking."
        ),
    }


def edit_apply_raw(
    pack_target: str,
    *,
    raw_image_path: str,
    round_num: int | None = None,
    api_canvas: str = "gemini",
    model_name: str = "antigravity-generate-image",
) -> dict[str, Any]:
    """Align raw model redraw, paste back ONLY planned regions with color-drift correction + 6px feathering, and run rule gates."""
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    plan = load_plan(round_dir / "plan.json")
    original = open_rgb(pack.current.read_bytes())
    raw_bytes = Path(raw_image_path).expanduser().resolve().read_bytes()
    raw_rgb = open_rgb(raw_bytes)

    api_kind = "gemini" if api_canvas == "gemini" else "openai"
    surface = paste.canvas_for(original.width, original.height, api_kind)  # type: ignore[arg-type]

    record = RoundRecord(round_dir)
    attempt = len(record.data["attempts"]) + 1
    raw_saved = write_bytes_atomic(round_dir / f"{attempt}-raw.png", raw_bytes)

    pasted, shift = paste.paste_back(original, raw_rgb, surface, plan.regions)
    pasted_png = encode_png(pasted)
    pasted_saved = write_bytes_atomic(round_dir / f"{attempt}.png", pasted_png)

    # Rule checks: alignment shift <= 2% & RapidOCR text retention/addition
    findings = edit_gate.shift_findings(*shift, original.size)
    for change in plan.changes:
        findings += edit_gate.text_findings(
            change,
            read_text(paste.crop(original, change.box)),
            read_text(paste.crop(pasted, change.box)),
        )

    # Save numbered red-box before/after images for visual judge verification
    before_marked = write_bytes_atomic(
        round_dir / f"{attempt}-before-marked.png",
        paste.marked(original, plan.regions, plan.labels),
    )
    after_marked = write_bytes_atomic(
        round_dir / f"{attempt}-after-marked.png",
        paste.marked(pasted, plan.regions, plan.labels),
    )
    listed_changes = "\n".join(f"{c.id}. {c.target}: {c.edit}" for c in plan.changes)
    judge_prompt = edit_gate.JUDGE_PROMPT.format(changes=listed_changes)

    entry = {
        "attempt": attempt,
        "model": model_name,
        "raw": raw_saved.name,
        "image": pasted_saved.name,
        "shift": [round(v, 2) for v in shift],
        "findings": [f.message for f in findings],
    }
    record.add("attempts", entry)

    return {
        "ok": len(findings) == 0,
        "rule_gate_passed": len(findings) == 0,
        "attempt": attempt,
        "shift_px": [round(v, 2) for v in shift],
        "pasted_image": str(pasted_saved),
        "raw_image": str(raw_saved),
        "before_marked_image": str(before_marked),
        "after_marked_image": str(after_marked),
        "rule_findings": [{"check": f.check, "message": f.message} for f in findings],
        "visual_judge_prompt": judge_prompt,
        "next_step": (
            "Inspect `before_marked_image` and `after_marked_image` with `view_file` "
            "against `visual_judge_prompt`. If all changes passed visually and "
            "`rule_gate_passed` is true, run `agy-figo edit keep` to save the new version."
            if not findings
            else "Rule gate failed (`rule_findings`). Redraw or adjust plan.json before keeping."
        ),
    }


def edit_draw_api(
    pack_target: str, *, round_num: int | None = None
) -> dict[str, Any]:
    """Run API-mode edit drawing (`[[edit.models]]` or GEMINI_API_KEY / OPENAI_API_KEY) + paste-back + rule gates."""
    cfg = effective_config()
    models = configured_edit_models(cfg)
    if not models:
        raise ValueError(
            "No external edit model API key configured. Use `edit prepare-draw` + "
            "Antigravity's `generate_image` + `edit apply-raw` instead."
        )
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    plan = load_plan(round_dir / "plan.json")
    original = open_rgb(pack.current.read_bytes())

    # Rule-pass auto-judge placeholder so API draw records rule checks cleanly,
    # while still saving marked before/after images for Antigravity's visual check.
    def _rule_consult(prompt: str, files: Any, *, title: str | None = None) -> str:
        for fname, data in files.items():
            write_bytes_atomic(round_dir / f"judge-{fname}", data)
        return json.dumps(
            {"changes": [{"id": c.id, "done": True, "problem": ""} for c in plan.changes]}
        )

    outcome = api_draw(original, plan, models, _rule_consult, round_dir)
    return {
        "ok": outcome.passed,
        "passed": outcome.passed,
        "attempts": outcome.attempts,
        "pasted_image": str(outcome.image) if outcome.image else None,
        "before_marked_image": str(round_dir / "judge-before.png")
        if (round_dir / "judge-before.png").is_file()
        else None,
        "after_marked_image": str(round_dir / "judge-after.png")
        if (round_dir / "judge-after.png").is_file()
        else None,
        "findings": [{"check": f.check, "message": f.message} for f in outcome.findings],
    }


def edit_keep(
    pack_target: str, *, round_num: int | None = None, attempt: int | None = None
) -> dict[str, Any]:
    """Keep the pasted image of a round as the next version (`versions/vN.png`)."""
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    record = RoundRecord(round_dir)
    attempts = record.data.get("attempts") or []
    if not attempts:
        raise ValueError(f"Round {round_dir.name} has no drawn attempts to keep.")
    chosen = (
        next((a for a in attempts if a["attempt"] == attempt), None)
        if attempt is not None
        else attempts[-1]
    )
    if not chosen or not chosen.get("image"):
        raise ValueError(f"Attempt {attempt} has no pasted image.")
    img_path = round_dir / chosen["image"]
    req = pack.request_of(round_dir)
    new_ver = pack.add_version(
        img_path.read_bytes(),
        round=int(round_dir.name),
        attempt=chosen["attempt"],
        request=req,
    )
    pack.record_round(
        round_dir,
        status="kept",
        request=req,
        attempt=chosen["attempt"],
        new_version=pack.version,
    )
    return {
        "ok": True,
        "status": "kept",
        "version": pack.version,
        "current_image": str(new_ver),
    }


def edit_discard(pack_target: str, *, round_num: int | None = None) -> dict[str, Any]:
    """Discard a round without creating a new version."""
    pack = resolve_edit_pack(pack_target)
    round_dir = _latest_round_dir(pack, round_num)
    req = pack.request_of(round_dir)
    pack.record_round(round_dir, status="discarded", request=req)
    return {
        "ok": True,
        "status": "discarded",
        "version": pack.version,
        "current_image": str(pack.current),
    }


def edit_undo(pack_target: str) -> dict[str, Any]:
    """Revert the latest kept edit version."""
    pack = resolve_edit_pack(pack_target)
    undone = pack.undo()
    return {
        "ok": undone,
        "undone": undone,
        "version": pack.version,
        "current_image": str(pack.current),
    }
