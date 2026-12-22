"""Zero-extra-dependency JSON-RPC 2.0 Stdio MCP Server for PaperHarness (Figo)."""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any

from agy_figo import __version__
from agy_figo.assets_ops import (
    icons_search,
    pack_list,
    pack_status,
    palette_apply,
    palette_list,
    palette_show,
    run_doctor,
)
from agy_figo.edit_ops import (
    edit_apply_raw,
    edit_discard,
    edit_init,
    edit_keep,
    edit_prepare_draw,
    edit_region_tool,
    edit_start_round,
    edit_undo,
)
from agy_figo.paper_ops import (
    paper_contact_sheet,
    paper_init,
    paper_outline,
    paper_prepare_prompts,
    paper_read,
    paper_register_candidate,
    paper_select_blueprint,
    paper_submit_spec,
)
from agy_figo.poster_ops import (
    poster_call_tool,
    poster_gate_and_print,
    poster_init,
    poster_preview_templates,
    poster_select_template,
    poster_submit_spec,
)
from agy_figo.svg_ops import (
    svg_call_tool,
    svg_capture,
    svg_export,
    svg_gate,
    svg_init,
    svg_register_asset,
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "figo_doctor",
        "description": "Verify PaperHarness runtime prerequisites (Playwright browser, OCR, PyMuPDF, LaTeX/TeX math, 259 icons, 22 palettes, and dual-mode image setup).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "figo_paper_init",
        "description": "Initialize a paper figure project/pack from an arXiv ID/URL, PDF, LaTeX folder, or idea.md.",
        "inputSchema": {
            "type": "object",
            "required": ["source"],
            "properties": {
                "source": {"type": "string", "description": "arXiv ID/URL, PDF path, LaTeX project, idea.md, or existing project root"},
                "figure": {"type": "string", "description": "Figure name if adding a second figure to an existing project"},
                "aspect": {"type": "string", "description": "Aspect ratio such as '16:9', '21:9', '4:3'"},
                "style_preset": {"type": "string", "description": "Built-in style preset (clean-pastel, mono-accent, bold-blocks, soft-cards, line-art, iconic, warm-earth, cool-tech)"},
                "palette": {"type": "string", "description": "One of the 22 bundled palettes (e.g. ggsci-npg, ggsci-aaas, okabe-ito, studio-pastel, xiaohongshu-pastel)"},
                "sketch": {"type": "string", "description": "Optional user sketch image path"},
                "references": {"type": "array", "items": {"type": "string"}, "description": "Optional style reference image paths"},
            },
        },
    },
    {
        "name": "figo_paper_read",
        "description": "Read outline or a specific section of an extracted paper figure pack.",
        "inputSchema": {
            "type": "object",
            "required": ["pack"],
            "properties": {
                "pack": {"type": "string"},
                "section": {"type": "string", "description": "Section ID; omit to return the paper outline"},
            },
        },
    },
    {
        "name": "figo_paper_submit_spec",
        "description": "Validate figure_spec.json against Figo's SpecTools rules (>=40 words/component, no 3D/shadow/glow, no unquoted non-spec labels, TeX check) and freeze by SHA-256.",
        "inputSchema": {
            "type": "object",
            "required": ["pack"],
            "properties": {
                "pack": {"type": "string"},
                "spec_file": {"type": "string"},
                "brief_file": {"type": "string"},
            },
        },
    },
    {
        "name": "figo_paper_prepare_prompts",
        "description": "Compose layered system + user prompts, aspect ratios, and reference image paths for each layout direction so Antigravity can call generate_image.",
        "inputSchema": {
            "type": "object",
            "required": ["pack"],
            "properties": {"pack": {"type": "string"}},
        },
    },
    {
        "name": "figo_paper_register_candidate",
        "description": "Register a generated candidate image into blueprint/candidates/, run RapidOCR label screening against the frozen spec, and rank all candidates.",
        "inputSchema": {
            "type": "object",
            "required": ["pack", "image_path"],
            "properties": {
                "pack": {"type": "string"},
                "image_path": {"type": "string"},
                "direction": {"type": "integer", "default": 1},
                "name": {"type": "string"},
                "parent": {"type": "string"},
                "feedback": {"type": "string"},
            },
        },
    },
    {
        "name": "figo_paper_select_blueprint",
        "description": "Select the winning candidate (or top-ranked OCR pick) as blueprint.png and write report.md.",
        "inputSchema": {
            "type": "object",
            "required": ["pack"],
            "properties": {
                "pack": {"type": "string"},
                "candidate_name": {"type": "string"},
            },
        },
    },
    {
        "name": "figo_edit_revise",
        "description": "Drive region-isolated image revision (`init`, `start-round`, `view-region`, `measure-region`, `preview-regions`, `prepare-draw`, `apply-raw`, `keep`, `discard`, `undo`).",
        "inputSchema": {
            "type": "object",
            "required": ["action", "target"],
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "init",
                        "start-round",
                        "view-region",
                        "measure-region",
                        "diff-region",
                        "preview-regions",
                        "prepare-draw",
                        "apply-raw",
                        "keep",
                        "discard",
                        "undo",
                    ],
                },
                "target": {"type": "string", "description": "Image path or EditPack path"},
                "request": {"type": "string"},
                "region": {"type": "array", "items": {"type": "number"}},
                "plan_file": {"type": "string"},
                "raw_image_path": {"type": "string"},
                "round_num": {"type": "integer"},
            },
        },
    },
    {
        "name": "figo_svg_init",
        "description": "Initialize an SVG reconstruction pack with frozen RapidOCR target.json from a project, figure pack, edit pack, or PNG/JPG image.",
        "inputSchema": {
            "type": "object",
            "required": ["source"],
            "properties": {"source": {"type": "string"}},
        },
    },
    {
        "name": "figo_svg_tool",
        "description": "Invoke any of Figo's 22 FigureToolkit tools (`read_blueprint`, `preview_layout`, `submit_layout`, `trace_part`, `measure_region`, `compare_region`, `diff_region`, `set_attributes`, `draw_arrow`, `place_formulas`, `find_icons`, `place_icon`, `place_crop`, `render`, `inspect_objects`, etc.) or `capture` / `register_asset`.",
        "inputSchema": {
            "type": "object",
            "required": ["pack", "tool_name"],
            "properties": {
                "pack": {"type": "string"},
                "tool_name": {"type": "string"},
                "arguments": {"type": "object"},
            },
        },
    },
    {
        "name": "figo_svg_gate_and_export",
        "description": "Run all 25 SVG geometry/fidelity/provenance/PDF hard gate checks + 3-round residual critic (`mode='gate'`), or export final SVG, PDF, PNG, and verified .drawio (`mode='export'`).",
        "inputSchema": {
            "type": "object",
            "required": ["pack"],
            "properties": {
                "pack": {"type": "string"},
                "mode": {"type": "string", "enum": ["gate", "export"], "default": "gate"},
                "summary": {"type": "string"},
            },
        },
    },
    {
        "name": "figo_poster",
        "description": "Drive academic conference poster generation (`init`, `submit-spec`, `preview-templates`, `select-template`, `render`, `set_lever`, `view`, `gate`).",
        "inputSchema": {
            "type": "object",
            "required": ["action", "target"],
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "init",
                        "submit-spec",
                        "preview-templates",
                        "select-template",
                        "render",
                        "set_lever",
                        "view",
                        "gate",
                    ],
                },
                "target": {"type": "string", "description": "Paper PDF/arXiv/project for init, else PosterPack path"},
                "choice": {"type": "integer"},
                "round_index": {"type": "integer"},
                "arguments": {"type": "object"},
                "faithfulness": {"type": "string"},
            },
        },
    },
    {
        "name": "figo_palette_and_icons",
        "description": "List/show/apply any of the 22 scientific palettes, or search the 259 curated SVG scientific icons.",
        "inputSchema": {
            "type": "object",
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["palette-list", "palette-show", "palette-apply", "icons-search", "pack-list", "pack-status"]},
                "name": {"type": "string"},
                "query": {"type": "string"},
                "sheet_out": {"type": "string"},
            },
        },
    },
]


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "figo_doctor":
        return run_doctor()
    if name == "figo_paper_init":
        return paper_init(
            args["source"],
            figure=args.get("figure"),
            aspect=args.get("aspect"),
            style_preset=args.get("style_preset"),
            palette=args.get("palette"),
            sketch=args.get("sketch"),
            references=args.get("references"),
        )
    if name == "figo_paper_read":
        if args.get("section"):
            return paper_read(args["pack"], args["section"])
        return paper_outline(args["pack"])
    if name == "figo_paper_submit_spec":
        return paper_submit_spec(
            args["pack"],
            spec_file=args.get("spec_file"),
            brief_file=args.get("brief_file"),
        )
    if name == "figo_paper_prepare_prompts":
        return paper_prepare_prompts(args["pack"])
    if name == "figo_paper_register_candidate":
        res = paper_register_candidate(
            args["pack"],
            image_path=args["image_path"],
            direction=int(args.get("direction", 1)),
            name=args.get("name"),
            parent=args.get("parent"),
            feedback=args.get("feedback"),
        )
        paper_contact_sheet(args["pack"])
        return res
    if name == "figo_paper_select_blueprint":
        return paper_select_blueprint(args["pack"], candidate_name=args.get("candidate_name"))
    if name == "figo_edit_revise":
        act = args["action"]
        tgt = args["target"]
        if act == "init":
            return edit_init(tgt)
        if act == "start-round":
            return edit_start_round(tgt, request=args["request"])
        if act in ("view-region", "measure-region", "diff-region", "preview-regions"):
            return edit_region_tool(
                tgt,
                act,
                region=args.get("region"),
                round_num=args.get("round_num"),
                plan_file=args.get("plan_file"),
            )
        if act == "prepare-draw":
            return edit_prepare_draw(tgt, round_num=args.get("round_num"), plan_file=args.get("plan_file"))
        if act == "apply-raw":
            return edit_apply_raw(tgt, raw_image_path=args["raw_image_path"], round_num=args.get("round_num"))
        if act == "keep":
            return edit_keep(tgt, round_num=args.get("round_num"))
        if act == "discard":
            return edit_discard(tgt, round_num=args.get("round_num"))
        if act == "undo":
            return edit_undo(tgt)
    if name == "figo_svg_init":
        return svg_init(args["source"])
    if name == "figo_svg_tool":
        tname = args["tool_name"]
        targs = args.get("arguments") or {}
        if tname == "capture":
            return svg_capture(args["pack"])
        if tname == "register_asset":
            return svg_register_asset(
                args["pack"],
                asset_id=targs["id"],
                image_path=targs["image_path"],
                into=targs["into"],
                x=float(targs["x"]),
                y=float(targs["y"]),
                width=float(targs["width"]),
                height=float(targs["height"]),
                prompt=targs.get("prompt", ""),
            )
        return svg_call_tool(args["pack"], tname, arguments=targs)
    if name == "figo_svg_gate_and_export":
        if args.get("mode") == "export":
            return svg_export(args["pack"], summary=args.get("summary") or "Exported via MCP.")
        return svg_gate(args["pack"])
    if name == "figo_poster":
        act = args["action"]
        tgt = args["target"]
        if act == "init":
            return poster_init(tgt)
        if act == "submit-spec":
            return poster_submit_spec(tgt)
        if act == "preview-templates":
            return poster_preview_templates(tgt, round_index=int(args.get("round_index", 1)))
        if act == "select-template":
            return poster_select_template(tgt, choice=int(args.get("choice", 1)), round_index=int(args.get("round_index", 1)))
        if act in ("render", "set_lever", "view"):
            return poster_call_tool(tgt, act, arguments=args.get("arguments"))
        if act == "gate":
            return poster_gate_and_print(tgt, faithfulness_answer=args.get("faithfulness"))
    if name == "figo_palette_and_icons":
        act = args["action"]
        if act == "palette-list":
            return palette_list()
        if act == "palette-show":
            return palette_show(args["name"])
        if act == "palette-apply":
            return palette_apply(args["name"])
        if act == "icons-search":
            return icons_search(args.get("query", ""), sheet_out=args.get("sheet_out"))
        if act == "pack-list":
            return pack_list()
        if act == "pack-status":
            return pack_status(args["name"])
    raise ValueError(f"Unknown MCP tool {name!r}")


