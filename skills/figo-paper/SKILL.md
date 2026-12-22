---
name: figo-paper
description: >-
  Designs publication-grade scientific method figure blueprints from an arXiv ID, PDF,
  LaTeX project, or research idea using PaperHarness (Figo): multi-round intent interview,
  SHA-256 frozen FigureSpec, journal palettes/exemplar styles, dual-mode candidate image
  generation, and RapidOCR label screening. Don't use for editing regions of an existing
  image (use figo-edit), converting a figure image to editable SVG/draw.io (use figo-svg),
  or making conference posters (use figo-poster).
---

# PaperHarness Method Figure Blueprint Workflow (`figo-paper`)

Turn a paper (arXiv ID/URL, PDF, LaTeX project) or `idea.md` into a verified, publication-quality **method figure blueprint** (`blueprint/blueprint.png` + `report.md`). Once the user picks a blueprint, hand off to `figo-svg` for editable SVG/PDF/draw.io reconstruction or `figo-edit` for local region revisions.

Run all harness commands through `<path/to/this/skill>/scripts/agy-figo` (written below as `scripts/agy-figo`). Talk with the user in their language; write `brief.md`, `figure_spec.json`, and all image prompts in **English**.

## Step 1: Initialize Project & Extract Paper

```bash
scripts/agy-figo paper init "<arXiv_ID_or_PDF_or_LaTeX_or_idea.md>" \
  [--aspect 16:9] [--palette ggsci-npg] [--style-preset clean-pastel] \
  [--sketch sketch.png] [--sketch-figure "Fig. 2"] [--mask 3:0.05,0.1,0.95,0.45] \
  [--ref style_ref.png]
```

- Inspect the returned `pack_root`, `sections`, `pages_dir`, `extracted_figures`, and `image_mode`.
- Read the method sections (`scripts/agy-figo paper read "<pack>" --section <id>`) and inspect any relevant page/figure images with `view_file`.
- If `--sketch-figure` was requested, crop it from the page image with `scripts/agy-figo paper crop-figure "<pack>" --page <P> --box L,T,R,B --figure "Fig. 2"`.

## Step 2: Prior-Work Visual Research & Intent Interview

Read [references/intent-and-brief.md](references/intent-and-brief.md) before asking questions.

1. **Look up prior visual motifs**: Run `scripts/agy-figo paper research "<pack>" --query "<baseline or task>"` (or web search) to see how top-venue baselines depict similar modules and data; log sources in `<pack>/notes/sources.md`.
2. **Interview the user in concise rounds** using `ask_question` (recommended option first with `(Recommended)`):
   - Core 5-second message & novel contribution vs background;
   - `Must show` components/equations vs `Supporting` details left to the caption;
   - Aspect ratio (`16:9` or `21:9` for wide single-flow pipelines; `3:2` or `4:3` for stacked/multi-band architectures; `1:1` for compact loops);
   - Style preference (one of the 22 palettes such as `ggsci-npg`, `ggsci-aaas`, `okabe-ito`, `studio-pastel`, `xiaohongshu-pastel`, one of the 8 `--style-preset` options, or a reference image).
3. **Write `<pack>/notes/brief.md`** (`## Message`, `## Shows`, `## Composition`, `## Assumptions`, `## Drawing`, `## Constraints`) and confirm any key assumptions with the user.

## Step 3: Write & Freeze `figure_spec.json`

Read [references/image-prompt-guide.md](references/image-prompt-guide.md) and [references/layouts-and-styles.md](references/layouts-and-styles.md) in full before writing `<pack>/figure_spec.json`.

