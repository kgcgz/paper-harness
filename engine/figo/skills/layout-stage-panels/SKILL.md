---
name: layout-stage-panels
description: Stage-panels layout, two to four side-by-side framed panels, one per stage or part of the method. Use when the method has distinct stages or parts, whether writing the image prompt or tracing the blueprint.
metadata:
  phases: spec, reconstruct
---

# Layout: stage panels

Two to four framed panels side by side, read left to right, one per stage
(training, inference) or part of the method; three is the most common. It
fits methods in distinct phases.

## In the image prompt

- **Titles**: each panel has a short title in a title strip or at its top
  left, in words (letters only if the user asked for them).
- **Proportions**: panels share a height and a top edge; widths follow their
  content, and the panel holding the key module is the widest. A stage with
  only a few parts gets a narrow panel, or a short strip under its
  neighbor, so no panel stands mostly empty.
- **Color**: one hue per panel, a light tint of it as the panel's fill,
  reused for the panel's parts.
- **Flow**: the arrows between panels are few and short, each stage's output
  into the next panel's input; inside a panel, the stage's own flow.
- **Ends**: a panel may open with the data it takes and close with what it
  gives, as small pictures.

## Tracing it

- Panels that follow each other without a drawn arrow get none: trace only
  the arrows the blueprint draws.
