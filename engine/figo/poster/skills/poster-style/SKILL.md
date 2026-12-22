---
name: poster-style
description: How to read a set of real conference posters per layout direction and induce the look they share, in the parts figo's templates carry; use it in the poster style session from the first search through induce_style.
metadata:
  phases: poster-style
---

# Choosing the poster's look

The template has fixed parts: a palette (one of nine themes), a card style,
a titlebar, and a scan block. This session decides which of them the poster
will use, by reading what real posters of each layout do — and nothing else.
The layout, the content, and the words are settled elsewhere.

## Per direction

A direction is one library layout: `hero_band`, `columns`, `wide_center`,
`rows`. The prompt lists the directions this poster has enough posters for.

1. **Search** with `find_posters(query, layout=that direction, topic=...)`:
   the query is the paper's title and its claims in a few words; the topic,
   when one fits, narrows a large library. Look at the numbered sheet, then
   `view_poster` or `compare_posters` the four to six that look alike.
2. **Keep 2 to 8 of one layout** (usually five) — the ones whose look you
   could see this poster wearing. A poster of another layout does not join:
   the layout is what the set shares.
3. **Read the look**: palette (hexes and what each marks), card chrome,
   titlebar look, text density, how the figure and caption sit. Name the
   posters that show each; one fewer than half is not shared.
4. **Induce** with `induce_style`, one entry per direction, and fix what it
   reports.

Portrait posters are rare: a direction may have only two. The set can then
mix layouts of the same orientation; say so in `figures`.

## Writing the contract

- Use the ids the prompt lists. Prose outside the vocabulary is not stored;
  the template can only pick from what it has.
- Palette: one to six swatches. The theme closest to your swatches is the
  one offered, so give the accent (title bar, headings) as the first and most
  exact hex; fills can be approximate.
- Chrome, titlebar, and density are single ids, each with the posters that
  show it. When a set's posters disagree, pick the look more than half
  share and leave the rest out.
- `figures`: one sentence on where the method figure and its caption sit,
  and what runs along the bottom. This guides the fill; it changes no part.
- Take the look, never the content: no poster's words, findings, or figures
  enter the contract.

## Done

Every offered direction has a set and a look. `induce_style` copies them
into the pack; the user picks one poster per direction afterwards, and the
template step offers only combinations of the parts your look asks for.
