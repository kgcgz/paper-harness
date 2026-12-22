"""Command-line interface (`agy-figo`) for Antigravity PaperHarness."""

from __future__ import annotations

import argparse
import json
from typing import Any

from agy_figo.assets_ops import (
    icons_search,
    pack_action,
    pack_list,
    pack_status,
    palette_apply,
    palette_list,
    palette_show,
    run_doctor,
    run_figo_cli_passthrough,
    serve_web,
)
from agy_figo.edit_ops import (
    edit_apply_raw,
    edit_discard,
    edit_draw_api,
    edit_init,
    edit_keep,
    edit_prepare_draw,
    edit_region_tool,
    edit_start_round,
    edit_status,
    edit_undo,
)
from agy_figo.paper_ops import (
    paper_contact_sheet,
    paper_crop_figure,
    paper_generate_candidates,
    paper_init,
    paper_outline,
    paper_prepare_prompts,
    paper_read,
    paper_register_candidate,
    paper_research,
    paper_select_blueprint,
    paper_style_action,
    paper_submit_spec,
)
from agy_figo.poster_ops import (
    poster_call_tool,
    poster_gate_and_print,
    poster_init,
    poster_outline,
    poster_preview_templates,
    poster_read,
    poster_select_template,
    poster_style_action,
    poster_submit_spec,
)
from agy_figo.runtime import emit_output
from agy_figo.svg_ops import (
    svg_call_tool,
    svg_capture,
    svg_export,
    svg_gate,
    svg_init,
    svg_list_tools,
    svg_register_asset,
)


def _parse_float_box(raw: str) -> list[float]:
    parts = [float(x.strip()) for x in raw.split(",") if x.strip()]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError(f"Expected 4 comma-separated numbers X,Y,W,H; got {raw!r}")
    return parts


