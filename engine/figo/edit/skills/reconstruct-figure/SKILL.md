---
name: reconstruct-figure
description: Reproduce an image as editable SVG, faithful element by element - what to keep exactly, how to read the fidelity findings, and what to draw versus crop; use it in a reconstruction, with trace-blueprint for the layout.
metadata:
  phases: reconstruct
---

# Reconstruct: the same figure, editable

The user has this figure only as pixels and wants it back as SVG they can
edit. Success is a reader not telling the two apart. Every choice the
original made (where things sit, what the text says, its colors, line
weights, and font) is the specification; there is no spec file and no
designer to second-guess it. `trace-blueprint` says how to read the image into
`layout.json` and refine; this skill says what changes when the image is the
target.

## Keep, never improve

- Positions and sizes as drawn, even when uneven: the gate holds every node
  and group to its place within 2% of the canvas per edge.
- Text exactly as written: wording, case, line breaks, abbreviations, typos
  included. The OCR in `target.json` can misread a letter; the image decides,
  and the gate allows one character of difference. The one exception is a
  `target.json` line with an `ocr` field: the original misspelled a text of
  the paper's spec, and the figure writes the line's `text`, the spec's
  spelling.
- Colors, line weights, dashes, corner radii, and arrowheads as measured:
  where one looks off in `compare_region`, `measure_region` gives the
  original's number. Do not "fix" a palette, align a ragged row, or add
  missing arrows.

## Draw by default, crop only pictures

The user wants to edit what the original draws, so anything made of flat
shapes is drawn, however many shapes it takes:

- **Boxes, frames, arrows, text**: `layout.json` nodes, groups, edges, labels.
  A box an arrow starts or ends at is always a node, never part of a crop.
- **Grids, stacks, cylinders**: a `part` in `layout.json`, as
  `trace-blueprint` says; `trace_part` for one the layout missed. A row whose
  boxes arrows connect to is nodes, one per box.
- **Simple symbols**: a vector icon from `find_icons` when one matches the
  drawn symbol closely; otherwise draw it.
- **Crop only pictures**: photos, natural images, rendered 3D objects, and
  dense data plots (scatter plots, curves, spectrograms). Crop tight, with no
  text and no arrow ends inside: `crop_structure` refuses a crop that holds
  either. Text on a picture is written over it as `<text>`.

## Read the findings

- `text_recall` names the original's lines with no `<text>` near their place.
  Write each one, in its box, at the original's size; a line split in two by
  the OCR is fine as one `<text>` with two `<tspan>`s.
- `original_position` names an object and how far each edge is off, as a share
  of the canvas: move or resize it back toward the layout's box.
- `crop_structure` names a crop that holds arrow ends or text: draw what it
  shows instead (nodes, parts), and crop only the picture inside it,
  if any.
- `original_regions` names a region of the original, in its pixels, that the
  figure lacks. Look at it with `compare_region`: usually a picture to
  `place_crop`, a thin line or arrow you missed, or a frame drawn too small.
- Scene findings (overlap, overflow, an arrow off its frame) are fixed the
  usual way, staying as close to the original as the fix allows.
- Residual regions come after the gate passes: where the render still looks
  unlike the original (something missing, something added, or a different
  color). Open each with `compare_region`. Fix a real difference (a missed
  line, a wrong fill, a frame too small) with numbers from `measure_region`;
  leave one that is only the font's shape or the original's texture, and do
  not move objects the gate already holds in place.

Finish when the gate passes and the side-by-side shows the same figure.
