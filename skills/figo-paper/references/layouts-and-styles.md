# Layout Archetypes, Domain Visual Styles & Exemplar Induction

When `figure_spec.json` includes multiple `image_prompts` (typically 2–3 layout directions), keep the **same components and message** across all prompts and vary **only the layout archetype** below:

## 1. The Four Empirical Layout Archetypes (Cover 82% of Top-Venue Figures)

1. **`layout-pipeline-inset` (Main Flow + Zoomed Inset)**
   - *When to use*: Novelty sits inside one core module whose internal 2–4 steps the paper details.
   - *Prompt recipe*: A calm single-band main flow (input picture → stages → emphasized novel module → output picture), paired with a larger framed **inset** below or beside the band showing the novel module's internal steps in rich detail, connected by two thin dashed callout lines from the module's corners. Training losses sit as small tags along the inset's bottom edge.
2. **`layout-stage-panels` (Side-by-Side Stage Panels)**
   - *When to use*: Method divides cleanly into 2–4 sequential phases (e.g., Stage 1 Pretraining → Stage 2 Alignment → Stage 3 Inference).
   - *Prompt recipe*: 2–4 equal-height side-by-side framed panels sharing a top edge; panel widths scale with content (novel stage widest; thin stage narrow, never mostly empty); one light tint hue per panel reused for its internal parts; short cross-panel arrows connecting stage outputs to next-stage inputs.
3. **`layout-stacked-rows` (Horizontal Bands Stacked Vertically)**
   - *When to use*: Two modes (Training band above Inference band) or parallel modality streams sharing backbones.
   - *Prompt recipe*: 2–3 full-width horizontal bands on subtle tints with left-corner tabs; **shared modules align in the exact same vertical column across bands** (marked with snowflake for frozen / flame for trainable); horizontal arrows stay inside bands while vertical arrows carry transferred weights, priors, or memory.
4. **`layout-method-shaped` (Loop, Mirrored Branches, or Hub & Spokes)**
   - *When to use*: Iterative agent-environment / refine-evaluate cycles (**Loop** around a rectangle/U with right-angle feedback arrow), dual-encoder / teacher-student contrastive pipelines (**Mirrored Branches** merging at a central fusion block), or central world-model/memory (**Hub** with radial spokes).

## 2. The Four Domain Visual Registers

Match the concrete drawings inside components to the paper's research area (user preferences always take priority):

- **`style-agent-reasoning` (LLM Agents, Planning, Tool Use, Reasoning)**: Friendly explainer feel; short 1–2 line text/code snippets in cards or chat bubbles; clean UI icons for search, tools, documents, memory; small node graphs for plans/trees; robot avatar for agent and person icon for user; act → observe → update cycle as spine.
- **`style-vision-perception` (CV, Video, 3D, Detection, VLM)**: Highly pictorial; real photo/video-frame thumbnails at inputs and outputs; offset sheet stacks for feature maps; patch/token grids overlaid on images; point clouds, meshes, camera frustums for 3D; masks/boxes/heatmaps overlaid on scenes; tapering trapezoid encoders and widening decoders.
- **`style-generative-learning` (Diffusion, Generative Models, RL, Optimization)**: Clean main hue + warm accent for the contribution; speckled noise texture progressively clearing into sharp samples across steps; latent/token grids; small schedule/loss/distribution curves; snowflake (frozen) and flame (trainable) corner badges; 1–2 key equations placed beside the module they define.
- **`style-science-applications` (AI4Science, Biology, Chemistry, Physics, Healthcare, Time Series)**: Domain objects drawn accurately and simply (molecules, proteins, cells, devices, physical fields); node-edge graphs for molecules/meshes; signal waveforms, spectra, and field heatmaps; exact domain terminology; unlettered panels unless `(a), (b)` requested.

## 3. Style Precedence & Exemplar Induction

Style precedence in candidate generation:
1. User reference images (`--ref` or `paper style <pack> add-ref --ref <img.png>`): First read each reference across 6 axes (**Composition, Visual vocabulary, Palette hexes, Depth & finish, Text density/weight, Arrows**) and write `<pack>/notes/style.md` noting what look traits to adopt—never copying the reference's module names or content.
2. User favorites (`preferences/*.png`) & active palette (`preferences/preferences.md` via `palette apply <name>`).
3. Built-in `--style-preset` (`clean-pastel`, `mono-accent`, `bold-blocks`, `soft-cards`, `line-art`, `iconic`, `warm-earth`, `cool-tech`).
4. Optional 1.2GB Exemplar Library (`paper style <pack> find-exemplars` → `compare-exemplars` → `induce-style` with 4–8 same-structure figures where every `StyleContract` trait cites `>= 50%` of the set → `pick-reference`).
5. Default Look (`image_look.md` soft pastel + dark navy outlines).
