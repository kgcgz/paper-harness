---
name: figo-library
description: >-
  Manages PaperHarness (Figo) scientific color palettes (22 Nature/Science/NEJM/Lancet/
  Okabe-Ito/pastel cards + 8 style presets), searches the 259 curated SVG scientific
  icons, pulls or extends the optional 1.2GB top-venue exemplar figure & poster libraries,
  runs environment/pack diagnostics, and launches the browser pack workbench. Don't use
  for drawing a new figure (use figo-paper), editing pixels (use figo-edit), vectorizing
  to SVG/draw.io (use figo-svg), or making a poster (use figo-poster).
---

# PaperHarness Palettes, Icons, Exemplar Libraries & Diagnostics (`figo-library`)

Manage color palettes, style favorites, curated scientific SVG icons, the optional 1.2GB `figo-libraries` dataset, pack diagnostics, and the web workbench. Run commands via `<path/to/this/skill>/scripts/agy-figo` (`scripts/agy-figo` below).

## 1. Environment & Dual-Mode Readiness Check (`doctor`)

```bash
scripts/agy-figo doctor
```

Verifies Playwright/Chrome geometry measurement, RapidOCR, PyMuPDF, `pylatexenc`, XeLaTeX + `dvisvgm` vector math, 259 bundled icons, 22 palettes, library counts, and active image generation mode (`antigravity-builtin` vs external API).

## 2. Scientific, Journal, Accessible & Pastel Palettes (22 Cards + 8 Presets)

See [references/palettes-catalog.md](references/palettes-catalog.md) for all 22 complete hex tables and 8 `--style-preset` definitions:

- **Journals (`journals`)**: `ggsci-npg` (Nature), `ggsci-aaas` (Science), `ggsci-nejm`, `ggsci-lancet`, `ggsci-jama`, `ggsci-bmj`, `ggsci-jco`, `ggsci-frontiers`
- **Colorblind-Accessible (`accessible`)**: `okabe-ito`, `tol-bright`, `tol-muted`, `ibm-colorblind`, `tableau-10`, `colorbrewer-dark2`
- **Soft Academic Pastels (`pastel`)**: `studio-pastel`, `xiaohongshu-pastel`, `ltc-paloma`, `ltc-olga`, `ltc-mterese`, `ltc-sylvie`, `colorbrewer-set2`, `colorbrewer-set3`

```bash
scripts/agy-figo palette list
scripts/agy-figo palette show ggsci-npg
scripts/agy-figo palette apply ggsci-npg
```

Inspect `preview_png` (or `overview_png` `cards.png`) with `view_file` to show visual swatches to the user.

## 3. Curated Scientific Vector Icons (259 SVGs across 10 Sets)

```bash
scripts/agy-figo icons search neural network --sheet /tmp/icons_sheet.png
```

Open `/tmp/icons_sheet.png` with `view_file` to inspect numbered vector icons across `tabler`, `lucide`, `mdi`, `fluent-emoji-flat`, `icon-park`, `simple-icons`, `logos`, `bioicons`, `healthicons`, and `carbon`.

## 4. Exemplar Libraries, Pack Management & Diagnostics

Read [references/diagnose-and-library.md](references/diagnose-and-library.md) for full details on:

- **Pulling or extending the 1.2GB top-venue reference dataset**:
  ```bash
  scripts/agy-figo library pull [--hub modelscope|huggingface]
  scripts/agy-figo library add /path/to/custom-figures
  ```
- **Inspecting, checking, exporting, favoriting, deciding, or archiving packs**:
  ```bash
  scripts/agy-figo pack list
  scripts/agy-figo pack status "<pack>"
  scripts/agy-figo pack check "<svg_pack>"
  scripts/agy-figo pack view "<svg_pack>"
  scripts/agy-figo pack export "<svg_pack>"
  scripts/agy-figo pack favorite "<pack>" [c1]
  scripts/agy-figo pack decide "<svg_pack>" accept --note "Approved" [--copy-to fig1.pdf]
  scripts/agy-figo pack archive "<pack>"
  ```
- **Launching the browser pack workbench** (run with `IsDaemon: true` in `run_command` and bookmark the printed `http://localhost:3090/?token=...` URL artifact if requested):
  ```bash
  scripts/agy-figo web --port 3090
  ```
