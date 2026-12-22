"""Workflow 3 (/figo-poster): paper poster extraction, frozen 7-card spec, poster style induction, 4 browser-measured templates, PosterToolkit fill loop, Hard Gate, and PDF print."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from figo.canvas.render import open_renderer
from figo.library.posters import PosterLibrary
from figo.poster import templates
from figo.poster.brief.toolkit import BriefToolkit
from figo.poster.fill.review import PROMPT as FAITHFULNESS_PROMPT
from figo.poster.fill.review import cards_text, unsupported
from figo.poster.fill.toolkit import PosterToolkit
from figo.poster.pack import PosterPack
from figo.poster.pipeline import (
    _aspect,
    _preview,
    create_pack as create_poster_pack,
    first_fragments,
    print_page,
    progress as poster_progress,
    summary as poster_summary,
)
from figo.poster.spec import load_header, load_spec, placeholders
from figo.poster import limits
from figo.sources.paper import PaperTools
from figo.utils.io import read_json, write_json_atomic

from agy_figo.runtime import ensure_home, save_tool_result


def resolve_poster_pack(target: str | Path) -> PosterPack:
    """Open an existing PosterPack."""
    ensure_home()
    p = Path(target).expanduser().resolve()
    return PosterPack.open(p)


def poster_init(source: str) -> dict[str, Any]:
    """Create a PosterPack from a PDF, arXiv ID, LaTeX project, or Figo paper project, cropping all PDF figures."""
    ensure_home()
    pack = create_poster_pack(source)
    paper = pack.paper()
    figs = read_json(pack.figures / "index.json") if (pack.figures / "index.json").is_file() else []
    return {
        "ok": True,
        "poster_pack": str(pack.root),
        "status": pack.status,
        "title": paper.title,
        "sections": [
            {"id": s.id, "title": s.title, "chars": len(s.text)}
            for s in paper.sections
        ],
        "cropped_figures": figs,
        "available_layouts": {
            name: {"orientation": orient, "cards": list(templates.cards(name))}
            for name, orient in templates.LAYOUTS.items()
        },
    }


def poster_outline(pack_target: str) -> dict[str, Any]:
    """Return paper outline and available cropped figures in `figures/`."""
    pack = resolve_poster_pack(pack_target)
    pt = PaperTools(pack.paper())
    figs = read_json(pack.figures / "index.json") if (pack.figures / "index.json").is_file() else []
    return {
        "ok": True,
        "poster_pack": str(pack.root),
        "outline": pt.paper_outline().data,
        "figures": figs,
    }


def poster_read(pack_target: str, section: str | None = None) -> dict[str, Any]:
    """Read a paper section or full paper.md in a PosterPack."""
    pack = resolve_poster_pack(pack_target)
    if section:
        res = PaperTools(pack.paper()).read_paper(section)
        return {"ok": not res.is_error, "data": res.data}
    md_path = pack.extracted_dir / "paper.md"
    return {"ok": True, "paper_markdown": md_path.read_text(encoding="utf-8")}


def poster_submit_spec(
    pack_target: str,
    *,
    spec_file: str | None = None,
    header_file: str | None = None,
    brief_file: str | None = None,
) -> dict[str, Any]:
    """Validate poster_spec.json and header.json against BriefToolkit's verbatim-number & layout rules and freeze both by SHA-256."""
    pack = resolve_poster_pack(pack_target)
    if brief_file:
        src_b = Path(brief_file).expanduser().resolve()
        if src_b != pack.summary_path.resolve():
            pack.notes_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_b, pack.summary_path)
    if spec_file:
        src_s = Path(spec_file).expanduser().resolve()
        if src_s != pack.spec_path.resolve():
            shutil.copyfile(src_s, pack.spec_path)
    if header_file:
        src_h = Path(header_file).expanduser().resolve()
        if src_h != pack.header_path.resolve():
            shutil.copyfile(src_h, pack.header_path)

    bt = BriefToolkit(pack, pack.paper(), asker=None)
    res = bt.submit_spec()
    out = save_tool_result(res, pack.root / "sessions" / "tool_outputs", "poster_submit_spec")
    out["spec_frozen"] = pack.spec_frozen
    out["status"] = pack.status
    return out


