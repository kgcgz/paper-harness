---
name: figo-edit
description: >-
  Revises specific regions of an existing scientific figure or blueprint round by round
  using PaperHarness (Figo): pixel-grid zoom & color/stroke measurement, region-isolated
  plan validation, unmasked whole-image redraw, offset alignment, border color-drift
  compensation + 6px feathered paste-back (leaving untouched pixels bit-exact), and
  alignment/OCR/visual-judge gates. Don't use for creating a new figure from a paper
  (use figo-paper) or vectorizing an image into editable SVG/draw.io (use figo-svg).
---

# PaperHarness Region-Isolated Image Revision (`figo-edit`)

Modify targeted elements of an existing PNG/JPEG figure or blueprint **without altering a single pixel outside the planned regions**. Run commands via `<path/to/this/skill>/scripts/agy-figo` (`scripts/agy-figo` below).

## Step 1: Initialize Edit Pack & Start Round

```bash
scripts/agy-figo edit init "<image.png_or_edit_pack_or_project>" --mode edit
scripts/agy-figo edit start-round "<edit_pack>" --request "<user's change request>"
```

- Inspect the current version image (`current_image`) with `view_file` and review the returned `image_size` and `ocr_lines`.

## Step 2: Zoom, Measure & Clarify Ambiguities

Read [references/edit-plan-guide.md](references/edit-plan-guide.md) before writing `plan.json`.

1. Zoom and measure the target elements and neighbors:
   ```bash
   scripts/agy-figo edit view-region "<edit_pack>" --region X,Y,W,H
   scripts/agy-figo edit measure-region "<edit_pack>" --region X,Y,W,H
   ```
   Open the saved zoomed grid PNGs with `view_file` to verify tight pixel bounds (leave ~10–15px margin around elements so 6px feathering never clips rounded corners or new icons).
2. If the user's request is ambiguous (which element, which hue, icon placement), ask 1–2 concrete multiple-choice questions via `ask_question` with measured hex colors and sizes.

## Step 3: Write `plan.json`, Preview Regions & Prepare Unmasked Canvas

1. Write `<round_dir>/plan.json` (in English; one `c1, c2...` entry per changed element).
2. Preview numbered red region boxes on the figure and inspect `regions.png` with `view_file`:
   ```bash
   scripts/agy-figo edit preview-regions "<edit_pack>"
   ```
   Confirm with the user if the edit is non-trivial, then validate against the Plan Gate and generate the unmasked padded canvas + prompt:
   ```bash
   scripts/agy-figo edit prepare-draw "<edit_pack>"
   ```

## Step 4: Dual-Mode Unmasked Redraw & Feathered Paste-Back

PaperHarness **never** sends an opaque mask to the image model (masks blind the model to what is underneath, ruining recoloring/restyling). Instead, the model redraws the whole figure, and `paste_back` aligns it, compensates edge color drift, and feathers **only** `plan.regions` onto the original!

- **Mode A — Default Zero-Key Built-in Mode (`antigravity-generate-image`)**:
  1. Call Antigravity's built-in **`generate_image`** tool with:
     - `Prompt`: `prompt` from `prepare-draw`
     - `ImagePaths`: `[canvas_image]` from `prepare-draw`
     - `AspectRatio`: `builtin_aspect_ratio` from `prepare-draw`
     - `ImageName`: `figo_edit_round_raw`
  2. Run offset alignment, border-ring median color-drift compensation, 6px feathered paste-back, and rule gates (Shift <= 2% + RapidOCR text check):
     ```bash
     scripts/agy-figo edit apply-raw "<edit_pack>" --raw-image "<generated_raw.png>"
     ```

- **Mode B — External Edit API Mode (when `[[edit.models]]` or `GEMINI_API_KEY` / `OPENAI_API_KEY` is configured)**:
  ```bash
  scripts/agy-figo edit draw "<edit_pack>"
  ```

## Step 5: Visual Judge Check & Version Management

1. Open `before_marked_image`, `after_marked_image`, and `pasted_image` with `view_file`.
2. Evaluate every change `c1..cM` against `visual_judge_prompt`:
   - Did `rule_gate_passed` succeed (`rule_findings` empty)?
   - Was each change executed cleanly inside its red box without clipping borders, losing arrows, or breaking style?
3. If a check failed, either retry redraw (if shift jittered) or start a replanned round widening the tight region / sharpening the prompt.
4. Once verified, show `pasted_image` to the user and commit the new version (`versions/vN.png`):
   ```bash
   scripts/agy-figo edit keep "<edit_pack>"
   # Other version controls:
   # scripts/agy-figo edit discard "<edit_pack>"
   # scripts/agy-figo edit undo "<edit_pack>"
   ```
5. Ask if the user wants another edit round or wants to vectorize the final version into editable **SVG / PDF / `.drawio`** using **`figo-svg`**.
