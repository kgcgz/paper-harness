---
name: figo-poster
description: >-
  Generates a one-page publication-ready academic conference poster PDF (poster.pdf) from
  a paper PDF, arXiv ID, LaTeX project, or Figo paper project using PaperHarness (Figo):
  auto-cropped paper figures, SHA-256 frozen 7-card PosterSpec with verbatim number checks,
  QR code tiles, 4 browser-measured HTML/CSS template previews, autonomous lever/card fill,
  and deterministic layout/overflow/faithfulness hard gates. Don't use for single method
  figures (use figo-paper) or SVG vectorization (use figo-svg).
---

# PaperHarness One-Page Conference Poster Workflow (`figo-poster`)

Turn a paper (PDF, arXiv ID, LaTeX project, or existing `figo-paper` project) into a browser-measured, hard-gated one-page **`poster.pdf`**. Run commands via `<path/to/this/skill>/scripts/agy-figo` (`scripts/agy-figo` below). Read [references/poster-craft-guide.md](references/poster-craft-guide.md) before writing the spec or card HTML.

## Step 1: Initialize Poster Pack & Inspect Cropped Figures

```bash
scripts/agy-figo poster init "<arXiv_ID_or_PDF_or_LaTeX_or_paper_project>"
```

- Note `poster_pack`, `cropped_figures` (`figures/fig*.png` + any `figures/figo-*.png` method blueprints), and `available_layouts`.
- Read paper sections (`scripts/agy-figo poster read "<poster_pack>"`) and inspect every candidate figure in `<poster_pack>/figures/` with `view_file` so you know its aspect ratio and content before assigning it to a card.

## Step 2: Author Interview & Freeze `poster_spec.json` + `header.json`

1. Ask the user via `ask_question` (recommended option first):
   - **Orientation**: Portrait A0 (`portrait`) vs Landscape (`landscape`);
   - **Method Hero Figure**: Which image in `figures/` goes into the Method band (`figo-*.png` if present vs paper's method figure);
   - **Optional URLs / Logos**: Code/project URLs (for QR code tiles) or logo paths not printed in the paper.
2. Write `<poster_pack>/notes/brief.md`, `<poster_pack>/poster_spec.json`, and `<poster_pack>/header.json` following [references/poster-craft-guide.md](references/poster-craft-guide.md) (every number in `claims[].numbers` must appear verbatim in `extracted/paper.md`!).
3. Validate and freeze by SHA-256:
   ```bash
   scripts/agy-figo poster submit-spec "<poster_pack>"
   ```
   Fix any reported number, section-set, or figure-assignment error until `"frozen": true`.

## Step 3: Render 4 Candidate Templates & Select Layout

1. Render 4 seeded HTML/CSS template previews in headless Chrome (auto-generating QR PNGs and measuring exact `[min_words, max_words]` per card):
   ```bash
   scripts/agy-figo poster preview-templates "<poster_pack>" --round 1
   ```
2. Inspect `previews/1/c1.png .. c4.png` with `view_file`, present the 4 options (noting any `tight` cards and recommending `recommended_choice`), and ask the user to pick `1..4` (or run `--round 2` for another set).
3. Lock the chosen template and seed `cards/*.html`:
   ```bash
   scripts/agy-figo poster select-template "<poster_pack>" --choice <1..4> --round 1
   ```

## Step 4: Autonomous Browser-Measured Card Fill & Hard Gate

Edit only `<poster_pack>/cards/<card-id>.html` (whitelisted HTML tags, `data-spec-id="<claim-id>"`, verbatim spec numbers, no inline styles, no LaTeX/citations/TODOs).

1. **Measure all cards**:
   ```bash
   scripts/agy-figo poster call "<poster_pack>" render --args '{"whole_poster": true}'
   ```
   Read `data.feedback` carefully and inspect the saved off-band card PNGs with `view_file`.
2. **Converge every card to `FULL`**:
   - Edit **all** off-band cards in parallel per round (remember row coupling!), sizing edits to the reported pixel/line shortfall with real facts from `<poster_pack>/paper.md`.
   - Use fine-tuning levers for <=1-line adjustments:
     ```bash
     scripts/agy-figo poster call "<poster_pack>" set_lever --args '{"target": "method", "lever": "gap", "value": 14}'
     scripts/agy-figo poster call "<poster_pack>" set_lever --args '{"target": "key-result", "lever": "figure_scale", "value": 0.9}'
     scripts/agy-figo poster call "<poster_pack>" set_lever --args '{"target": "poster", "lever": "font_scale", "value": 0.97}'
     ```
3. **Faithfulness Review & Final Print Gate**:
   - First run `scripts/agy-figo poster gate "<poster_pack>"`.
   - Check `cards_plain_text` line-by-line against `<poster_pack>/paper.md` using `faithfulness_check_prompt`. If any statement is unsupported by the paper, rewrite that card so it stays `FULL` and supported; once every statement is supported, record `NONE` and print the final 1-page `poster.pdf`:
     ```bash
     scripts/agy-figo poster gate "<poster_pack>" --faithfulness "NONE"
     ```
   - Inspect the final full-poster preview image with `view_file` and return clickable links to `<poster_pack>/poster.pdf` and the high-resolution preview PNG.
