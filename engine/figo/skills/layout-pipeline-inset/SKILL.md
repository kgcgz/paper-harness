---
name: layout-pipeline-inset
description: Pipeline-with-inset layout, a main flow with the novel module opened up in a larger inset. Use when the novelty sits in one module and the paper states its internals, whether writing the image prompt or tracing the blueprint.
metadata:
  phases: spec, reconstruct
---

# Layout: pipeline with an inset

The main flow runs in one band; the module that carries the method's novelty
is opened up in a larger inset beside or below it, joined by callout lines.
It fits best when the novelty sits in one module and the paper states that
module's internals.

## In the image prompt

- **Band**: the input picture, the stages in reading order, the output
  picture. The key module is one emphasized block in it, slightly larger or
  tinted. Keep the band calm: few parts, evenly and closely spaced.
- **Inset**: a framed region at least the band's height, under or to the
  right of the band, with a short title. Inside it, the module's parts and
  their flow, exactly as far as the paper states them. It is the densest,
  most detailed region of the figure.
- **Callout**: two thin dashed lines, or a soft funnel, from the module's
  corners to the inset's.
- **Losses** that train the module: small tags along the inset's bottom edge.

## Tracing it

- The callout lines are edges with `head: "none"`, dashed, marked `extra`.
- The inset is a group whose `zooms` names the module; nothing but the
  callout lines joins them, so add no arrow the blueprint lacks.
