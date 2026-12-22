# Exemplar Libraries, Custom Contributions, Icons, Workbench & Run Diagnostics

## 1. Optional 1.2GB Published Exemplar & Poster Dataset (`figo-libraries`)

PaperHarness works immediately offline with its 22 built-in palettes, 8 style presets, 4 layout archetypes, 4 domain styles, and 259 vector icons. When the user wants retrieval over **648 human-reviewed top-venue method figures** (`library/paper/`) and **conference posters** (`library/poster/`):

```bash
# Default mirror: ModelScope (jzx005/figo-libraries); pass --hub huggingface for Hugging Face (jzx116/figo-libraries)
scripts/agy-figo library pull
scripts/agy-figo library pull --hub huggingface

# Inspect downloaded counts
scripts/agy-figo library list
scripts/agy-figo library poster list
```

If anonymous downloads hit hub rate limits, set `MODELSCOPE_API_TOKEN` or `HF_TOKEN` via Antigravity credentials.

## 2. Adding User-Curated Reference Figures & Posters

Users can build or extend their own local reference library from a folder containing `library.json` + `figures/` (and/or `posters/`):

```bash
scripts/agy-figo library add /path/to/my-figures
# Optional automatic VLM topic/structure labeling & craft analysis (requires [[judges]] in config.toml):
scripts/agy-figo library label
scripts/agy-figo library analyze
scripts/agy-figo library poster label
scripts/agy-figo library poster analyze
```

Or for lightweight immediate reuse without building a library record, save any pack's blueprint/candidate directly to `preferences/` style favorites:

```bash
scripts/agy-figo pack favorite "<pack>" [c1]
```

## 3. Upstream Icon Catalog Maintenance

259 curated, sanitized SVGs across 10 open icon sets (`tabler`, `lucide`, `mdi`, `fluent-emoji-flat`, `icon-park`, `simple-icons`, `logos`, `bioicons`, `healthicons`, `carbon`) ship ready to search. To rebuild the full ~260MB upstream 10-set catalog into `cache/icons/` and re-curate from `icons/concepts.json`:

```bash
scripts/agy-figo icons build
scripts/agy-figo icons curate
```

## 4. Diagnosing a Pack Run (`diagnose-run` Methodology)

When auditing a finished or `needs_decision` pack (`packs/paper/...`, `packs/edit/...`, `packs/poster/...`):

1. Run `scripts/agy-figo pack status "<pack>"` and `scripts/agy-figo pack check "<pack>"`.
2. Separate **environment verdict** (`result.verdict` / `gate_passed`) from **agent claim** (`agent_finish`). Never report an agent's summary as passing when `verdict.passed` is `false`!
3. Trace defects in order:
   - **Intent & Spec**: Compare `notes/brief.md`, `figure_spec.json`, and `blueprint/candidates/<cN>.txt` + `.json` (OCR screening).
   - **Compile vs Refinement Drift**: In `<svg_pack>/.figo/revisions/`, compare the `submit_layout` revision's `compare.png` & `report.json` against the final revision's `compare.png` & `exports/figure.png` to tell whether an issue originated in `layout.json` pixel tracing or post-compile SVG edits.
   - **Exports**: Check `drawio_warnings` and `export.json` (1-page PDF, `<=80%` raster share, embedded subset TrueType fonts).
4. Record user sign-off on `needs_decision` figures with `scripts/agy-figo pack decide "<pack>" accept --note "..." [--copy-to paper/figs/method.pdf]`.

## 5. Browser Pack Workbench (`agy-figo web`)

To browse all paper, edit, and poster packs, candidate sheets, revision timelines, files, and reports in Figo's web UI, start the server as a background daemon (`IsDaemon: true` in `run_command`):

```bash
scripts/agy-figo web --host 127.0.0.1 --port 3090
```
