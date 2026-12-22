# Intent Interview, Web Research & Brief Distillation

## 1. Web Research First (Before Asking the User)

The paper states what the method is; it rarely states how to draw it. Before writing `notes/brief.md`:

1. **Closest prior work / baseline**: Look up the key baseline or prior method (`scripts/agy-figo paper research <pack> --query "<baseline>"` or web search), inspect how its method figure pictures modules, data, and density.
2. **Concrete visual objects**: Look up how real figures draw each concrete object (point cloud, trajectory, feature map stack, molecule, agent tool card, waveform).
3. **Novel mechanism**: Find a clear visual metaphor (before/after pair, 3-step progression, dual-transformation comparison).
4. Record consulted sources in `<pack>/notes/sources.md` (`1. <title> — <url> — what visual motif was taken`). Never copy another paper's labels or content; any unstated baseline wiring enters only under `## Assumptions` for user confirmation (`ref: "web:<n>"`).

## 2. Decision-Tree User Interview (`ask_question`)

Build a private coverage table for every field of `figure_spec.json` (`components`, `relations`, `groups`, `reading_direction`, `aspect_ratio`, `exclusions`). Mark whether each comes from the paper, sketch, web, or a guess.

- **Ask what ONLY the user knows** via Antigravity's `ask_question` tool (2–4 concrete options per question, recommended option first prefixed with `(Recommended)`):
  1. **5-Second Message & Contribution**: What must a reviewer grasp in 5 seconds, and which modules are novel vs unchanged background?
  2. **Content Boundary (`Must show` vs `Supporting / caption`)**: Which secondary losses, derivations, or terminal tags stay off the canvas in the caption? Which 1–2 key equations/symbols appear?
  3. **Aspect Ratio & Composition**: Always settle the aspect ratio unless pre-specified (`21:9` or `16:9` for wide <=6-part pipelines; `3:2` or `4:3` when parts stack deep; `1:1` for compact loops/hubs).
  4. **Visual Register / Palette**: Preferred style preset, journal palette (e.g., Nature `ggsci-npg`, Science `ggsci-aaas`, `okabe-ito`, `studio-pastel`), or user-uploaded reference image.
- **Never ask** facts the paper already answers (module names, formulas, section numbers) or low-level geometry you decide (stroke widths, padding).

## 3. Distilled Summary (`<pack>/notes/brief.md`)

Write `<pack>/notes/brief.md` in English with these sections and confirm with the user:

- `## Message`: One sentence on what a reader gets in 5 seconds.
- `## Shows`:
  - **Must show**: Components, flows, exact short labels, at most 1–2 key symbols/equations, and the core novel mechanism.
  - **Supporting / left to caption**: Details intentionally excluded so the figure stays rich rather than crowded.
- `## Composition`: Layout direction(s), reading direction, panel/band structure, zoom-in inset, aspect ratio.
- `## Assumptions`: Every point left open by the paper and accepted by default (empty if none).
- `## Drawing`: Concrete visual picture for **every** `Must show` component:
  - Inputs/outputs as photo-like thumbnails (scene, robot arm, document page, molecule, waveform);
  - Data as data (token strips, cell grids, offset feature-map sheets, heatmaps, trajectories) visibly transforming along the flow;
  - Modules showing internal work + a dedicated mini-illustration for the novel mechanism.
- `## Constraints`: Figure-specific inclusions/exclusions (e.g., snowflake for frozen weights, flame for trainable modules, dashed lines for training-only losses).
