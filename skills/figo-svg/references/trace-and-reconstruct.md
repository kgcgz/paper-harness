# Blueprint Tracing, `layout.json` Schema, Fidelity Gates & Vector Icons

## 1. Golden Rule of Reconstruction: Keep, Never "Improve"

The original image / blueprint is the **sole specification**. Success means a reader cannot tell the original bitmap and the vector render apart:

- **Positions & sizes**: Held to within **2% of canvas width/height per edge** (`original_position` error check). Never rearrange uneven rows or invent missing arrows.
- **Text recall**: Every line in frozen `blueprint/target.json` must have an SVG `<text>` writing it (`<= 1` character difference ignoring case/spaces) within **2% of canvas long side** (`text_recall` error check). Text trapped inside a bitmap crop **fails** `text_recall` and `crop_structure`! (Exception: when `target.json` carries `ocr` + corrected `text` from `figure_spec.json`, write the corrected `text`.)
- **Draw flat shapes; crop ONLY true pictures**:
  - Boxes, frames, arrows, callouts, labels → `nodes`, `groups`, `extras`, `edges`, `labels` in `layout.json`. Any box an arrow connects to MUST be a `node` or `extra`, never part of a crop!
  - Token strips, matrices, heatmaps, color bars, stacked feature-map sheets/slices, database cylinders → `parts` (`grid`, `stack`, `cylinder`) in `layout.json` (or `trace_part` later).
  - Simple symbols (snowflake, flame, gear, database, document, magnifier, robot, person, chip, PyTorch/brand logo, cell/molecule icon) → `find_icons` + `place_icon` (see Section 4 below).
  - **Crop (`illustrations` / `place_crop`) ONLY**: natural photos, 3D rendered scenes, or dense continuous plots/spectrograms—cropped tightly with **zero text and zero arrow tips inside**!

## 2. Exact `layout.json` Schema (Coordinates in Blueprint Pixels `[x, y, w, h]`)

Origin `(0, 0)` is top-left of `blueprint.png`, `y` grows downward.

```json
{
  "font": "serif",
  "groups": [
    {
      "id": "group-stage-1",
      "box": [32, 40, 520, 360],
      "shape": "auto",
      "title_box": [48, 52, 210, 32],
      "title": "Prompt Encoding",
      "zooms": null
    },
    {
      "id": "group-inset",
      "box": [590, 40, 570, 360],
      "shape": "auto",
      "title_box": [610, 52, 260, 32],
      "title": "Prioritized Attention",
      "zooms": "node-encoder"
    }
  ],
  "nodes": [
    {
      "id": "node-encoder",
      "box": [240, 150, 220, 110],
      "shape": "auto",
      "lines": ["Prioritized", "Encoder"]
    }
  ],
  "extras": [
    {
      "id": "extra-badge",
      "box": [60, 310, 140, 54],
      "shape": "auto",
      "lines": ["Frozen"]
    }
  ],
  "parts": [
    {
      "id": "part-tokens",
      "kind": "grid",
      "box": [70, 175, 130, 36],
      "inside": "group-stage-1",
      "rows": 1,
      "cols": 5
    },
    {
      "id": "part-fmaps",
      "kind": "stack",
      "box": [630, 150, 110, 120],
      "inside": "group-inset",
      "layers": 4,
      "style": "sheets"
    }
  ],
  "illustrations": [
    {
      "id": "illus-robot",
      "box": [58, 120, 120, 90],
      "inside": "group-stage-1"
    }
  ],
  "labels": [
    {
      "id": "label-loss",
      "text": "L_total",
      "box": [840, 345, 90, 28]
    }
  ],
  "edges": [
    {
      "source": "node-input",
      "target": "node-encoder",
      "points": [[180, 205], [240, 205]],
      "curve": false,
      "head": "filled",
      "both": false,
      "block": false,
      "dashed": null,
      "extra": false,
      "label_box": null
    },
    {
      "source": "node-encoder",
      "target": "group-inset",
      "points": [[460, 150], [590, 40]],
      "head": "none",
      "dashed": true,
      "extra": true
    }
  ]
}
```

