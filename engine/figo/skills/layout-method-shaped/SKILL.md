---
name: layout-method-shaped
description: "Method-shaped layout, drawn in the method's own shape: a closed loop, mirrored branches, or a hub with spokes. Use when tracing a blueprint whose method is a loop, branches, or a hub."
metadata:
  phases: reconstruct
---

# Layout: method-shaped

The figure takes the shape of the method itself. It fits a method that has
one of the three shapes below; with four directions, draw the shape the
method comes closest to.

## The shapes

- **Loop**: an agent and its environment, iterative refinement, a
  generate-evaluate-update cycle. The stages sit around a rectangle or a U,
  with one thick return arrow running straight with right-angle bends to
  close the cycle, carrying the spec's label for what flows back (feedback,
  reward, updated rules) if it has one. Inputs enter the loop from outside;
  the final output leaves it.
- **Branches**: dual encoders, teacher and student, two modalities. The
  branches are mirrored, one above the other, in two hues, with the shared or
  merging module between them as the visual center.
- **Hub**: a central model or memory that several parts read and write. The
  hub in the middle, larger, the parts around it at even angles, short arrows
  in and out.

## In the image prompt

Name the shape first ("a closed loop of four stages, clockwise from the top
left"), then each stage on it in order, then what crosses it.

## Tracing it

- A loop's closing arrow is one edge along its whole route, every bend in
  `points` (`curve: true` where it bends smoothly); its label, if drawn, in
  `label_box`.
- Mirrored branches are two groups, one per branch, with the merging module
  outside both.
- A hub's spokes are edges, one per arrow drawn to or from the hub.