```json
{
  "title": "Overview of MethodName",
  "reading_direction": "left-to-right",
  "aspect_ratio": 1.7778,
  "components": [
    {
      "id": "node-input",
      "label": "RGB-D Observation",
      "kind": "input",
      "ref": "Sec. 3.1",
      "note": "Photo-like robot workspace thumbnail"
    },
    {
      "id": "node-encoder",
      "label": "Prioritized Encoder",
      "kind": "module",
      "ref": "Sec. 3.2",
      "note": "Main contribution; opened in dashed callout inset"
    }
  ],
  "relations": [
    {
      "source": "node-input",
      "target": "node-encoder",
      "label": "",
      "kind": "flow",
      "ref": "Sec. 3.2"
    }
  ],
  "groups": [
    {
      "id": "group-inset",
      "label": "Constraint Prioritization",
      "ref": "Sec. 3.2"
    }
  ],
  "sketch": "",
  "sketch_differences": [],
  "image_prompts": [
    "700-800 word vivid prompt for Direction 1 (e.g. pipeline-with-inset)...",
    "700-800 word vivid prompt for Direction 2 (e.g. stage-panels)...",
    "700-800 word vivid prompt for Direction 3 (e.g. stacked-rows)..."
  ]
}
```

Validate and freeze by SHA-256:

```bash
scripts/agy-figo paper submit-spec "<pack>"
```

Fix **every** reported problem (word count `< min(40*N, 600)`, banned `shadow`/`3D block`/`glow` words, quoted labels missing from spec, unresolved relation IDs, or uncompiled `$math$`) and re-run `submit-spec` until `"frozen": true`.

## Step 4: Optional Exemplar Style Induction

- If the user chose a palette, apply it via `scripts/agy-figo palette apply <palette_name>`.
- If the optional 1.2GB exemplar library is installed (`library/paper/` non-empty), run `scripts/agy-figo paper style "<pack>" find-exemplars --structure <layout> --query "..."` → `compare-exemplars` → `induce-style --sets-file sets.json` → `pick-reference`.

## Step 5: Dual-Mode Blueprint Candidate Generation & RapidOCR Screening

Check `image_mode.default_driver` from `paper init` (or `scripts/agy-figo doctor`):

- **Mode A — Default Zero-Key Built-in Mode (`antigravity-generate-image`)**:
  1. Compose layered prompts and reference paths:
     ```bash
     scripts/agy-figo paper prepare-prompts "<pack>"
     ```
  2. For each direction entry (`c1`, `c2`, `c3`...), call Antigravity's built-in **`generate_image`** tool (in parallel) with:
     - `Prompt`: the direction's `combined_prompt`
     - `AspectRatio`: the direction's `builtin_aspect_ratio`
     - `ImagePaths`: the direction's `reference_image_paths` (omit if empty)
     - `ImageName`: e.g. `figo_candidate_c1`
  3. Register each generated artifact PNG and run **RapidOCR label screening** against the frozen spec:
     ```bash
     scripts/agy-figo paper register-candidate "<pack>" --direction 1 --name c1 --image "<generated_c1.png>"
     ```
  4. Render the side-by-side ranked comparison sheet:
     ```bash
     scripts/agy-figo paper contact-sheet "<pack>"
     ```

- **Mode B — External Image API Mode (when `GEMINI_API_KEY` / `OPENAI_API_KEY` / `config.toml` is configured)**:
  ```bash
  scripts/agy-figo paper generate-candidates "<pack>"
  ```

## Step 6: Inspect Candidates, User Pick & Blueprint Delivery

1. Open `candidates_sheet.png` and each candidate image with `view_file` to verify visual clarity and OCR screening (`found`, `misspelled`, `missing`, `extra_lines`).
2. Present the candidates and RapidOCR scores to the user (via `ask_question`, recommending rank #1 first, while allowing them to pick `c1`/`c2`/`c3` or request targeted edits/redraws).
   - If the user asks to tweak a candidate globally, generate an edited candidate (`--parent c1 --feedback "..."`) or use `figo-edit` for pixel-isolated regional editing.
3. Finalize the chosen blueprint and generate `report.md`:
   ```bash
   scripts/agy-figo paper select-blueprint "<pack>" --candidate c1
   ```
4. Ask if the user wants to proceed immediately to **`figo-svg`** to reconstruct `blueprint.png` into editable **SVG, PDF, PNG, and `.drawio`**, or **`figo-edit`** to refine specific regions first.
