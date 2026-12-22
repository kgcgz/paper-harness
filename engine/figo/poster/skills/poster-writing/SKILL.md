---
name: poster-writing
description: How to write a poster card's text - short, concrete, numbers first, faithful to the paper - and how to grow or shrink it without filler; use it while writing cards in the poster fill phase.
metadata:
  phases: poster-fill
---

# Writing poster text

A poster is read standing, from a metre away, in under a minute. Every line
must earn its place.

## Voice

- Short sentences and bullets that start with the point: "**8.6× less
  memory** than prior SNNs", not "In this work we show that ...".
- Bold the key term or number of each bullet, once.
- Use the paper's own names and numbers exactly; never round or restate a
  number the spec lists.
- English only. No citations in brackets, no LaTeX, no "Figure 3 shows".

## Faithful

- Say only what `paper.md` says. A claim the spec lists is the agreed
  message: keep its meaning, phrase it for the poster.
- Growing a card means adding substance found in `paper.md`: a mechanism, a
  number, a setting, a comparison, a limitation. Look it up there before you
  write it; never infer a consequence the paper does not draw, never filler
  ("This is important because it is important"), never repeating another card.
- After the gate passes, a reviewer lists statements `paper.md` does not
  support. Replace each with what the paper says; if the card then runs
  short, add other content from the paper or use a lever, not new prose.
- Shrinking a card means cutting the least important detail first, never a
  spec claim or its number.

## Shape per card

- Problem and motivation: the pain in numbers, then why existing work falls
  short.
- Method: one bullet per idea, each "what it does → what it buys".
- Results: a small table or the headline numbers, then one "so what" line.
- Takeaway: one or two sentences a reader can repeat.
- End a card with plain text, not a tinted callout: a callout at the bottom
  pokes into the card's padding.

## Done

Every bullet leads with its point, every number matches the spec, every
claim is in `paper.md`, and no bullet repeats another card.
