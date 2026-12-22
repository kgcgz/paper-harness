# Precision Edit Planning & `plan.json` Contract

## 1. Zoom & Measure Before Writing Any Plan

The image model repaints without being able to ask clarifying questions. Never guess coordinates, colors, or sizes from the overview:

1. Read OCR text boxes returned by `edit start-round`.
2. Call `scripts/agy-figo edit view-region "<edit_pack>" --region X,Y,W,H` to inspect target elements with a pixel-coordinate grid.
3. Call `scripts/agy-figo edit measure-region "<edit_pack>" --region X,Y,W,H` around neighboring boxes/text to read exact hex fills, stroke colors/widths, corner radii, and cap-height font sizes.
4. On a retry after a failed attempt, call `scripts/agy-figo edit diff-region "<edit_pack>" --region X,Y,W,H`.

## 2. Disambiguate Vague Requests (`ask_question`)

Check phrase by phrase what an image model would have to guess:
- **Which element?** Multiple boxes named "Encoder", or "the arrow" among several arrows → draw candidate boxes with `preview-regions` or describe exact positions and ask.
- **Which shade, size, or placement?** Turn "make it red" into concrete options matching the figure's palette (`(Recommended) Soft pastel red #F4A0A0 matching other module fills, keeping #05090E dark text`, `Saturated accent red #DC2626`, `Red outline only`).
- Most edits need 0–2 questions. Decide minor style-consistent details yourself and state them explicitly in `summary`.

## 3. `plan.json` Schema & Gate Rules (`rounds/<N>/plan.json`)

Every text field (`summary`, `style`, `target`, `edit`) **must be written in English** (the Plan Gate rejects CJK characters in prompts sent to the image model, except when quoting literal figure text).

```json
{
  "request": "<exact unchanged request string from start-round>",
  "summary": "Fill the Input box with soft pastel red (#F4A0A0) while keeping its dark text; add a flat orange-red flame badge (~1/4 box width) at the top-right corner of 'Encoder'.",
  "style": "Flat pastel rounded rectangles (8px radius) with 1.5px dark navy (#1E293B) outlines, serif near-black (#05090E) labels, and flat two-tone vector badges without drop shadows",
  "changes": [
    {
      "id": "c1",
      "target": "Input box on the far left",
      "region": [42, 118, 196, 96],
      "edit": "Change the rectangle fill to soft pastel red #F4A0A0, keeping its 1.5px dark navy #1E293B border, 8px rounded corners, and centered label 'Input' unchanged.",
      "new_text": [],
      "keep": ["Input"]
    },
    {
      "id": "c2",
      "target": "Encoder module box in the center",
      "region": [290, 96, 230, 128],
      "edit": "Add a flat two-tone orange-red (#F97316 / #FDBA74) flame icon, 36px tall, overlapping the top-right corner of the Encoder box; keep the box fill, outline, and label 'Encoder' in place.",
      "new_text": [],
      "keep": ["Encoder"]
    }
  ]
}
```

### Hard Rules Checked by `edit prepare-draw`:
- `request` must remain identical to the round's initial request.
- Change IDs run `c1`, `c2`, ... sequentially; **split multi-element edits into separate `changes` entries** so arrows/background between them stay untouched!
- Every `region` `[x, y, w, h]` lies strictly inside image bounds with generous margin (~8–15px around borders/additions so 6px feathering never clips new strokes) and includes no unrelated neighbors.
- Every string in `keep` must exist in the image's RapidOCR text; every added/renamed label goes in `new_text`.