def _parse_json_args(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("--args must be a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agy-figo",
        description="Antigravity dual-mode scientific illustration harness (PaperHarness / Figo).",
    )
    sub = parser.add_subparsers(dest="group", required=True)

    # 1. doctor
    sub.add_parser("doctor", help="Check Python extras, browser, TeX math, icons, palettes, and image mode")

    # 2. paper (/figo-paper)
    p_paper = sub.add_parser("paper", help="Paper/idea -> frozen FigureSpec -> blueprint candidates & OCR screening")
    ps_paper = p_paper.add_subparsers(dest="action", required=True)

    p_init = ps_paper.add_parser("init", help="Create a paper project & figure pack (arXiv, PDF, LaTeX, idea.md, or existing project)")
    p_init.add_argument("source", help="arXiv ID/URL, PDF path, LaTeX path, idea.md, or project root")
    p_init.add_argument("--figure", help="Figure name when adding another figure to an existing project")
    p_init.add_argument("--aspect", help="Canvas aspect ratio, e.g. 16:9, 21:9, 4:3, or float")
    p_init.add_argument("--width-cm", type=float, default=17.5)
    p_init.add_argument("--style", default="", help="One-line custom style note")
    p_init.add_argument("--style-preset", help="Built-in preset from styles.toml (clean-pastel, mono-accent, etc.)")
    p_init.add_argument("--palette", help="Apply one of the 22 bundled palettes (e.g. ggsci-npg, okabe-ito, studio-pastel)")
    p_init.add_argument("--sketch", help="Preliminary user sketch PNG/JPG")
    p_init.add_argument("--sketch-figure", help="Paper figure to use as sketch, e.g. 'Fig. 2'")
    p_init.add_argument("--spec", dest="spec_file", help="Pre-written figure_spec.json to freeze immediately")
    p_init.add_argument("--mask", help="Mask out region of PDF before extraction: PAGE:L,T,R,B")
    p_init.add_argument("--ref", dest="references", action="append", default=[], help="Style reference image/PDF (repeatable)")
    p_init.add_argument("--font", help="Formula font set (tex-gyre-termes, latin-modern, liberation-sans, etc.)")
    p_init.add_argument("--copy-to", help="Target deliverable path (.pdf, .png, .svg, .drawio)")
    p_init.add_argument("--pack", dest="pack_dir", help="Custom pack output directory")

    p_out = ps_paper.add_parser("outline", help="Show extracted paper sections, pages, and figures")
    p_out.add_argument("pack")

    p_read = ps_paper.add_parser("read", help="Read a paper section (or full paper.md)")
    p_read.add_argument("pack")
    p_read.add_argument("--section", help="Section id from `paper outline`")

    p_crop = ps_paper.add_parser("crop-figure", help="Crop a figure from a PDF page into input/sketch.png")
    p_crop.add_argument("pack")
    p_crop.add_argument("--page", type=int, required=True)
    p_crop.add_argument("--box", type=_parse_float_box, required=True, help="L,T,R,B in 0..1 page fractions")
    p_crop.add_argument("--figure", required=True, help="Label, e.g. 'Fig. 2'")

    p_res = ps_paper.add_parser("research", help="Search OpenAlex/web or fetch a URL into notes/web/")
    p_res.add_argument("pack")
    p_res.add_argument("--query")
    p_res.add_argument("--fetch-url")

    p_sub = ps_paper.add_parser("submit-spec", help="Validate figure_spec.json against all SpecTools rules and freeze by SHA-256")
    p_sub.add_argument("pack")
    p_sub.add_argument("--spec-file", help="Optional path to figure_spec.json to copy into pack")
    p_sub.add_argument("--brief-file", help="Optional path to brief.md to copy into notes/brief.md")

    p_sty = ps_paper.add_parser("style", help="Manage style references and exemplar library induction")
    p_sty.add_argument("pack")
    p_sty.add_argument(
        "style_action",
        choices=("add-ref", "find-exemplars", "view-exemplar", "compare-exemplars", "induce-style", "pick-reference"),
    )
    p_sty.add_argument("--ref", dest="ref_files", action="append", default=[])
    p_sty.add_argument("--query", default="")
    p_sty.add_argument("--topic")
    p_sty.add_argument("--structure")
    p_sty.add_argument("--id", dest="exemplar_id", default="")
    p_sty.add_argument("--ids", nargs="*", default=[])
    p_sty.add_argument("--sets-file")
    p_sty.add_argument("--direction", type=int, default=1)
    p_sty.add_argument("--reference")

    p_prep = ps_paper.add_parser("prepare-prompts", help="Compose layered direction prompts & reference paths for built-in generate_image")
    p_prep.add_argument("pack")

    p_reg = ps_paper.add_parser("register-candidate", help="Register a generated candidate image and run RapidOCR screening")
    p_reg.add_argument("pack")
    p_reg.add_argument("--image", required=True, help="Path to generated PNG/JPG")
    p_reg.add_argument("--direction", type=int, default=1, help="1-indexed layout direction")
    p_reg.add_argument("--name", help="Candidate name (e.g. c1, c1-e1)")
    p_reg.add_argument("--model", default="antigravity-generate-image")
    p_reg.add_argument("--parent", help="Parent candidate name if this is an edit/redraw")
    p_reg.add_argument("--feedback", help="Feedback text if this is an edited candidate")

    p_gen = ps_paper.add_parser("generate-candidates", help="Draw all candidates via configured external image API + RapidOCR")
    p_gen.add_argument("pack")

    p_sheet = ps_paper.add_parser("contact-sheet", help="Render ranked side-by-side contact sheet of all candidates")
    p_sheet.add_argument("pack")

    p_sel = ps_paper.add_parser("select-blueprint", help="Pick winning candidate as blueprint.png and write report.md")
    p_sel.add_argument("pack")
    p_sel.add_argument("--candidate", help="Candidate name (e.g. c2); omit to pick top-ranked OCR candidate")

    # 3. edit (/figo-edit Revise)
    p_edit = sub.add_parser("edit", help="Region-planned image editing with feathered paste-back & 3-layer gate")
    ps_edit = p_edit.add_subparsers(dest="action", required=True)

    e_init = ps_edit.add_parser("init", help="Create or open an EditPack from an image, figure pack, or project")
    e_init.add_argument("source")
    e_init.add_argument("--mode", choices=("edit", "svg", "both"), default="edit")
    e_init.add_argument("--pack", dest="pack_dir")

    e_stat = ps_edit.add_parser("status", help="Inspect versions and rounds of an EditPack")
    e_stat.add_argument("pack")

    e_rnd = ps_edit.add_parser("start-round", help="Start a new edit round with RapidOCR on latest version")
    e_rnd.add_argument("pack")
    e_rnd.add_argument("--request", required=True)

    for rtool in ("view-region", "measure-region", "diff-region", "preview-regions"):
        et = ps_edit.add_parser(rtool, help=f"Run PlanTools {rtool}")
        et.add_argument("pack")
        if rtool != "preview-regions":
            et.add_argument("--region", type=_parse_float_box, required=True, help="X,Y,W,H in image pixels")
        et.add_argument("--round", dest="round_num", type=int)
        et.add_argument("--plan-file")

    e_prep = ps_edit.add_parser("prepare-draw", help="Validate plan.json and prepare unmasked padded canvas + prompt")
    e_prep.add_argument("pack")
    e_prep.add_argument("--round", dest="round_num", type=int)
    e_prep.add_argument("--plan-file")
    e_prep.add_argument("--api-canvas", choices=("gemini", "openai"), default="gemini")

    e_raw = ps_edit.add_parser("apply-raw", help="Align raw redraw, feather-paste planned regions, and run shift + OCR gates")
    e_raw.add_argument("pack")
    e_raw.add_argument("--raw-image", required=True)
    e_raw.add_argument("--round", dest="round_num", type=int)
    e_raw.add_argument("--api-canvas", choices=("gemini", "openai"), default="gemini")
    e_raw.add_argument("--model", default="antigravity-generate-image")

    e_draw = ps_edit.add_parser("draw", help="Run configured external edit API + paste-back + rule gates")
    e_draw.add_argument("pack")
    e_draw.add_argument("--round", dest="round_num", type=int)

    e_keep = ps_edit.add_parser("keep", help="Promote round's pasted image to next version vN.png")
    e_keep.add_argument("pack")
    e_keep.add_argument("--round", dest="round_num", type=int)
    e_keep.add_argument("--attempt", type=int)

    e_disc = ps_edit.add_parser("discard", help="Discard round without changing version")
    e_disc.add_argument("pack")
    e_disc.add_argument("--round", dest="round_num", type=int)

    e_undo = ps_edit.add_parser("undo", help="Revert latest kept edit version")
    e_undo.add_argument("pack")

    # 4. svg (/figo-edit Reconstruct)
    p_svg = sub.add_parser("svg", help="Reconstruct blueprint/image into editable vector SVG, PDF, PNG, and draw.io behind 25 hard gates")
    ps_svg = p_svg.add_subparsers(dest="action", required=True)

    s_init = ps_svg.add_parser("init", help="Create/open SVG reconstruction pack with frozen OCR target.json")
    s_init.add_argument("source", help="Paper project, figure pack, edit pack, svg pack, or PNG/JPG image")

    s_tools = ps_svg.add_parser("tools", help="List all 22 FigureToolkit tools and JSON schemas")
    s_tools.add_argument("pack")

    s_call = ps_svg.add_parser("call", help="Invoke any FigureToolkit tool (read_blueprint, preview_layout, submit_layout, place_formulas, place_icon, etc.)")
    s_call.add_argument("pack")
    s_call.add_argument("tool_name")
    s_call.add_argument("--args", help="JSON object of tool arguments")
    s_call.add_argument("--args-file", help="Path to JSON file of tool arguments")

    s_cap = ps_svg.add_parser("capture", help="Render, measure, check, and record revision after editing figure.svg")
    s_cap.add_argument("pack")

    s_ast = ps_svg.add_parser("register-asset", help="Dual-mode transparent asset placement with RapidOCR zero-text check & provenance")
    s_ast.add_argument("pack")
    s_ast.add_argument("--id", dest="asset_id", required=True, help="asset-<lowercase-words>")
    s_ast.add_argument("--image", required=True, help="Path to isolated generated PNG/JPG")
    s_ast.add_argument("--into", required=True, help="Parent SVG element id, e.g. node-encoder")
    s_ast.add_argument("--x", type=float, required=True)
    s_ast.add_argument("--y", type=float, required=True)
    s_ast.add_argument("--width", type=float, required=True)
    s_ast.add_argument("--height", type=float, required=True)
    s_ast.add_argument("--prompt", default="")
    s_ast.add_argument("--no-clear-bg", action="store_true")
    s_ast.add_argument("--allow-text", action="store_true")

    s_gate = ps_svg.add_parser("gate", help="Run all 25 scene/fidelity/provenance/PDF checks + residual region comparison")
    s_gate.add_argument("pack")
    s_gate.add_argument("--no-residual", action="store_true")

    s_exp = ps_svg.add_parser("export", help="Deliver SVG, PDF, 2x PNG, and verified .drawio + report.md")
    s_exp.add_argument("pack")
    s_exp.add_argument("--summary", default="Reconstructed editable SVG in Antigravity.")

    # 5. poster (/figo-poster)
    p_pos = sub.add_parser("poster", help="Paper PDF -> 7-card frozen PosterSpec -> 4 measured HTML templates -> Hard Gate -> poster.pdf")
    ps_pos = p_pos.add_subparsers(dest="action", required=True)

    po_init = ps_pos.add_parser("init", help="Create PosterPack from PDF, arXiv ID, LaTeX, or paper project")
    po_init.add_argument("source")

    po_out = ps_pos.add_parser("outline", help="Show extracted paper outline and cropped PDF figures")
    po_out.add_argument("pack")

    po_rd = ps_pos.add_parser("read", help="Read a paper section or full paper.md")
    po_rd.add_argument("pack")
    po_rd.add_argument("--section")

    po_sub = ps_pos.add_parser("submit-spec", help="Validate and freeze poster_spec.json and header.json")
    po_sub.add_argument("pack")
    po_sub.add_argument("--spec-file")
    po_sub.add_argument("--header-file")
    po_sub.add_argument("--brief-file")

    po_sty = ps_pos.add_parser("style", help="Search/induce conference poster styles when library/poster/ is available")
    po_sty.add_argument("pack")
    po_sty.add_argument(
        "style_action",
        choices=("find-posters", "view-poster", "compare-posters", "induce-style", "pick-reference"),
    )
    po_sty.add_argument("--query", default="")
    po_sty.add_argument("--layout")
    po_sty.add_argument("--id", dest="poster_id", default="")
    po_sty.add_argument("--ids", nargs="*", default=[])
    po_sty.add_argument("--sets-file")
    po_sty.add_argument("--direction-layout", default="")
    po_sty.add_argument("--reference")

    po_prev = ps_pos.add_parser("preview-templates", help="Render 4 candidate templates in Chrome & measure word capacities")
    po_prev.add_argument("pack")
    po_prev.add_argument("--round", dest="round_index", type=int, default=1)

    po_sel = ps_pos.add_parser("select-template", help="Pick template 1..4, freeze template.html + word ranges, and seed cards/*.html")
    po_sel.add_argument("pack")
    po_sel.add_argument("--choice", type=int, default=1)
    po_sel.add_argument("--round", dest="round_index", type=int, default=1)

    po_call = ps_pos.add_parser("call", help="Invoke PosterToolkit tool (`render`, `set_lever`, `view`, `restore_revision`)")
    po_call.add_argument("pack")
    po_call.add_argument("tool_name", choices=("render", "set_lever", "view", "restore_revision"))
    po_call.add_argument("--args")

    po_gate = ps_pos.add_parser("gate", help="Run full Poster Hard Gate, record optional faithfulness review, and print poster.pdf")
    po_gate.add_argument("pack")
    po_gate.add_argument("--faithfulness", help="Faithfulness review output ('NONE' or '- card: ...' lines)")

    # 6. palette
    p_pal = sub.add_parser("palette", help="Browse and apply 22 scientific, journal, accessible, and pastel color palettes")
    ps_pal = p_pal.add_subparsers(dest="action", required=True)
    ps_pal.add_parser("list")
    pal_s = ps_pal.add_parser("show")
    pal_s.add_argument("name")
    pal_a = ps_pal.add_parser("apply")
    pal_a.add_argument("name")

    # 7. icons
    p_ico = sub.add_parser("icons", help="Search 259 curated SVG icons or build/curate upstream icon catalogs")
    ps_ico = p_ico.add_subparsers(dest="action", required=True)
    ic_s = ps_ico.add_parser("search")
    ic_s.add_argument("query", nargs="+")
    ic_s.add_argument("--catalog", action="store_true")
    ic_s.add_argument("--sheet", help="Output PNG path for numbered contact sheet")
    ps_ico.add_parser("build")
    ps_ico.add_parser("curate")

    # 8. library
    p_lib = sub.add_parser("library", help="Manage exemplar figure & poster libraries (pull 1.2GB dataset, list, add, label, analyze)")
    p_lib.add_argument("rest", nargs=argparse.REMAINDER)

    # 9. pack
    p_pk = sub.add_parser("pack", help="List, inspect, check, view, export, decide, favorite, or archive packs")
    ps_pk = p_pk.add_subparsers(dest="action", required=True)
    ps_pk.add_parser("list")
    pk_st = ps_pk.add_parser("status")
    pk_st.add_argument("pack")
    for act in ("check", "view", "export", "archive"):
        pa = ps_pk.add_parser(act)
        pa.add_argument("pack")
    pk_dec = ps_pk.add_parser("decide")
    pk_dec.add_argument("pack")
    pk_dec.add_argument("choice", choices=("accept", "reject"))
    pk_dec.add_argument("--note", default="")
    pk_dec.add_argument("--copy-to")
    pk_fav = ps_pk.add_parser("favorite")
    pk_fav.add_argument("pack")
    pk_fav.add_argument("candidate", nargs="?")

    # 10. web
    p_web = sub.add_parser("web", help="Start Figo browser workbench to inspect packs, timelines, candidates, and reports")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=3090)

    return parser


