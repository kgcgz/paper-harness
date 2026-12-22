---
name: trace-blueprint
description: Turn the blueprint into layout.json and refine the compiled figure.svg until it looks like the blueprint and passes the gate; use it in a reconstruction.
metadata:
  phases: reconstruct
---

# Trace the blueprint, then refine

The blueprint is the image the reconstruction reproduces. You reproduce it as
SVG: same arrangement, proportions, palette, and look, but crisp, editable,
and passing the gate. Your prompt holds the file formats, the tools, and the
gate; this skill is how to work. Two steps; the first decides most of the
result.

## Step 1: the layout

1. **Survey.** `read_blueprint()` once for the whole picture. Name the regions:
   panels, rows, the input column, the output column.
2. **Zoom region by region.** `read_blueprint([x, y, w, h])` on each panel, at
   most a quarter of the width at a time. The OCR lines give exact text boxes;
   read frame edges off the zoom, not the overview, which is scaled down.
3. **Map every drawn thing, then classify it.** If a `layout-*` skill is
   listed, first read the one of the blueprint's layout: how its panels,
   bands, or inset trace. The blueprint decides the structure: keep whatever
   it draws, and never move or repurpose a drawn box.
   - A component: a `node`, its box tight on the drawn outline (the compiler
     snaps to the outline within a few pixels, not more). Leave `shape` out
     unless the fit is wrong: odd outlines are traced.
   - A frame around several components: a `group`, with `title_box` on its
     title where the blueprint draws one (an untitled frame gets none). It
     holds what its box holds.
   - A box beside the components (an overview box of a stage, a stacked
     module block): an `extra`, kept as drawn with its text.
   - A zoom-in inset, or a panel that details a module drawn elsewhere: a
     `group` with `zooms` naming that module (a node or an extra). Keep both;
     arrows may go to the module or into its parts.
   - Something made of flat shapes: a `part`, drawn as vectors measured from
     the pixels, `inside` its node, extra, or group. A `grid` is rows and
     columns of boxes (token rows, matrices, heatmaps, color bars, legend
     swatches); a `stack` is layers stacked with an offset, `sheets` when
     flat and shifted, `slices` when a block is cut into slices seen at an
     angle; a `cylinder` is a database. Zoom in and count it: rows and
     columns, or layers; the compiler measures where each cell or layer
     sits, its colors, outline, corners, and depth. Box the whole part; one
     grid per run of boxes (an ellipsis between two rows makes two grids).
   - A picture: an `illustration` cropped as is, `inside` the node, extra, or
     group it belongs to. What counts as a picture: see `reconstruct-figure`.
     Crop a picture whole; a rich region is never flattened to a plain box.
   - Other text worth keeping (a panel letter, callouts): a `label`.
   - An arrow: an `edge` with every bend in `points`, from where it leaves the
     source to its tip, at the angle drawn; `curve` where it bends smoothly,
     `block` for a broad filled arrow. Add no arrow the blueprint lacks: it is
     what clutters a figure.
   - An arrow over a picture: route it the way the blueprint does, around the
     crop; `preview_layout` names a route that crosses a crop.
4. **Check.** `preview_layout` until it lists no problems and every outline
   sits on its shape. It also lists the gate errors of the figure this
   layout compiles to: fix the ones the layout causes (a group box that
   stops short of a member, overlapping boxes, an edge's points) in
   `layout.json` now, since a frozen layout no longer changes; text and
   arrow details can wait for the SVG. Then `submit_layout`. If it reports a
   problem, the layout is not frozen yet: fix it and submit again.

## Step 2: refine the compiled figure

The compiled figure carries the measured colors, outlines, radii, and text
sizes. Look at the side-by-side image after every change.

- **Judge the compile first.** Close to the blueprint: refine it. Far off
  (text much too large, shapes squashed): find out why before redrawing:
  which boxes or lines in `layout.json` are wrong, which measured sizes
  (`blueprint/style.json`) are off. Rewrite the file only if refining cannot
  get there, and then keep its ids, colors, and crops.
- **Fix gate errors first**, then drift:
  - Text that overflows its frame: widen or heighten the frame, or break the
    label into lines (a `<tspan>` per line); tighten neighbors' gaps
    before shrinking any text.
  - An edge through a node, a picture, or across text: add bends, or a
    curve, to route around.
- **Work in small steps.** A few objects per edit, one bounded edit per
  response. A response that writes the whole figure at once runs for minutes
  and is cut off by the connection; whatever it held is lost.
- **Formulas last.** After the shapes and words, place every `$...$` with one
  `place_formulas` call, sized like the text beside it; place one again to
  move it.
- **Icons and pictures.** Keep the blueprint's crops where they look right.
  A drawing the figure lacks or redrew poorly is `place_crop` of its
  blueprint region first. Where the blueprint's own drawing is blurred or
  wrong, a simple symbol is a vector icon: the `place-icons` skill says how
  to choose and place one. A photo-like object or small scene is
  `generate_asset`, which costs a minute and money, so ask for exactly what
  the box needs, without text.
- **Depth as the blueprint has it.** Gradients with `linearGradient`; a
  shadow as an offset, slightly darker copy of the shape (no `filter`); a
  card stack as two or three offset copies behind the frame; a grid with
  rectangles or lines (no `pattern`). The inset's callout as dashed lines
  from the module to the inset.
- **Drift warnings** are fine where they clear an error; otherwise move the
  object back to where the blueprint has it.
- **Region warnings** name blueprint regions the figure lacks, adds, or
  colors differently. Look at the region with `compare_region`; what the
  figure lacks is usually a picture to place with `place_crop` or a shape to
  redraw.
- **Compare region by region.** Once the gate's errors are fixed, go over
  the regions you named in step 1 with `compare_region`, as you zoomed into
  them then: line widths, arrowheads, corner radii, text size, and offsets
  of a few units show only there. `diff_region` on the same region tints
  what differs, which finds a missing element faster than looking. Where a detail differs, `measure_region`
  reads its number from the blueprint (box a frame tightly; give a line's
  route ending at its tip) and you write that number, rather than one judged
  by eye.

Finish when the gate passes and the side-by-side shows the same figure.
