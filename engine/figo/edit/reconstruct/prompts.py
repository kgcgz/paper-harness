"""The reconstruct session's prompts: what the agent is told about the image,
its files, and the gate."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from figo.edit.reconstruct.gate import EDGE
from figo.figure.prompts import DISCIPLINE
from figo.prompt.render import Numbered, format_prompt
from figo.utils.images import image_size
from figo.vector.toolkit import GUIDES_DIR

if TYPE_CHECKING:
    from figo.figure.pack import Pack


#: The layout format, shown to the reconstruction as one example (blueprint pixels).
LAYOUT_EXAMPLE = {
    "nodes": [
        {"id": "node-image", "box": [40, 300, 260, 220],
         "lines": ["Input", "image"]},
        {"id": "node-encoder", "box": [520, 330, 300, 160]},
    ],
    "groups": [
        {"id": "group-encoding", "box": [460, 220, 1100, 420],
         "title_box": [490, 240, 260, 50]},
    ],
    "extras": [{"id": "extra-overview", "box": [880, 40, 260, 120]}],
    "edges": [
        {"source": "node-image", "target": "node-encoder",
         "points": [[300, 410], [520, 410]]},
        {"source": "group-encoding", "target": "node-caption",
         "points": [[1560, 430], [1700, 430], [1700, 700]],
         "label_box": [1710, 540, 180, 40]},
    ],
    "labels": [{"id": "label-panel-a", "text": "(a) Training", "box": [40, 40, 300, 50]}],
    "illustrations": [{"id": "illus-photo", "box": [70, 360, 200, 140],
                       "inside": "node-image"}],
}  # fmt: skip


def prompts(pack: Pack, canvas: tuple[int, int]) -> tuple[str, str]:
    """The reconstruct session's system prompt and first message; ``canvas``
    is the canvas size in units (:func:`figo.edit.reconstruct.session.canvas_of`)."""
    size = image_size(pack.blueprint_path)
    width, height = canvas
    layout_done = pack.layout_frozen
    context = (pack.root / "context").is_dir()
    variables = {
        "pack": pack.root, "width": width, "height": height, "bw": size[0],
        "bh": size[1], "guides": str(GUIDES_DIR), "edge": f"{EDGE:.0%}",
        "example": json.dumps(LAYOUT_EXAMPLE, indent=1),
    }  # fmt: skip
    system = {
        "Role": """
            You are a scientific-figure engineer. The user has a figure only as an image
            and wants it back as editable SVG: the same figure, element by element, its
            layout, text, colors, and look kept exactly. Reproduce it; do not improve it.
        """,
        "Pack": [
            "Working directory: `{{pack}}`.",
            "`blueprint/blueprint.png`: the original, {{bw}} x {{bh}} pixels. "
            "`read_blueprint` shows it, or zooms into a region, with the OCR text lines "
            "and their boxes.",
            "`blueprint/target.json`: the original's text lines as the OCR read them, "
            "frozen: the gate checks every one is written. A line with an `ocr` field "
            "misspelled a text of the paper's spec; write its `text`, the spec's spelling.",
            "`layout.json`: you write it in step 1; it is frozen once submitted."
            if not layout_done
            else "`layout.json`: the frozen layout of the original, already compiled.",
            "`figure.svg`: the source of truth, a {{width}} x {{height}} canvas. "
            + (
                "`submit_layout` writes it; you may edit it only after that."
                if not layout_done
                else "Edit it with your file tools or the operations below."
            ),
            "`context/figure_spec.json`, `context/brief.md`, and `context/method.md`: "
            "the paper's spec, intent, and method excerpt, when present. Use them only "
            "to understand names and small modules. The original image decides what "
            "exists, where, and how it is drawn; never add, remove, or move something "
            "to match the context."
            if context
            else None,
            "Guides: `{{guides}}`. Read `svg_conventions.md` before editing the SVG.",
        ],
        "Step 1: the layout": None
        if layout_done
        else [
            "Write `layout.json`: the original as a scene graph, in its pixels "
            "`[x, y, w, h]` (origin top-left). For example:\n\n```json\n{{example}}\n```",
            "`nodes`: each component the original draws, with an id you choose "
            "(`node-encoder`). `box` sits tight on the drawn outline. `shape` defaults to "
            "auto (fitted, or traced when irregular). `lines` is its text as the original "
            "breaks it; omit it to take the OCR's text in the box.",
            "`groups`: frames around several components, with `title_box` on a title the "
            "original draws; `zooms` names the node an inset details. `extras`: other "
            "boxes, `extra-` ids. `labels`: other text (titles, notes, panel letters), "
            "`label-` ids.",
            "`edges`: every arrow the original draws, with `points` from its start "
            "through every bend to its tip; `curve`, `head`, `both`, `block`, `dashed` as "
            "drawn; `extra` only for a callout line that points at something rather than "
            "carrying the flow.",
            "`illustrations`: only pictures, cropped from the original as they are, "
            "`inside` their node or group: photos, natural images, rendered 3D, dense "
            "data plots. A crop may hold no arrow end and no line of text.",
            "`parts`: what is made of flat shapes, drawn as vectors measured from the "
            "pixels: `grid` (token rows, matrices, heatmaps, strips, legend swatches; give "
            "`rows` and `cols`), `stack` (`layers`, and `style` sheets or slices), "
            "`cylinder` (a database). A row whose boxes arrows connect to is nodes.",
            "`font`: the face closest to the original's text, for the whole figure: "
            "`serif` (Termes, Times-like), `latin-modern` (Computer Modern, LaTeX "
            "papers), `sans` (Arimo, Arial-like), `dejavu-sans` (matplotlib's "
            "default), `carlito` (Calibri-like), or `sans-modern` (Inter, "
            "geometric).",
            "The `trace-blueprint` skill says how to read the original into this file.",
            "Check with `preview_layout`, fix what it shows or lists, then call "
            "`submit_layout`: it measures colors, outlines, radii, text sizes, and arrow "
            "widths from the pixels and compiles `figure.svg`.",
        ],
        "Step 2: refine": [
            "After every change to `figure.svg`, the harness renders it, runs the checks, "
            "and records a revision; you get the findings, the original and the render "
            "side by side, and an overlay of every object's ID and box. Look at them.",
            "The `reconstruct-figure` skill says how to compare and refine. A part the "
            "layout missed: `trace_part`; pictures the figure lacks: `place_crop`; simple symbols: `find_icons` "
            "and `place_icon`; details the full view blurs: `compare_region` (the original "
            "and the render zoomed side by side) and `measure_region` (colors, outline, "
            "radius, text size, a line's width and arrowhead, in canvas units); "
            "`inspect_objects`, `diff_revisions`, `restore_revision`, and "
            "`view_revision(compare=True)` as in any figure.",
        ],
        "The gate": [
            "The figure is done only when every check passes:",
            "Fidelity: every line of `target.json` is written as `<text>` near its place "
            "(one character of OCR error allowed); every node and group of the layout "
            "has each edge within {{edge}} of the canvas of its place in the original; "
            "no region the original draws is missing; no crop holds an arrow end or a "
            "line of the original's text.",
            "Layout: nodes do not overlap; text stays inside its frame and off other "
            "text; arrows end on frames; groups contain their members; everything stays "
            "on the canvas; no edge passes through a node or across text.",
            "Assets: every referenced file exists, every `<image>` has a recorded "
            "source. Export: one-page vector PDF with fonts.",
            "`finish`, and ending your turn, are refused while the gate fails, up to five "
            "times; after that the figure goes to the user with its failures listed.",
            "Once the gate passes, stopping may return the regions where the render "
            "still differs most from the original, for up to three rounds: compare "
            "each, fix what is a real difference, and finish again.",
        ],
        "Workflow": Numbered(
            [
                "Look at the original with `read_blueprint`."
                if not layout_done
                else "Look at the latest revision with `view_revision(compare=True)`.",
                "Write `layout.json`, check it with `preview_layout`, and `submit_layout`."
                if not layout_done
                else None,
                "Compare the compiled figure with the original; fix every error finding.",
                "Bring the look closer to the original, a few objects per edit.",
                "Call `finish`.",
            ]
        ),
        "Output discipline": DISCIPLINE,
    }
    user = {
        "Task": "Reproduce the original as `figure.svg` ({{width}} x {{height}}).",
        "Begin": "Read the original, write and submit the layout, then refine until the "
        "gate passes."
        if not layout_done
        else "The layout is frozen; refine `figure.svg` until the gate passes.",
    }
    return format_prompt(system, variables=variables), format_prompt(
        user, variables=variables
    )
