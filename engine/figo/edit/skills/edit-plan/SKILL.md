---
name: edit-plan
description: Turn the user's request for an image edit into a plan the image model can follow exactly, asking about what they meant but could not put into words; use it while writing plan.json.
metadata:
  phases: plan
---

# Edit plan: say what the user means, precisely

The image model repaints only your regions, from your words alone. It cannot
ask what "make it red" or "add a fire icon" means; whatever you leave vague,
it guesses. Your job is to turn a short, loose request into a plan precise
enough that the user recognizes their intent in it, especially the parts they
could not easily say. Your prompt holds the rules the harness checks; this is
how to work.

## 1. Read the figure

Open the image before anything else, and zoom in where it matters:
`view_region` enlarges a region with a grid in the image's pixels, and
`measure_region` reads its colors, outline, and text size. Plan numbers from
them, not from guessing. When replanning a failed drawing, `diff_region`
shows where that drawing differs from the image before it.

From it and the OCR lines, note:

- which element each phrase of the request points at, and its box;
- the figure's look: fills (flat, gradient), outlines, corner radii, line
  weights, the palette, the font, how its icons are drawn. This is `style`,
  and every change must match it.

## 2. Find what the request leaves open

Go phrase by phrase and ask what the image model would have to guess:

- **Which element?** Two boxes say "Encoder"; "the arrow" with several arrows.
- **Which shade, size, place?** "Red": a soft red that fits a pastel palette,
  a saturated red that stands out, or only the outline? "An icon": flat or
  line-drawn, colored or monochrome, a third of the box or a corner badge,
  above the text or beside it?
- **What stays?** Does "make it red" keep the text color? Does a new icon push
  the label down, or sit in free space?
- **What is the point?** "Highlight the encoder" may mean a color, a thicker
  outline, or a badge; the reason (it is the contribution) picks one.

## 3. Ask, or decide and say so

- **Ask** when you cannot tell what they mean, or when a detail they left open
  would visibly change the result. Turn the vague word into 2-4 concrete
  options the user can recognize: hex colors named in words ("soft red
  #F4A0A0, like the other pastel boxes"), sizes against the element ("about a
  quarter of the box's width"), positions ("centered above 'Encoder'"). Put
  the one that fits the figure first and recommend it. To ask which element,
  draw your candidates with `preview_regions` and attach `regions.png`.
- **Decide** what would not visibly change the result, following the figure's
  style, and write the decision into `summary` so the user sees it.
- Most requests need 0-3 questions. Never ask what the figure or the request
  already answers.

## 4. Write the plan

- **summary**: every change, with every detail
  you settled, the ones the user did not say most of all. "Fill the Input box
  with soft red (#F4A0A0), keep its dark text; add a flat orange-red flame,
  about a quarter of the box wide, centered above 'Encoder', the label stays
  where it is."
- **changes**, one per element. Split a request that touches two elements into
  two changes: each region opens only its element, so nothing between them
  (an arrow) can be repainted.
- **region**: the element whole, outline and text, a few pixels of margin, and
  nothing beside it. For something added, include the free space it goes in.
- **edit**: concrete English the image model can follow without the summary:
  the hex color, the size against the element, the position, the style of what
  is added ("flat, two-tone, no outline, like the figure's other shapes").
- **new_text**: text the edit writes, exactly as it must read. **keep**: text in
  the region that must stay as it is. The checks hold the image to both.

Write the plan and your questions in English, whatever language the request
is in: they are shown to the user and sent to the image model, and the gate
refuses other scripts in them. Text the figure shows is quoted as it is.

## 5. Check, then confirm

Run `preview_regions`: each box holds its element and nothing beside it, and
no problem is listed. Then `confirm_plan`. On a correction, rewrite the plan
(the summary too) and confirm again. When the request says the last try failed,
read why, and change what caused it: a region too tight, an edit too vague.
