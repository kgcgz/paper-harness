---
name: layout-stacked-rows
description: Stacked-rows layout, full-width bands one above the other, such as training above inference or one band per data stream. Use when the method has two modes or parallel paths sharing modules, whether writing the image prompt or tracing the blueprint.
metadata:
  phases: spec, reconstruct
---

# Layout: stacked rows

Two or three full-width bands, one above the other, each read left to right.
Typical splits: training on top and inference below; one band per data
stream or branch; a pre-training row feeding a downstream row. It fits a
method with two modes, or parallel paths that share modules.

## In the image prompt

- **Bands**: each on its own very light tint, with a short title in a tab at
  its left end or top-left corner, separated by a thin dashed line or a gap.
- **Columns**: a module used in several bands sits in the same column in
  each, so the reader sees it is shared; mark frozen and trainable copies (a
  snowflake, a flame) when the method says so.
- **Crossing**: vertical arrows between bands carry what passes from one mode
  to the other (weights, a learned prior, a memory); horizontal arrows stay
  inside their band.
- **Ends**: each band starts with its input and ends with its output, as
  pictures.

## Tracing it

- A module drawn in both bands is two nodes, one per band, each with its own
  id and the arrows that attach to it.
- Band separators are lines without heads; they are part of the bands'
  look, so the edges list holds only arrows.