def poster_style_action(
    pack_target: str,
    action: str,
    *,
    query: str = "",
    layout: str | None = None,
    poster_id: str = "",
    ids: list[str] | None = None,
    sets_file: str | None = None,
    direction_layout: str = "",
    reference: str | None = None,
) -> dict[str, Any]:
    """Optional conference-poster library search & style induction when `library/poster/` is populated."""
    ensure_home()
    pack = resolve_poster_pack(pack_target)
    lib = PosterLibrary.default()
    from figo.poster.style.contract import directions
    from figo.poster.style.toolkit import StyleToolkit

    spec = load_spec(pack.spec_path)
    offered = directions(lib, spec.orientation or "portrait")
    if not offered:
        return {
            "ok": True,
            "library_empty": True,
            "note": "Poster library is empty (`agy-figo library pull` downloads it); proceed directly to `poster preview-templates`.",
        }

    st = StyleToolkit(pack, lib, offered)
    out_dir = pack.root / "sessions" / "tool_outputs"

    if action == "find-posters":
        return save_tool_result(
            st.execute_tool("find_posters", {"query": query, **({"layout": layout} if layout else {})}),
            out_dir,
            "find_posters",
        )
    if action == "view-poster":
        return save_tool_result(
            st.execute_tool("view_poster", {"id": poster_id}),
            out_dir,
            f"poster_{poster_id}",
        )
    if action == "compare-posters":
        return save_tool_result(
            st.execute_tool("compare_posters", {"ids": ids or []}),
            out_dir,
            "compare_posters",
        )
    if action == "induce-style":
        if not sets_file:
            raise ValueError("--sets-file JSON is required")
        raw = read_json(Path(sets_file).expanduser().resolve())
        sets_list = raw["sets"] if isinstance(raw, dict) and "sets" in raw else raw
        return save_tool_result(
            st.execute_tool("induce_style", {"sets": sets_list}),
            out_dir,
            "poster_induce_style",
        )
    if action == "pick-reference":
        records = read_json(pack.style_path)
        for rec in records:
            if not direction_layout or rec.get("layout") == direction_layout:
                rec["reference"] = None if reference in (None, "", "none", "None") else reference
        write_json_atomic(pack.style_path, records)
        return {"ok": True, "style_records": records}
    raise ValueError(f"Unknown poster style action {action!r}")


def poster_preview_templates(
    pack_target: str, *, round_index: int = 1
) -> dict[str, Any]:
    """Render 4 candidate HTML/CSS poster templates in Chrome, generate QR codes, and measure exact [min_words, max_words] per card."""
    pack = resolve_poster_pack(pack_target)
    if not pack.spec_frozen:
        raise ValueError("Submit and freeze poster_spec.json & header.json first (`poster submit-spec`).")
    spec = load_spec(pack.spec_path)
    header = load_header(pack.header_path)
    assert spec.orientation is not None

    qr = {
        field: pack.write_qr(field.removesuffix("_url"), link)
        for field in ("paper_url", "code_url")
        if (link := getattr(header, field))
    }
    values = placeholders(header, qr)
    fragments = first_fragments(spec)
    wide = _aspect(pack.figures / header.method_figure) >= limits.WIDE_METHOD_ASPECT

    from figo.poster.style.contract import load_style
    from figo.poster.style.parts import preferences

    prefer = preferences(load_style(pack))
    options = templates.candidates(
        spec.orientation,
        {s.id for s in spec.sections},
        wide_method=wide,
        logos=bool(header.logos),
        seed=round_index,
        prefer=prefer,
    )
    with open_renderer() as renderer:
        shown = [
            _preview(pack, renderer, parts, values, fragments, round_index, i)
            for i, parts in enumerate(options, 1)
        ]
    write_json_atomic(pack.previews_dir / f"{round_index}" / "previews.json", shown)
    fits = [i + 1 for i, c in enumerate(shown) if not c["tight"]]
    rec = fits[0] if fits else 1
    for item in shown:
        item["abs_image"] = str(pack.root / item["image"])

    return {
        "ok": True,
        "poster_pack": str(pack.root),
        "round": round_index,
        "recommended_choice": rec,
        "candidates": shown,
    }


