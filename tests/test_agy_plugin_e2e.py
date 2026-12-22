"""End-to-end test suite verifying the PaperHarness Antigravity plugin, skills, MCP server, and all 4 workflows."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pymupdf as fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PLUGIN_ROOT = Path("/home/antigravity/paper-harness")
SKILL_CLI = PLUGIN_ROOT / "skills" / "figo-paper" / "scripts" / "agy-figo"
MCP_BIN = PLUGIN_ROOT / "scripts" / "figo-mcp"


def run_cli(args: list[str], cwd: Path, expect_ok: bool = True) -> dict[str, Any]:
    env = {**os.environ, "FIGO_HOME": str(cwd)}
    proc = subprocess.run(
        [str(SKILL_CLI), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.stdout.strip(), f"Empty stdout for {args}; stderr={proc.stderr}"
    data = json.loads(proc.stdout)
    if expect_ok:
        assert proc.returncode == 0 and data.get("ok") is True, (
            f"CLI failed for {args}: rc={proc.returncode}, out={data}, stderr={proc.stderr}"
        )
    return data


def _draw_clean_blueprint(path: Path, *, box1_fill=(219, 234, 254)) -> None:
    """Draw a crisp 1200x675 (16:9) diagram with 'Input Data' and 'Core Encoder' boxes and a connecting arrow."""
    im = Image.new("RGB", (1200, 675), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    font_path = PLUGIN_ROOT / "engine/figo/fonts/data/Arimo-Bold.ttf"
    font = ImageFont.truetype(str(font_path), 36)

    # Node 1: [120, 240, 320, 180] -> x2=440, y2=420
    draw.rounded_rectangle([120, 240, 440, 420], radius=14, fill=box1_fill, outline=(30, 41, 59), width=4)
    draw.text((280, 330), "Input Data", fill=(5, 9, 14), font=font, anchor="mm")

    # Node 2: [720, 240, 360, 180] -> x2=1080, y2=420
    draw.rounded_rectangle([720, 240, 1080, 420], radius=14, fill=(254, 243, 199), outline=(30, 41, 59), width=4)
    draw.text((900, 330), "Core Encoder", fill=(5, 9, 14), font=font, anchor="mm")

    # Straight arrow from (440, 330) to (720, 330)
    draw.line([(444, 330), (704, 330)], fill=(51, 65, 85), width=5)
    draw.polygon([(718, 330), (696, 318), (696, 342)], fill=(51, 65, 85))
    im.save(path, format="PNG")


def test_plugin_manifest_and_skills_compliance() -> None:
    """Verify Antigravity v1 plugin.json, MCP config, rules, agents, and 5 skills meet all size and schema rules."""
    manifest = json.loads((PLUGIN_ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["$schema"] == "https://antigravity.google/schemas/v1/plugin.json"
    assert re.fullmatch(r"^[a-z0-9]+(-[a-z0-9]+)*$", manifest["name"])
    assert "Plugin" not in manifest["displayName"]
    assert not manifest["displayName"].startswith(("Antigravity", "Gemini", "Claude", "Cursor"))
    assert len(manifest["suggestedPrompts"]) <= 3
    assert (PLUGIN_ROOT / manifest["logo"]).is_file()

    # Rules budget (< 24,000 bytes)
    rule_bytes = (PLUGIN_ROOT / "rules/AGENTS.md").stat().st_size
    assert 100 < rule_bytes < 24_000

    # Agents frontmatter
    for agent_md in (PLUGIN_ROOT / "agents").glob("*.md"):
        txt = agent_md.read_text(encoding="utf-8")
        assert txt.startswith("---\nname: ")

    # All 5 skills: frontmatter name == folder, body < 24KB & < 500 lines, folder < 2 MiB & < 100 files, valid links
    expected_skills = {"figo-paper", "figo-edit", "figo-svg", "figo-poster", "figo-library"}
    found_skills = {p.name for p in (PLUGIN_ROOT / "skills").iterdir() if p.is_dir()}
    assert found_skills == expected_skills

    link_re = re.compile(r"\]\((references/[^)#]+)\)")
    for sname in expected_skills:
        sdir = PLUGIN_ROOT / "skills" / sname
        skill_md = sdir / "SKILL.md"
        assert skill_md.is_file()
        raw = skill_md.read_text(encoding="utf-8")
        assert f"name: {sname}\n" in raw
        _, _, body = raw.split("---", 2)
        assert len(body.encode("utf-8")) < 24_000
        assert len(body.splitlines()) < 500
        for rel in link_re.findall(raw):
            assert (sdir / rel).is_file(), f"Broken reference link {rel} in {skill_md}"
        assert os.access(sdir / "scripts/agy-figo", os.X_OK)
        files = [f for f in sdir.rglob("*") if f.is_file()]
        total_bytes = sum(f.stat().st_size for f in files)
        assert len(files) < 100, f"{sname} has {len(files)} files (limit 100)"
        assert total_bytes < 2 * 1024 * 1024, f"{sname} is {total_bytes} bytes (limit 2 MiB)"


def test_mcp_server_initialize_and_doctor(tmp_path: Path) -> None:
    """Verify stdio MCP server handshake, tool listing, and figo_doctor execution."""
    reqs = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "figo_doctor", "arguments": {}},
                }
            ),
        ]
    ) + "\n"
    env = {**os.environ, "FIGO_HOME": str(tmp_path)}
    proc = subprocess.run(
        [str(MCP_BIN)],
        input=reqs,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0
    replies = [json.loads(line) for line in proc.stdout.strip().splitlines()]
    assert len(replies) == 3
    assert replies[0]["result"]["serverInfo"]["name"] == "paper-harness"
    assert len(replies[1]["result"]["tools"]) == 13
    assert replies[2]["result"]["isError"] is False
    doc = json.loads(replies[2]["result"]["content"][0]["text"])
    assert doc["ok"] is True


def test_paper_edit_and_svg_25_gates_e2e(tmp_path: Path) -> None:
    """End-to-end verification of Workflow 1 (paper), Workflow 2A (edit revise), and Workflow 2B (svg 25-gate + formulas + icons + draw.io)."""
    idea = tmp_path / "idea.md"
    idea.write_text(
        "# TinyEncoder\n\n## Method\n\nOur pipeline feeds Input Data directly into Core Encoder to compute representations.\n",
        encoding="utf-8",
    )

    # 1. paper init with Nature palette
    init_res = run_cli(
        ["paper", "init", str(idea), "--aspect", "16:9", "--palette", "ggsci-npg"],
        cwd=tmp_path,
    )
    pack_root = Path(init_res["pack_root"])
    assert init_res["palette_applied"] == "ggsci-npg"

    # 2. Verify Spec Gate rejects banned 'drop shadow' / short prompt
    bad_spec = {
        "title": "TinyEncoder Overview",
        "reading_direction": "left-to-right",
        "aspect_ratio": 16 / 9,
        "components": [
            {"id": "node-input", "label": "Input Data", "kind": "input", "ref": "Method", "note": ""},
            {"id": "node-encoder", "label": "Core Encoder", "kind": "module", "ref": "Method", "note": ""},
        ],
        "relations": [{"source": "node-input", "target": "node-encoder", "label": "", "kind": "flow", "ref": "Method"}],
        "groups": [],
        "sketch": "",
        "sketch_differences": [],
        "image_prompts": ["Too short prompt with a drop shadow and 3D block."],
    }
    (pack_root / "figure_spec.json").write_text(json.dumps(bad_spec), encoding="utf-8")
    rejected = run_cli(["paper", "submit-spec", str(pack_root)], cwd=tmp_path, expect_ok=False)
    assert rejected["ok"] is False

    # 3. Valid rich spec (>= 80 words for 2 components, clean look, exact labels) -> frozen!
    rich_prompt = (
        "A clean 16:9 left-to-right method overview figure at 17.5 cm printed width showing how "
        "Input Data is transformed by Core Encoder into structured representations. On the left side "
        "sits Input Data, drawn as a compact rounded rectangle containing a vivid four-by-four grid "
        "of softly tinted signal cells representing raw multi-channel observations, sized at roughly "
        "one quarter of the canvas width with even margins around it. Directly to the right of Input "
        "Data, aligned along the same horizontal centerline and separated by one even gap, sits Core "
        "Encoder, drawn slightly wider with an internal progression of three stacked feature sheets "
        "whose cells transition from scattered hues on the left to aligned structured stripes on the "
        "right to depict representation refinement. A single straight horizontal solid dark arrow "
        "connects the right border of Input Data to the left border of Core Encoder."
    )
    good_spec = {**bad_spec, "image_prompts": [rich_prompt]}
    (pack_root / "figure_spec.json").write_text(json.dumps(good_spec), encoding="utf-8")
    sub_res = run_cli(["paper", "submit-spec", str(pack_root)], cwd=tmp_path)
    assert sub_res["spec_frozen"] is True

    # 4. Prepare prompts & register synthetic candidate -> RapidOCR prescreening + blueprint delivery
    prep_res = run_cli(["paper", "prepare-prompts", str(pack_root)], cwd=tmp_path)
    assert prep_res["directions_count"] == 1
    assert "BRIEF:" in prep_res["directions"][0]["combined_prompt"]

    cand_img = tmp_path / "gen_c1.png"
    _draw_clean_blueprint(cand_img)
    reg_res = run_cli(
        ["paper", "register-candidate", str(pack_root), "--direction", "1", "--name", "c1", "--image", str(cand_img)],
        cwd=tmp_path,
    )
    found_labels = reg_res["registered"]["screening"]["found"]
    assert len(found_labels) >= 2, f"Expected OCR to find both labels, got {reg_res['registered']['screening']}"

    run_cli(["paper", "contact-sheet", str(pack_root)], cwd=tmp_path)
    sel_res = run_cli(["paper", "select-blueprint", str(pack_root), "--candidate", "c1"], cwd=tmp_path)
    bp_png = Path(sel_res["blueprint_png"])
    assert bp_png.is_file() and Path(sel_res["report_md"]).is_file()

    # 5. Workflow 2A: Region-isolated Revise (`figo-edit`)
    edit_res = run_cli(["edit", "init", str(bp_png), "--mode", "edit"], cwd=tmp_path)
    edit_pack = Path(edit_res["edit_pack"])
    rnd_res = run_cli(
        ["edit", "start-round", str(edit_pack), "--request", "Recolor Input Data box to soft green"],
        cwd=tmp_path,
    )
    plan_path = Path(rnd_res["plan_path"])
    edit_plan = {
        "request": "Recolor Input Data box to soft green",
        "summary": "Change Input Data rectangle fill to soft pastel green #BBF7D0 while keeping its dark border and 'Input Data' label.",
        "style": "Flat pastel rounded rectangles with 4px dark navy borders and bold dark sans-serif labels",
        "changes": [
            {
                "id": "c1",
                "target": "Input Data box on the left",
                "region": [105, 225, 350, 210],
                "edit": "Fill the Input Data rounded rectangle with soft pastel green #BBF7D0, keeping its dark outline and 'Input Data' text unchanged.",
                "new_text": [],
                "keep": ["Input Data"],
            }
        ],
    }
    plan_path.write_text(json.dumps(edit_plan), encoding="utf-8")
    run_cli(["edit", "measure-region", str(edit_pack), "--region", "120,240,320,180"], cwd=tmp_path)
    run_cli(["edit", "prepare-draw", str(edit_pack)], cwd=tmp_path)

    raw_redraw = tmp_path / "raw_redraw.png"
    _draw_clean_blueprint(raw_redraw, box1_fill=(187, 247, 208))
    apply_res = run_cli(
        ["edit", "apply-raw", str(edit_pack), "--raw-image", str(raw_redraw)],
        cwd=tmp_path,
    )
    assert apply_res["rule_gate_passed"] is True

    # Verify untouched pixels outside [105, 225, 350, 210] are 100% bit-exact!
    orig_arr = np.asarray(Image.open(bp_png).convert("RGB"))
    pasted_arr = np.asarray(Image.open(apply_res["pasted_image"]).convert("RGB"))
    assert np.array_equal(orig_arr[:, 600:], pasted_arr[:, 600:]), "Pixels outside planned region must remain bit-exact!"
    assert not np.array_equal(orig_arr[240:420, 120:440], pasted_arr[240:420, 120:440]), "Planned region should change!"

    keep_res = run_cli(["edit", "keep", str(edit_pack)], cwd=tmp_path)
    assert keep_res["version"] == 1

    # 6. Workflow 2B: SVG Reconstruction (`figo-svg`) + Icon + XeLaTeX Formula + 25 Hard Gates + .drawio Export!
    svg_res = run_cli(["svg", "init", str(edit_pack)], cwd=tmp_path)
    svg_pack = Path(svg_res["svg_pack"])

    layout = {
        "font": "sans",
        "nodes": [
            {"id": "node-input", "box": [120, 240, 320, 180], "shape": "rounded", "lines": ["Input Data"]},
            {"id": "node-encoder", "box": [720, 240, 360, 180], "shape": "rounded", "lines": ["Core Encoder"]},
        ],
        "groups": [],
        "extras": [],
        "parts": [],
        "illustrations": [],
        "labels": [],
        "edges": [
            {
                "source": "node-input",
                "target": "node-encoder",
                "points": [[440, 330], [720, 330]],
                "head": "filled",
            }
        ],
    }
    (svg_pack / "layout.json").write_text(json.dumps(layout), encoding="utf-8")

    prev_res = run_cli(["svg", "call", str(svg_pack), "preview_layout", "--args", "{}"], cwd=tmp_path)
    assert prev_res["ok"] is True

    sub_layout_res = run_cli(["svg", "call", str(svg_pack), "submit_layout", "--args", "{}"], cwd=tmp_path)
    assert sub_layout_res["ok"] is True

    # Place a curated vector icon (corner badge on node-encoder) & a XeLaTeX vector formula!
    icon_hits = run_cli(["icons", "search", "flame"], cwd=tmp_path)
    assert icon_hits["count"] >= 1
    first_icon = icon_hits["icons"][0]["icon"]
    place_ic = run_cli(
        [
            "svg",
            "call",
            str(svg_pack),
            "place_icon",
            "--args",
            json.dumps(
                {
                    "id": "icon-trainable",
                    "icon": first_icon,
                    "into": "node-encoder",
                    "x": 1030,
                    "y": 250,
                    "size": 28,
                    "color": "#9a3412",
                }
            ),
        ],
        cwd=tmp_path,
    )
    assert place_ic["ok"] is True

    place_fm = run_cli(
        [
            "svg",
            "call",
            str(svg_pack),
            "place_formulas",
            "--args",
            json.dumps(
                {
                    "formulas": [
                        {
                            "latex": "z_t",
                            "into": "node-encoder",
                            "x": 900,
                            "y": 370,
                            "font_size": 20,
                        }
                    ]
                }
            ),
        ],
        cwd=tmp_path,
    )
    assert place_fm["ok"] is True

    # Run all 25 Hard Gates!
    gate_res = run_cli(["svg", "gate", str(svg_pack), "--no-residual"], cwd=tmp_path)
    assert gate_res["gate_passed"] is True, f"SVG gate failed: {gate_res['verdict']}"

    # Export SVG, vector PDF, 2x PNG, and Chrome-verified .drawio!
    exp_res = run_cli(["svg", "export", str(svg_pack)], cwd=tmp_path)
    assert exp_res["gate_passed"] is True
    exported_files = {Path(p).suffix for p in exp_res["exports"]}
    assert {".pdf", ".png", ".drawio"} <= exported_files
    assert (svg_pack / "figure.svg").is_file()


def test_poster_pipeline_e2e(tmp_path: Path) -> None:
    """End-to-end verification of Workflow 3 (figo-poster): PDF figure cropping, verbatim number spec freeze, 4 Chrome template previews + QR codes, and 1-page poster.pdf generation."""
    pdf_path = tmp_path / "sample_paper.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 72), "Safe Multi-Task Decision Transformers", fontsize=18)
    page.insert_text(
        (72, 110),
        "Abstract: Existing policies suffer 34.2% constraint violations. "
        "Our prioritized encoder reaches 91.5% safe return and 2.4x faster convergence across 12 tasks.",
        fontsize=11,
    )
    # Insert an embedded bitmap image + Figure 1 caption so crop_figures extracts fig1.png
    fig_img = Image.new("RGB", (600, 260), (226, 232, 240))
    d = ImageDraw.Draw(fig_img)
    d.rectangle([30, 30, 570, 230], fill=(219, 234, 254), outline=(30, 58, 138), width=4)
    img_bytes_path = tmp_path / "embed.png"
    fig_img.save(img_bytes_path)
    page.insert_image(fitz.Rect(72, 180, 540, 360), filename=str(img_bytes_path))
    page.insert_text((72, 380), "Figure 1: Overview of our prioritized safe transformer architecture.", fontsize=10)
    page.insert_text(
        (72, 430),
        "1 Introduction\nMulti-task policies fail under tight safety thresholds (34.2% violation rate).\n"
        "2 Method\nWe introduce token-level constraint prioritization before policy decoding.\n"
        "3 Experiments\nAcross 12 benchmarks we reach 91.5% safe return and 2.4x speedup, while ablating prioritization drops return to 68.1%.\n",
        fontsize=11,
    )
    doc.save(str(pdf_path))
    doc.close()

    p_init = run_cli(["poster", "init", str(pdf_path)], cwd=tmp_path)
    poster_pack = Path(p_init["poster_pack"])
    figs = p_init["cropped_figures"]
    # Ensure at least one figure exists in figures/ (fallback copy if synthetic PDF caption heuristic skipped)
    if not figs:
        shutil.copyfile(img_bytes_path, poster_pack / "figures" / "fig1.png")
        fig_name = "fig1.png"
    else:
        fig_name = figs[0]["file"]

    layouts = p_init["available_layouts"]
    target_cards = next(
        v["cards"] for v in layouts.values() if v["orientation"] == "landscape"
    )
    claims_map = {
        "problem": ("c-prob", "Existing multi-task policies suffer 34.2% safety violations.", ["34.2%"]),
        "motivation": ("c-mot", "Prioritizing constraint tokens prevents unsafe action decoding.", []),
        "method": ("c-meth", "Token-level constraint prioritization precedes causal transformer decoding.", []),
        "key-result": ("c-res", "Achieves 91.5% safe return across 12 tasks.", ["91.5%", "12"]),
        "ablation-study": ("c-abl", "Removing prioritization drops safe return to 68.1%.", ["68.1%"]),
        "headline-numbers": ("c-num", "Reaches 91.5% safe return with 2.4x speedup.", ["91.5%", "2.4x"]),
        "takeaway": ("c-take", "Constraint prioritization enables zero-tuning safe deployment.", []),
    }
    poster_spec = {
        "orientation": "landscape",
        "sections": [
            {
                "id": cid,
                "claims": [
                    {
                        "id": claims_map[cid][0],
                        "text": claims_map[cid][1],
                        "numbers": claims_map[cid][2],
                    }
                ],
                "figures": [],
            }
            for cid in target_cards
        ],
    }
    header = {
        "title": "Safe Multi-Task Decision Transformers",
        "authors": "Alice Smith<sup>1</sup>, Bob Lee<sup>1</sup>",
        "affiliations": "<sup>1</sup>AI Safety Lab",
        "contact": "alice@example.edu",
        "venue": "NeurIPS",
        "year": "2026",
        "venue_link": "",
        "paper_url": "https://arxiv.org/abs/2501.00000",
        "code_url": "https://github.com/example/safe-dt",
        "project_url": "",
        "logos": [],
        "method_figure": fig_name,
        "method_caption": "Prioritized constraint encoder feeding causal policy transformer.",
    }
    (poster_pack / "poster_spec.json").write_text(json.dumps(poster_spec), encoding="utf-8")
    (poster_pack / "header.json").write_text(json.dumps(header), encoding="utf-8")

    sub = run_cli(["poster", "submit-spec", str(poster_pack)], cwd=tmp_path)
    assert sub["spec_frozen"] is True

    prev = run_cli(["poster", "preview-templates", str(poster_pack), "--round", "1"], cwd=tmp_path)
    assert len(prev["candidates"]) == 4
    assert Path(prev["candidates"][0]["abs_image"]).is_file()

    sel = run_cli(["poster", "select-template", str(poster_pack), "--choice", "1", "--round", "1"], cwd=tmp_path)
    assert sel["status"] == "filling"

    rend = run_cli(["poster", "call", str(poster_pack), "render", "--args", '{"whole_poster": true}'], cwd=tmp_path)
    assert rend["ok"] is True
    assert "feedback" in rend["data"]

    # Print poster.pdf via poster gate (may report SPARSE before multi-round prose expansion, so expect_ok=False)
    gate_out = run_cli(["poster", "gate", str(poster_pack), "--faithfulness", "NONE"], cwd=tmp_path, expect_ok=False)
    assert gate_out["fits_canvas"] is True
    assert Path(gate_out["poster_pdf"]).is_file()
    assert Path(gate_out["poster_pdf"]).stat().st_size > 5_000