def dispatch(ns: argparse.Namespace) -> dict[str, Any]:
    g = ns.group
    if g == "doctor":
        return run_doctor()

    if g == "paper":
        a = ns.action
        if a == "init":
            return paper_init(
                ns.source,
                figure=ns.figure,
                aspect=ns.aspect,
                width_cm=ns.width_cm,
                style=ns.style,
                style_preset=ns.style_preset,
                palette=ns.palette,
                sketch=ns.sketch,
                sketch_figure=ns.sketch_figure,
                spec_file=ns.spec_file,
                mask=ns.mask,
                references=ns.references,
                font=ns.font,
                copy_to=ns.copy_to,
                pack_dir=ns.pack_dir,
            )
        if a == "outline":
            return paper_outline(ns.pack)
        if a == "read":
            return paper_read(ns.pack, ns.section)
        if a == "crop-figure":
            return paper_crop_figure(ns.pack, page=ns.page, box=ns.box, figure=ns.figure)
        if a == "research":
            return paper_research(ns.pack, query=ns.query, fetch_url=ns.fetch_url)
        if a == "submit-spec":
            return paper_submit_spec(ns.pack, spec_file=ns.spec_file, brief_file=ns.brief_file)
        if a == "style":
            return paper_style_action(
                ns.pack,
                ns.style_action,
                query=ns.query,
                topic=ns.topic,
                structure=ns.structure,
                exemplar_id=ns.exemplar_id,
                ids=ns.ids,
                sets_file=ns.sets_file,
                direction=ns.direction,
                reference=ns.reference,
                ref_files=ns.ref_files,
            )
        if a == "prepare-prompts":
            return paper_prepare_prompts(ns.pack)
        if a == "register-candidate":
            return paper_register_candidate(
                ns.pack,
                image_path=ns.image,
                direction=ns.direction,
                name=ns.name,
                model_name=ns.model,
                parent=ns.parent,
                feedback=ns.feedback,
            )
        if a == "generate-candidates":
            return paper_generate_candidates(ns.pack)
        if a == "contact-sheet":
            return paper_contact_sheet(ns.pack)
        if a == "select-blueprint":
            return paper_select_blueprint(ns.pack, candidate_name=ns.candidate)

    if g == "edit":
        a = ns.action
        if a == "init":
            return edit_init(ns.source, mode=ns.mode, pack_dir=ns.pack_dir)
        if a == "status":
            return edit_status(ns.pack)
        if a == "start-round":
            return edit_start_round(ns.pack, request=ns.request)
        if a in ("view-region", "measure-region", "diff-region", "preview-regions"):
            return edit_region_tool(
                ns.pack,
                a,
                region=getattr(ns, "region", None),
                round_num=ns.round_num,
                plan_file=ns.plan_file,
            )
        if a == "prepare-draw":
            return edit_prepare_draw(
                ns.pack,
                round_num=ns.round_num,
                plan_file=ns.plan_file,
                api_canvas=ns.api_canvas,
            )
        if a == "apply-raw":
            return edit_apply_raw(
                ns.pack,
                raw_image_path=ns.raw_image,
                round_num=ns.round_num,
                api_canvas=ns.api_canvas,
                model_name=ns.model,
            )
        if a == "draw":
            return edit_draw_api(ns.pack, round_num=ns.round_num)
        if a == "keep":
            return edit_keep(ns.pack, round_num=ns.round_num, attempt=ns.attempt)
        if a == "discard":
            return edit_discard(ns.pack, round_num=ns.round_num)
        if a == "undo":
            return edit_undo(ns.pack)

    if g == "svg":
        a = ns.action
        if a == "init":
            return svg_init(ns.source)
        if a == "tools":
            return svg_list_tools(ns.pack)
        if a == "call":
            args_dict = (
                json.loads(open(ns.args_file, encoding="utf-8").read())
                if ns.args_file
                else _parse_json_args(ns.args)
            )
            return svg_call_tool(ns.pack, ns.tool_name, arguments=args_dict)
        if a == "capture":
            return svg_capture(ns.pack)
        if a == "register-asset":
            return svg_register_asset(
                ns.pack,
                asset_id=ns.asset_id,
                image_path=ns.image,
                into=ns.into,
                x=ns.x,
                y=ns.y,
                width=ns.width,
                height=ns.height,
                prompt=ns.prompt,
                clear_bg=not ns.no_clear_bg,
                allow_text=ns.allow_text,
            )
        if a == "gate":
            return svg_gate(ns.pack, run_residual=not ns.no_residual)
        if a == "export":
            return svg_export(ns.pack, summary=ns.summary)

    if g == "poster":
        a = ns.action
        if a == "init":
            return poster_init(ns.source)
        if a == "outline":
            return poster_outline(ns.pack)
        if a == "read":
            return poster_read(ns.pack, ns.section)
        if a == "submit-spec":
            return poster_submit_spec(
                ns.pack,
                spec_file=ns.spec_file,
                header_file=ns.header_file,
                brief_file=ns.brief_file,
            )
        if a == "style":
            return poster_style_action(
                ns.pack,
                ns.style_action,
                query=ns.query,
                layout=ns.layout,
                poster_id=ns.poster_id,
                ids=ns.ids,
                sets_file=ns.sets_file,
                direction_layout=ns.direction_layout,
                reference=ns.reference,
            )
        if a == "preview-templates":
            return poster_preview_templates(ns.pack, round_index=ns.round_index)
        if a == "select-template":
            return poster_select_template(ns.pack, choice=ns.choice, round_index=ns.round_index)
        if a == "call":
            return poster_call_tool(ns.pack, ns.tool_name, arguments=_parse_json_args(ns.args))
        if a == "gate":
            return poster_gate_and_print(ns.pack, faithfulness_answer=ns.faithfulness)

    if g == "palette":
        if ns.action == "list":
            return palette_list()
        if ns.action == "show":
            return palette_show(ns.name)
        if ns.action == "apply":
            return palette_apply(ns.name)

    if g == "icons":
        if ns.action == "search":
            return icons_search(" ".join(ns.query), catalog=ns.catalog, sheet_out=ns.sheet)
        return run_figo_cli_passthrough(["icons", ns.action])

    if g == "library":
        rest = [r for r in ns.rest if r != "--"]
        if not rest:
            rest = ["list"]
        return run_figo_cli_passthrough(["library", *rest])

    if g == "pack":
        if ns.action == "list":
            return pack_list()
        if ns.action == "status":
            return pack_status(ns.pack)
        return pack_action(
            ns.action,
            ns.pack,
            choice=getattr(ns, "choice", "accept"),
            note=getattr(ns, "note", ""),
            copy_to=getattr(ns, "copy_to", None),
            candidate=getattr(ns, "candidate", None),
        )

    raise ValueError(f"Unhandled command group {g!r}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    ns = parser.parse_args(argv)
    if ns.group == "web":
        serve_web(host=ns.host, port=ns.port)
        return 0
    try:
        payload = dispatch(ns)
        emit_output(payload, as_json=True)
        return 0 if payload.get("ok", True) else 1
    except Exception as exc:
        emit_output({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, as_json=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
