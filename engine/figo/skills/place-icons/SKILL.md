---
name: place-icons
description: Choose vector icons from the curated set and place them so they look like the blueprint's drawings - what to search for, how to pick from the sheet, color, size, and position. Use in a reconstruction before calling find_icons or place_icon.
metadata:
  phases: reconstruct
---

# Place icons

## When an icon

- The blueprint's own drawing comes first: `place_crop` it where the crop
  looks right.
- Use an icon where that drawing is a simple symbol and the crop is blurred,
  wrong, or too small to read: frozen and trainable markers (snowflake,
  flame), databases, documents, gears, magnifiers, robots, people, chips,
  brand logos.
- A photo-like object or a small scene is `generate_asset`, not an icon.
- Add an icon only where the blueprint draws something; never in place of a
  label the blueprint writes.

## Search

- Search with one to three words from the concept's row in
  `references/concepts.md` (read it with `read_skill`, `file`); that file is
  the source of truth for every concept's search words.
- No hit or the wrong kind: try the concept's other words, fewer words, or a
  broader concept.

## Pick from the sheet

- Pick by looking at the numbered sheet, not by the name.
- One family for the whole figure, matched to the blueprint's drawings:
  - outlined drawings: line icons (`tabler`, `lucide`);
  - solid shapes: filled icons (`mdi`);
  - colored illustrations: `fluent-emoji-flat` or `icon-park`;
  - brand marks: `simple-icons` (one color) or `logos` (their colors);
  - cells, molecules, lab objects: `bioicons`.
- The same concept gets the same icon everywhere in the figure.

## Color, size, position

- `recolor: true` icons take `color`: the node's outline color, or the text
  ink on a pale card. Never a hue the figure's palette lacks.
- `recolor: false` icons keep their own colors; leave `color` out.
- Size like the blueprint's drawing. Inside a node, 40-60% of its shorter
  side; beside a label, 1.2-1.5 times the label's font size.
- Put it where the blueprint has it. A marker (snowflake, flame) sits on the
  node's top-right corner, overlapping the frame by a quarter of its size.
- Keep a line height clear of text and of arrow ends; the render's findings
  name any overlap.
- One `place_icon` call per icon, id `icon-<what>`; placing the same id again
  moves it.
