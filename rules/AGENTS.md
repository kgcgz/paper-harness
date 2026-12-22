# PaperHarness (Figo) Scientific Illustration Rules

Whenever the user asks to design an academic method figure, refine/edit a scientific diagram, convert a figure image into editable vector SVG/PDF/draw.io, or generate a one-page conference poster, follow PaperHarness's core principles and load the matching skill before acting:

## Skill Routing

- **New method figure from a paper (arXiv ID, PDF, LaTeX) or idea** → Load `figo-paper`.
- **Region-isolated revision of an existing figure image** → Load `figo-edit`.
- **Editable vector SVG / PDF / PNG / `.drawio` reconstruction from a blueprint or figure image** → Load `figo-svg` (or delegate to the `figo-svg-reconstructor` subagent for multi-step tracing and 25-gate refinement).
- **One-page academic conference poster (`poster.pdf`) from a paper** → Load `figo-poster`.
- **Journal/accessible color palettes (Nature/NPG, Science/AAAS, NEJM, Lancet, Okabe-Ito, Studio/Xiaohongshu Pastel), 259 vector icons, 1.2GB exemplar library, pack diagnostics, or web workbench** → Load `figo-library`.

## Non-Negotiable Harness Principles

1. **The environment judges; the agent only claims**:
   - Never declare an SVG figure or conference poster finished based on visual guesswork alone. Always run the deterministic hard gate (`agy-figo svg gate` / `agy-figo poster gate`) and fix every error finding until `gate_passed: true` (or report `needs_decision` explicitly if 5 fix rounds cannot clear an irreconcilable constraint).
2. **Freeze the specification before drawing**:
   - Never skip clarifying user intent (`ask_question` with recommended option first) when key content, reading direction, `Must show` vs `Supporting (caption)`, or aspect ratio are unstated.
   - Validate and freeze `figure_spec.json` (`agy-figo paper submit-spec`) or `poster_spec.json` + `header.json` (`agy-figo poster submit-spec`) by SHA-256 before generating candidates or layouts. Never drop a frozen component to pass a later gate.
3. **Draw, don't box; respect the visual look boundaries**:
   - Describe every module, input, output, and novel mechanism as concrete data/pictures (thumbnails, token grids, feature stacks, before/after pairs), never empty labeled rectangles.
   - Never put drop shadows, 3D extruded blocks, glossy surfaces, glowing effects, or unquoted non-spec text labels in image prompts.
4. **Seamless Dual-Mode Image Generation**:
   - By default (when no external `GEMINI_API_KEY` / `OPENAI_API_KEY` / `config.toml` image key is configured), use `prepare-prompts` / `prepare-draw` + Antigravity's built-in `generate_image` tool + `register-candidate` / `apply-raw` / `register-asset`. Never block the user for an image API key when built-in `generate_image` is available.