def poster_select_template(
    pack_target: str, *, choice: int = 1, round_index: int = 1
) -> dict[str, Any]:
    """Select one of the 4 rendered template previews (1..4), freeze template.html + per-card word capacities, and seed cards/*.html."""
    pack = resolve_poster_pack(pack_target)
    previews_file = pack.previews_dir / f"{round_index}" / "previews.json"
    if not previews_file.is_file():
        poster_preview_templates(pack_target, round_index=round_index)
    shown = read_json(previews_file)
    if not 1 <= choice <= len(shown):
        raise ValueError(f"choice must be 1..{len(shown)}, got {choice}")

    chosen = shown[choice - 1]
    spec = load_spec(pack.spec_path)
    header = load_header(pack.header_path)
    qr = {
        field: pack.write_qr(field.removesuffix("_url"), link)
        for field in ("paper_url", "code_url")
        if (link := getattr(header, field))
    }
    values = placeholders(header, qr)
    fragments = first_fragments(spec)
    words = {card: tuple(r) for card, r in chosen["words"].items()}
    parts = templates.Parts(**chosen["parts"])
    pack.lay_out(
        parts.page(),
        values,
        words,  # type: ignore[arg-type]
        fragments,
        {**chosen["parts"], "round": round_index, "preview": chosen["image"]},
    )
    return {
        "ok": True,
        "status": pack.status,
        "chosen_template": chosen["label"],
        "parts": chosen["parts"],
        "card_word_ranges": chosen["words"],
        "cards_dir": str(pack.cards_dir),
        "card_files": sorted(str(p) for p in pack.cards_dir.glob("*.html")),
    }


def poster_call_tool(
    pack_target: str,
    tool_name: str,
    *,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a PosterToolkit tool (`render`, `set_lever`, `view`, `restore_revision`)."""
    pack = resolve_poster_pack(pack_target)
    out_dir = pack.root / "sessions" / "tool_outputs"
    with open_renderer() as renderer:
        tk = PosterToolkit(pack, renderer)
        if tool_name == "view" and tk.latest is None:
            tk.render(whole_poster=False)
        res = tk.execute_tool(tool_name, arguments or {})
        payload = save_tool_result(res, out_dir, f"poster_{tool_name}")
        if tk.latest is not None:
            rev_png = pack.revision(tk.latest.index) / "poster.png"
            if rev_png.is_file():
                payload["latest_poster_png"] = str(rev_png)
    return payload


def poster_gate_and_print(
    pack_target: str,
    *,
    faithfulness_answer: str | None = None,
) -> dict[str, Any]:
    """Measure all cards against the Poster Hard Gate, record optional faithfulness check, and print poster.pdf."""
    pack = resolve_poster_pack(pack_target)
    out_dir = pack.root / "sessions" / "tool_outputs"
    with open_renderer() as renderer:
        tk = PosterToolkit(pack, renderer)
        render_res = tk.render(whole_poster=True)
        saved_render = save_tool_result(render_res, out_dir, "poster_gate_render")
        verdict = tk.final_verdict()

        unsupported_items: list[str] = []
        if faithfulness_answer is not None:
            unsupported_items = unsupported(faithfulness_answer)
            rounds = pack.faithfulness()
            rounds.append(
                {
                    "state": pack.state(pack.fragments()),
                    "unsupported": unsupported_items,
                }
            )
            pack.save_faithfulness(rounds)

        pdf = print_page(pack, renderer)
        passed = bool(verdict.passed and pdf.fits_canvas() and not unsupported_items)
        findings_msgs = [f["message"] for f in verdict.findings]
        if not pdf.fits_canvas():
            findings_msgs.append("printed poster.pdf does not fit single declared @page canvas")
        for u in unsupported_items:
            findings_msgs.append(f"faithfulness: {u}")

        pack.update(
            fill={
                "passed": passed,
                "rounds": tk.rounds,
                "findings": findings_msgs[:10],
                "pdf": str(pack.pdf),
                "fits_canvas": pdf.fits_canvas(),
            }
        )

    cards_plain = cards_text(pack.fragments())
    return {
        "ok": passed,
        "gate_passed": passed,
        "status": pack.status,
        "rounds": len(pack.history()),
        "verdict": verdict.to_dict(limit=30),
        "fits_canvas": pdf.fits_canvas(),
        "poster_pdf": str(pack.pdf) if pack.pdf.is_file() else None,
        "preview_images": saved_render.get("saved_images", []),
        "unsupported_statements": unsupported_items,
        "faithfulness_check_prompt": FAITHFULNESS_PROMPT,
        "cards_plain_text": cards_plain,
        "progress": poster_progress(pack),
        "summary": poster_summary(pack, pack.status),
    }
