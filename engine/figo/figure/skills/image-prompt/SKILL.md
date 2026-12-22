---
name: image-prompt
description: "Image prompts for the blueprint: distill the paper, idea, or long prompt to the method's core and describe it as a rich drawing with little text. Use when writing the spec's image_prompts."
metadata:
  phases: spec
---

# Image prompt: say what each part is drawn as

The image model draws the blueprint the figure is reproduced from. Every
request carries fixed rules beside your prompt: draw only the named parts,
little text, small data pictures. The look comes from the figure the user
picks as the reference, or, without one, from the user's palette and a style
shared by figures of the layout. Your prompt is the brief: what this figure
shows, how it is laid out, and what each part is drawn as. Leave the look to
the rules and the style.

## Distill

- Find the core: the components and flows that carry the method, and what is
  new about it. The summary's `Must show` list is the figure; its
  `Supporting` list belongs to the caption.
- Labels are short names. Formulas only where the summary lists one; write
  them as plain Unicode (ŷ, z_t, ℒ_CE, x²), never LaTeX.
- A long input is a wish list. Keep its message, its structure, and its hard
  constraints; the confirmed summary (`notes/brief.md`) is your source, not
  the input's wording.

## Make every part vivid

A part the prompt only names comes back as an empty box. Aim for a figure a
reader understands from its pictures alone. For each component say what is
drawn inside or beside it, taken from what the paper states, as concretely
as you can see it:

- inputs and outputs as real-looking pictures: not "an image" but "a
  photo-like thumbnail of a robot arm above a table with three blocks"; not
  "text input" but "a document page with a few highlighted lines"; a point
  cloud, a rendered molecule, a waveform, a short video strip;
- data as data: a token strip, a grid of cells, a stack of feature maps, a
  heatmap, a short trajectory, a point set, with its count, colors, and what
  changes;
- a module by what it does: a few cells changing color as they pass
  through, orientation arrows on its feature tiles, a small graph inside a
  graph network, a short chain of states inside an iterative block;
- the data changing along the flow: say what the picture leaving each part
  looks like, so the next part receives it (scattered dots, then a rough
  line, then a clean curve);
- the mechanism that makes the method new, as a small picture inside or
  beside the part it explains: a before/after pair, three steps of a
  process, the same input under two transformations. This is the richest
  drawing in the figure. It adds no module and no label;
- where the paper states a part's internal steps, a small inset of those two
  or three steps, linked by a dashed callout.

Name the same motif for parts that are the same (two identical backbones get
the same glyph) and a changed motif where the method changes something; the
reader compares by looking. The summary's `Drawing` section already names
these pictures; carry them over and make them more concrete, never fewer.

## Size and place every part

The image model fills empty space by enlarging what it has, so say how large
each part is:

- modules are the largest shapes; give each one's size next to its
  neighbors ("as tall as the encoder", "half the width of the backbone");
- input, output, and data pictures are small, about half the height of the
  module they connect to, drawn as they are, without a framed card of their
  own unless the summary asks for one;
- where a region has room, ask for more inside its parts (more cells, one
  more step, a second view), never for bigger shapes;
- place each part against its neighbors, one small even gap away ("directly
  right of the encoder, its top edge level with it"), so the parts pack
  into tight, aligned rows and columns;
- size each region to what it holds: a region with few parts is narrow or
  short, never a large frame around a little content.

## Write it

Short paragraphs, in this order:

1. **The whole**: aspect ratio, printed width, layout, reading direction,
   the message, and what the eye meets first.
2. **Each region in turn** (a panel, a row, the main flow, an inset): for
   each component its label exactly as the spec names it, what is drawn
   inside and beside it, its size next to its neighbors, and where it sits
   against them.
3. **The connections**: which part flows into which, which paths are dashed
   (losses, gradients, auxiliary), and which flows the placement already
   shows without an arrow.
4. **What is secondary**: the parts that support the method rather than
   carry it, drawn smaller and quieter.

A full method figure takes 700 to 800 words. `submit_spec` returns a prompt
with fewer than 40 words per component (the floor stops at 600). The words go
into how the existing parts are drawn and sized, never into more parts,
labels, or formulas.

## Text in the figure

The figure carries only component labels, group titles, and relation labels
the spec names. Quote nothing else as text: `submit_spec` returns a prompt
that has an arrow or a part "labelled" with words the spec does not name.

- An idea that is not a label becomes a drawing: "training only" a dashed
  frame, "same class" a shared color or position, "FIFO" cells entering one
  end of a row and leaving the other.
- If a fact can be neither a label nor a picture, leave it to the caption.
- Write what to draw, not what to avoid. A negative belongs in the prompt
  only when it is specific to this figure ("the middle backbone is the same
  as the left one"), never a general rule the image model already has.

## The look is not yours

Palette, depth, finish, frames, and arrow shapes come from the fixed rules,
the user's preferences, and the shared style. Do not describe them; a look
you invent contradicts theirs. `submit_spec` returns a prompt that asks for a
shadow, a 3D block, or a glossy or glowing finish. Carry a look only when
the user asked for one, in their words.

## Layouts and domain style

Each direction is one of the layouts most method figures use. Open its
`layout-*` skill before writing the prompt. With several directions, the
prompts share the content and differ only in layout.

Read the `style-*` skill of the paper's topic for what papers of that kind
draw; the user's own style wins over it.

Group titles name regions; they need not contain every part. A shared input
or output may sit outside every group.

## Exemplars come later

After the spec is frozen, a style session picks other papers' figures for
each direction and adds the look they share. Keep the prompt about this
figure: never mention another paper's figure.

## With style references

The user's reference images go to the image model with every request, but a
picture alone is ambiguous: the model may copy its content or average its
quirks. First write `notes/style.md`: what the references share in layout,
shapes, density, and icon use, what differs between them, and which to
follow. Take none of their content: module names, text, data, or the method
they show.

## Done

Each prompt opens with its layout; places every `Must show` component with
its exact label, what is drawn inside and beside it, and its size; says what
crosses between regions; and differs from the others only in layout.
