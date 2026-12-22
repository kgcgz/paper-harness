# Blueprint Image Prompt Rules & System Guidelines

## 1. Hard Prompt Gates Enforced by `submit-spec`

`scripts/agy-figo paper submit-spec <pack>` validates every prompt in `figure_spec.json` (`image_prompts`) and rejects the spec if ANY rule below fails:

1. **Word-count richness floor**: At least **`min(40 * len(components), 600)` words** per direction prompt (typically **700–800 words** for a full method figure). Spend words on *what is drawn inside and beside each part* and *relative sizes/placement*, never on adding extra modules or labels.
2. **Strict text discipline**: Only component `label`s, group `label`s, `title`, and relation `label`s declared in `figure_spec.json` may appear as quoted/labelled text (`labelled 'X'`, `titled 'Y'`). `submit-spec` rejects any prompt quoting text outside the spec! Turn non-label ideas into visuals ("training only" → dashed frame; "same class" → shared hue; "FIFO" → cells entering left and leaving right).
3. **Math in image prompts**: In `image_prompts` prose, write math symbols as **plain Unicode** (`ŷ`, `z_t`, `ℒ_CE`, `x²`), never raw LaTeX backslashes (the image model prints raw `\mathcal` literally). In `figure_spec.json` component `label`s, `$...$` is allowed when `xelatex` + `dvisvgm` are installed (for later SVG `place_formulas`).
4. **Forbidden AI-cliché looks (`EXCLUDED_LOOKS`)**: Never ask for `shadow` / `drop shadow`, `3D block` / `3D slab` / `3D box` / `3D cube` / `extruded`, `glossy`, or `glow` / `glowing`. `submit-spec` rejects them immediately! Feature maps are drawn as **offset flat sheets**, not 3D extruded blocks.Leave palette/finish to the style layer unless the user explicitly requested a look.

## 2. Four-Paragraph Structure for Every Direction Prompt

Write each `image_prompts[i]` in clear English paragraphs in this exact order:

1. **The Whole**: Aspect ratio, printed width (default `17.5 cm`), chosen layout archetype (`pipeline-inset`, `stage-panels`, `stacked-rows`, or `method-shaped`), reading direction, 5-second message, and primary focal point.
2. **Each Region in Turn** (panel, band, main flow, zoomed inset): For every component in that region:
   - Exact label as spelled in `figure_spec.json`;
   - Concrete vivid drawing inside/beside it ("Draw, don't box": photo-like input/output thumbnails at ~half module height without outer cards; data grids/heatmaps/trajectories visibly evolving from noisy/scattered to clean/aligned; mechanism before/after mini-drawing);
   - Exact size relative to neighbors ("as tall as the encoder", "half the width of the backbone") and tight even grid alignment ("directly right of Encoder, top edges aligned, separated by one label-height gap").
3. **Connections**: Which component flows into which; solid straight/right-angle arrows for data flow; dashed arrows for losses, gradients, or feedback; omit redundant arrows where adjacency or containment already shows the flow; dashed callout lines linking a module to its zoomed inset.
4. **Secondary Elements**: Supporting losses or frozen context drawn smaller and quieter so the contribution dominates.

## 3. Fixed System Rules (`image_system.md` & `image_look.md`)

`prepare-prompts` automatically prepends PaperHarness's `image_system.md` (and `image_look.md` soft pastel navy-outlined default look whenever no reference image overrides it) plus any active palette from `preferences.md` or `--style-preset`. Keep `image_prompts` focused purely on **content, layout geometry, and pictorial representations**.