- `shape`: `"auto"` (default; fits rect/rounded/ellipse/diamond or traces outline), `"rect"`, `"rounded"`, `"ellipse"`, `"circle"`, `"diamond"`, `"traced"`, `"none"` (frameless component).
- `font`: `"serif"` (TeX Gyre Termes, default), `"latin-modern"`, `"sans"` (Arimo), `"dejavu-sans"`, `"carlito"`, `"sans-modern"` (Inter).
- `parts`:
  - `kind: "grid"` requires `rows` and `cols` (split rows separated by `...` into two grids);
  - `kind: "stack"` requires `layers` and `style` (`"sheets"` for flat offset sheets, `"slices"` for angled 3D slices);
  - `kind: "cylinder"` needs only `box` and optional `inside`.
- Zoom-in inset callout lines: `edges` entries with `"head": "none", "dashed": true, "extra": true`, while the inset `group` sets `"zooms": "node-..."`.

## 3. Resolving the 25 Hard Gate Findings

| Gate Finding | Remedy |
| --- | --- |
| `text_overflow` | Wrap `<text>` into multi-line `<tspan x="..." dy="1.2em">` lines, or slightly widen frame within 2% tolerance before shrinking font size. |
| `text_collision` / `edge_label_overlap` | Nudge label `x`/`y` clear of neighboring text and lines in `#layer-text`. |
| `node_overlap` / `group_containment` | Fix boxes in `layout.json` during `preview_layout` before freezing! |
| `edge_anchors` | Use `draw_arrow` (auto-snaps start/end onto frame boundaries and builds proportional `#ph-arrow` marker). |
| `edge_crosses_node` / `edge_crosses_text` / `edge_crosses_image` | Re-route arrow around obstacles with orthogonal elbow points (`draw_arrow` `points`). |
| `text_recall` | Add missing `<text ph-owner="...">` in `<g id="layer-text">` at the `target.json` coordinates and measured font size. |
| `original_position` | Move/resize drifted node/group back within 2% of its frozen `layout.json` box. |
| `crop_structure` | A crop contains text or arrow tips! Replace flat boxes inside it with `nodes`/`parts`, write text in `#layer-text`, and tighten the crop strictly around the photo/plot. |
| `original_regions` / `blueprint_regions` | Inspect `[x, y, w, h]` with `compare_region` + `diff_region` + `measure_region`: place missing illustration via `place_crop`, missing symbol via `place_icon`, or missing shape/arrow. |

## 4. Placing Vector Icons (`find_icons` + `place_icon`)

1. Search using 1–3 words from [icon-concepts.md](icon-concepts.md): `svg call "<svg_pack>" find_icons --args '{"query": "snowflake"}'`.
2. View the saved numbered contact sheet PNG with `view_file`—pick by **visual appearance**, keeping **one consistent icon family** across the figure:
   - Outlined drawings → `tabler` or `lucide`
   - Solid silhouettes → `mdi`
   - Colored flat illustrations → `fluent-emoji-flat` or `icon-park`
   - Tech/brand marks → `simple-icons` (monochrome) or `logos` (full color)
   - Biology/chemistry/lab → `bioicons` or `healthicons`
3. Size & color:
   - `recolor: true` → pass `color` matching the node's dark outline or text ink (never an off-palette hue); `recolor: false` → omit `color`.
   - Inside a node: `40–60%` of node's shorter side; beside a label: `1.2–1.5×` font size; corner marker (snowflake/flame): top-right corner overlapping frame border by 25% of icon size.
   - Element `id` must start with `icon-` (e.g. `icon-frozen-enc`); calling `place_icon` with the same `id` moves/replaces it cleanly.
