# Figure style guide

Defaults for method and framework figures. The blueprint comes first: its
layout, palette, outlines, and icons are what the figure reproduces, and the
compiled figure starts with colors and sizes measured from it. Use these
defaults where the blueprint leaves something open, and for the text rules,
which always hold.

## Layout

- One dominant reading direction: left to right for pipelines, top to bottom
  for hierarchies. Feedback loops may run against it, routed around nodes.
- Align nodes on a grid; equal spacing between siblings; equal sizes for nodes
  of the same kind.
- Group components of one stage or module in an outlined frame with a white
  interior and a stage label.
- Leave at least 24 canvas units between frames and 16 units of margin inside
  the canvas edge.

## Color

- Use the blueprint's fill hues; keep them distinct and each with a meaning
  (data, model, loss, output). Light fills with dark strokes print well and
  stay readable in grayscale.
- Use color consistently: the same kind of component always gets the same fill.
- Never rely on color alone; pair it with labels or shapes.

## Text

- One serif family, TeX Gyre Termes, for every text. The canvas root names it
  (embedded from the pack), and `place_formulas` typesets formulas in the same
  face, so labels and math look alike. Keep the root's `font-family` and its
  `<style>`.
- Weight follows the blueprint: the compiled figure sets `font-weight="bold"`
  where the blueprint's letters are bold (titles, key modules); everything
  else stays regular.
- Text ink is near-black (`#05090e`), like the image models' text. Slate
  grays such as `#2d3748` make the same strokes read thinner.
- Sizes follow the blueprint. Where it leaves a size open, keep its ratios:
  node labels about 1.3 times the annotations, stage titles about 1.6 times.
- Use the paper's terminology and symbols exactly. Prefer short noun phrases.
- Math: a `$...$` in a label is typeset with `place_formulas`, never drawn with
  text or `<tspan>`; the gate checks it. Symbols in a label without `$`, such as
  an arrow label `score < τ`, stay plain text.

## Arrows

- Every arrow is a straight run or a right-angle elbow; never a curve,
  including feedback and loops. Route loops around nodes.
- Solid arrows for data flow, dashed for optional paths, gradients, or feedback.
- Arrows attach to frame boundaries, never to text, and do not cross nodes.
  Route around with `polyline` or `path` segments when needed.
- Label arrows only when the relation is not obvious from the endpoints.
