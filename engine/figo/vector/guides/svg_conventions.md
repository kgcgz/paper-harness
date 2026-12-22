# SVG conventions for Figo figures

The harness reads structure from these annotations. Following them makes the
figure checkable (fidelity to the original, overlaps, overflow, arrow anchoring,
crossings), diffable across edits, and editable by hand later. `submit_layout`
compiles a first `figure.svg` that already follows them; keep them as you edit.

## Canvas

- Root: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 W H" width="W" height="H">`.
  The starting `figure.svg` already has the original's proportions; keep them.
- All content stays inside `0..W` x `0..H`. Coordinates below are canvas units.
- The layout follows the blueprint, margins included; moving objects away from
  it draws a warning, which is fine when it clears a gate error.
- Put reusable definitions (markers, gradients) in `<defs>`. The compiled
  figure defines its arrowheads (`#ph-arrow` first); use
  `marker-end="url(#ph-arrow)"`. To add an arrow or redraw one after the
  layout is frozen, call `draw_arrow`: it makes this marker from the line
  width and snaps the ends to the frames, so do not write a marker yourself.
  A compiled arrow's line stops inside its
  head and the marker reaches the tip: when you move an arrow's end, keep the
  line's end the same distance short of where the tip goes. Gradients (`linearGradient`) are welcome where
  the blueprint has them. Do not use `filter` (drop shadows, blur) or `pattern`
  fills: the browser prints filtered content as pictures, and the PDF stops
  being vector. Imitate a shadow with an offset, slightly darker copy of the
  shape behind it.

## Objects

| Role | Markup | Notes |
| --- | --- | --- |
| node | `<g id="node-x" ph-role="node" ph-label="X">` | One per component the blueprint draws, with its `id` and its name in `ph-label`. First child is the frame shape (`rect`, `ellipse`, `circle`, `polygon`, `path`), then text and icons. Mark a different frame with `ph-frame`. |
| edge | `<g id="edge-a-b" ph-role="edge" ph-from="node-a" ph-to="node-b">` | One per arrow the blueprint draws, from its `source` to its `target` (node, group, or extra ids). One `path`, `line`, or `polyline` that starts on the source frame boundary and ends on the target frame boundary. |
| group | `<g id="group-x" ph-role="group">` | One per frame around several components: a background frame first, then the members the frozen layout puts in it. |
| extra | `<g id="extra-x" ph-role="extra">` | A box the blueprint draws beyond the flow's components; its frame first. Checked like a node for overlap, overflow, and crossings. |
| extra-edge | `<g id="edge-x" ph-role="extra-edge" ph-from=... ph-to=...>` | A callout line that points at something rather than carrying the flow. Checked like an edge for its geometry. |
| label | `<g id="label-x" ph-role="label">` or `<text id=... ph-role="label">` | Captions, stage names, annotations. A node's name set outside its box is a label the node owns (`ph-owner`); it need not fit the frame. |
| legend | `ph-role="legend"` | Legend block; its text must fit its frame. |
| title | `ph-role="title"` | The figure's title, or a group's title (owned by the group); a title may sit on or above its group's border. |

- `ph-label` carries the node's name. The visible text may be split across
  lines, or absent where an icon or shape says enough.
- A frame shape with a shadow behind it carries `ph-frame`.

## Layers

Back to front: pictures that belong to no object; each group's frame, its
pictures, then its members; each node's frame, then its pictures; arrows;
and last the text layer, `<g id="layer-text">`. Pictures never cover an
arrow or a text, and nothing covers a text.

All text lives in the text layer: node labels, group titles, labels, arrow
labels, and formulas. Each `<text>` (or label group, or formula) names the
object it belongs to with `ph-owner="<id>"`; the checks treat it as inside
that object, so a node's text must fit the node's frame. Keep new text there
too, with its `ph-owner`.

## IDs

- Every element with `ph-role` needs a unique `id`.
- Nodes and groups use the ids the layout gives them. Name edges and labels
  descriptively: `edge-encoder-fusion`, `label-stage-1`. Never renumber IDs
  when editing; edits and diffs rely on them.