def _send(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def main() -> int:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = req.get("method", "")
        msg_id = req.get("id")
        params = req.get("params") or {}

        # Notifications have no id
        if msg_id is None:
            continue

        try:
            if method == "initialize":
                proto = params.get("protocolVersion") or "2024-11-05"
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "result": {
                            "protocolVersion": proto,
                            "capabilities": {"tools": {}},
                            "serverInfo": {
                                "name": "paper-harness",
                                "version": __version__,
                            },
                        },
                    }
                )
            elif method == "ping":
                _send({"jsonrpc": "2.0", "id": msg_id, "result": {}})
            elif method == "tools/list":
                _send({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})
            elif method == "tools/call":
                tool_name = params.get("name", "")
                tool_args = params.get("arguments") or {}
                try:
                    outcome = _call_tool(tool_name, tool_args)
                    is_err = not outcome.get("ok", True)
                    _send(
                        {
                            "jsonrpc": "2.0",
                            "id": msg_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": json.dumps(outcome, ensure_ascii=False, indent=2, default=str),
                                    }
                                ],
                                "isError": is_err,
                            },
                        }
                    )
                except Exception as tool_exc:
                    _send(
                        {
                            "jsonrpc": "2.0",
                            "id": msg_id,
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": json.dumps(
                                            {
                                                "ok": False,
                                                "error": f"{type(tool_exc).__name__}: {tool_exc}",
                                                "traceback": traceback.format_exc(limit=5),
                                            },
                                            ensure_ascii=False,
                                        ),
                                    }
                                ],
                                "isError": True,
                            },
                        }
                    )
            else:
                _send(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    }
                )
        except Exception as exc:
            _send(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32603, "message": str(exc)},
                }
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
