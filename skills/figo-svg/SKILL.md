---
name: figo-svg
description: >-
  Reconstructs a scientific figure blueprint or bitmap image into an editable ph-*
  annotated vector SVG, PDF, 2x PNG, and verified .drawio diagram using PaperHarness
  (Figo): pixel-measured layout.json compilation, 25 browser geometry & fidelity hard
  gates, XeLaTeX vector math (place_formulas), 259 curated SVG icons, and 3 residual
  comparison rounds. Don't use for designing a new figure from a paper (use figo-paper)
  or making bitmap-only region edits (use figo-edit).
---

# PaperHarness Vector SVG / PDF / draw.io Reconstruction (`figo-svg`)

Rebuild a chosen `blueprint.png` (from `figo-paper`) or any standalone PNG/JPEG scientific figure into a crisp, editable **SVG, vector PDF, 2x PNG, and `.drawio`** behind PaperHarness's **25 deterministic browser hard gates**.

> **Tip for long reconstructions**: Because full vector reconstruction takes 10–25 iterative measurement/edit steps, you can either run it directly or delegate it to the `self` / `figo-svg-reconstructor` subagent so intermediate zoomed images don't clutter the main conversation!

Run commands via `<path/to/this/skill>/scripts/agy-figo` (`scripts/agy-figo` below). Read [references/trace-and-reconstruct.md](references/trace-and-reconstruct.md) and [references/svg-conventions.md](references/svg-conventions.md) before writing `layout.json` or editing `figure.svg`.

## Phase 1: Initialize Pack & Zoom-Survey into `layout.json`

1. **Initialize reconstruction pack** (extracts & SHA-256 freezes RapidOCR `blueprint/target.json`, auto-correcting unambiguous single-line typos when `context/figure_spec.json` exists):
   ```bash
   scripts/agy-figo svg init "<project_or_figure_pack_or_edit_pack_or_image.png>"
   ```
   Note the returned `svg_pack`, `blueprint_size_px`, `canvas_size_units` (`1200 x H`), and `target_lines`.

2. **Survey whole blueprint, then zoom region by region** (<= 1/4 width per zoom so frame borders, grids, and arrow tips are pixel-exact):
   ```bash
   scripts/agy-figo svg call "<svg_pack>" read_blueprint --args '{}'
   scripts/agy-figo svg call "<svg_pack>" read_blueprint --args '{"region": [0, 0, 500, 600]}'
   ```
   Open every `saved_images` PNG with `view_file`.

3. **Write `<svg_pack>/layout.json`** in blueprint pixel coordinates (`nodes`, `groups`, `extras`, `parts` [`grid`/`stack`/`cylinder`], `illustrations`, `labels`, `edges`, `font`) following [references/trace-and-reconstruct.md](references/trace-and-reconstruct.md).

4. **Preview & test-compile before freezing**:
   ```bash
   scripts/agy-figo svg call "<svg_pack>" preview_layout --args '{}'
   ```
   Inspect the saved overlay PNG with `view_file` and fix **every** layout problem or compile-time `node_overlap` / `group_containment` / crop-crossing arrow in `layout.json` now (once submitted, `layout.json` is SHA-256 frozen!).

5. **Freeze layout & compile initial `figure.svg`** (automatically pixel-measures fills, strokes, corner radii, cap-height font sizes, inpaints text out of crops, and runs browser text-fit):
   ```bash
   scripts/agy-figo svg call "<svg_pack>" submit_layout --args '{}'
   ```
   Inspect `latest_revision.images.compare.png` and `overlay.png` with `view_file`.

## Phase 2: Refine `figure.svg`, Clear All 25 Hard Gates & Place Formulas/Icons

Work in **small, bounded steps**, checking `compare.png` after edits:

- **Semantic tools via `svg call "<svg_pack>" <tool> --args '<JSON>'`**:
  - `draw_arrow`: `{"id": "edge-a-b", "from_id": "node-a", "to_id": "node-b", "points": [[x1,y1],[x2,y2]], "stroke": "#334155", "stroke_width": 2.0, "dashed": false}` (auto-snaps to frames!)
  - `set_attributes`: `{"id": "node-a", "attributes": {"fill": "#dbeafe"}}`
  - `trace_part`: Measure & insert a missed vector `grid`, `stack`, or `cylinder` from blueprint pixels.
  - `place_formulas`: Typeset all `$...$` math via XeLaTeX + `dvisvgm` in `#layer-text` (`{"formulas": [{"latex": "\\mathcal{L}_{CE}", "into": "node-loss", "x": 840, "y": 350, "font_size": 18}]}`).
  - `find_icons` & `place_icon`: Search the 259 curated SVGs (see [references/icon-concepts.md](references/icon-concepts.md)), inspect the contact sheet PNG, and place family-consistent vector icons (`{"id": "icon-flame", "icon": "tabler/flame", "into": "node-encoder", "x": 430, "y": 140, "size": 24, "color": "#c2410c"}`).
  - `place_crop`: Crop a photo/plot illustration (`{"id": "illus-scene", "region": [58,120,120,90], "into": "group-1", "x": 40, "y": 90, "width": 95, "height": 70, "clear_background": false}`).
  - **Isolated generated picture (Dual-Mode)**: If a photo-like object cannot be cropped cleanly:
    - Generate an isolated text-free object on a plain white background via Antigravity's `generate_image` tool, then place & record provenance via:
      ```bash
      scripts/agy-figo svg register-asset "<svg_pack>" --id asset-robot --image "<raw.png>" \
        --into node-input --x 50 --y 110 --width 80 --height 80 --prompt "isolated robot arm, flat style, white background"
      ```
  - `compare_region`, `diff_region`, `measure_region`: Zoom side-by-side (`{"region": [x,y,w,h]}` in canvas units) and read exact blueprint pixel metrics instead of guessing by eye.
- **Direct edits to `<svg_pack>/figure.svg`**: Keep all `ph-role`, `ph-from`/`ph-to`, `ph-owner`, and `<g id="layer-text">` conventions ([references/svg-conventions.md](references/svg-conventions.md); **never** use `<foreignObject>`, `<filter>`, or `<pattern>`). Immediately after editing `figure.svg`, record & check the revision:
  ```bash
  scripts/agy-figo svg capture "<svg_pack>"
  ```

## Phase 3: Hard Gate + 3 Residual Rounds + Multi-Format Export

1. **Run the full 25-check Hard Gate + Residual Region Critic**:
   ```bash
   scripts/agy-figo svg gate "<svg_pack>"
   ```
   - While `gate_passed` is `false`: fix every error in `verdict.findings` and re-run `svg gate`.
   - Once `gate_passed` is `true`, if `residual_critique` names up to 3 differing regions (up to 3 rounds), inspect each named region with `compare_region` + `measure_region`, fix genuine missing shapes/fills/lines (ignoring mere font-glyph outline noise), and re-run `svg gate` until `ready_to_finish: true`.

2. **Export SVG, Vector PDF, 2x PNG, and Chrome-Verified `.drawio`**:
   ```bash
   scripts/agy-figo svg export "<svg_pack>" --summary "Reconstructed editable SVG passing all 25 hard gates."
   ```
   Inspect `exports/figure.png`, report `fidelity` (`text_recall`, `position`, `crop_count`, `crop_share`, `residual_share`), and provide clickable file links to `exports/figure.svg`, `exports/figure.pdf`, `exports/figure.png`, `exports/figure.drawio`, and `report.md`.