## Text

- Text inherits the canvas root's `font-family` (`PH Termes`, TeX Gyre Termes
  defined by the `@font-face` rules in `<defs><style>` from the pack's
  `assets/fonts/`; the face of `place_formulas` output). Keep both when you
  rewrite the file. `font-weight="bold"` is the only weight besides regular;
  use it where the blueprint's text is bold.
- Formulas: `place_formulas` typesets each formula as a nested `<svg>` sized
  for text of its `font_size`, so its strokes scale with the letters and it
  matches the labels, and writes it into the text layer with `ph-owner` set
  to `into` (the node it belongs to). Place them all in one call after the shapes and
  words; never copy fragments by hand. To move one, place it again with new
  `x` and `y` (the result's `width` and `height` tell you how much room it
  takes). Do not edit its paths or ids. Keep the label's words as `<text>`
  beside it.
- Give every `<text>` an explicit `font-size`: the size the blueprint shows,
  which the compiled figure already carries. There is no minimum.
- Use `text-anchor="middle"` and `dominant-baseline="middle"` to center labels
  in frames. Multi-line labels: `<tspan x="..." dy="1.2em">` per line.
- Text must stay inside its node frame and off other text. Shorten or wrap
  labels, or enlarge the frame, rather than letting text spill.
- A frame that paints nothing (`fill="none"`, no stroke: a component the
  blueprint draws without a box) is invisible, so the checks measure that
  object by what it paints: its text, pictures, and painted shapes. Resizing
  such a frame changes no finding; move or resize what it holds.
- Do not use `<foreignObject>`; it is not portable to LaTeX/PDF workflows.
- Draw shapes and text as SVG elements. Pictures cropped from the blueprint
  (`assets/blueprint/illus-*.png`, with `ph-source` naming the region) are fine
  for illustrations; never embed the whole blueprint: the export must be a
  vector PDF.
- Icons (`place_icon`, a nested `<svg ph-source="icon:...">`) and generated
  pictures (`generate_asset`, an `<image ph-source="generated:...">`) are placed
  by their tools; move them by placing them again. Every `<image>` needs a known
  source: a blueprint crop, a paper figure, or a recorded generated picture.

## Edges

- Arrows run as the blueprint draws them, at any angle, bent or curved. No
  edge passes through a node or a picture other than its two ends, or across
  text: route it around. An edge's label sits beside its line, off other lines
  and frames.
- Crossing edges, and an edge leaving and re-entering a group, draw warnings;
  avoid them where the layout allows.

## Example

```svg
<g id="group-encoding" ph-role="group">
  <rect x="60" y="120" width="520" height="200" rx="14" fill="#f4f6fa" stroke="#a0aec0" stroke-dasharray="6 4"/>
  <g id="node-encoder" ph-role="node" ph-label="Image Encoder">
    <rect x="80" y="180" width="180" height="80" rx="10" fill="#e8f0fb" stroke="#4a5568" stroke-width="1.5"/>
  </g>
  <g id="node-fusion" ph-role="node" ph-label="Fusion">
    <rect x="380" y="180" width="160" height="80" rx="10" fill="#fdf0e2" stroke="#4a5568" stroke-width="1.5"/>
  </g>
</g>
<g id="edge-encoder-fusion" ph-role="edge" ph-from="node-encoder" ph-to="node-fusion">
  <path d="M 260 220 L 380 220" fill="none" stroke="#4a5568" stroke-width="2" marker-end="url(#ph-arrow)"/>
</g>
<g id="layer-text">
  <g id="label-encoding" ph-role="label" ph-owner="group-encoding">
    <text x="80" y="148" font-size="18">Encoding</text>
  </g>
  <text x="170" y="220" text-anchor="middle" dominant-baseline="middle" font-size="20" ph-owner="node-encoder">Image Encoder</text>
  <text x="460" y="220" text-anchor="middle" dominant-baseline="middle" font-size="20" ph-owner="node-fusion">Fusion</text>
</g>
```
