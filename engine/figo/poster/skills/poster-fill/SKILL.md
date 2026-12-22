---
name: poster-fill
description: How to bring every poster card into the FULL band in few rounds - when to add content and when to use a lever, how rows couple, and how to break a deadlock; use it in the poster fill phase.
metadata:
  phases: poster-fill
---

# Filling a poster

The harness measures and judges; this is how to act on its report. It
enforces the gate, the lever limits, and the fragment format; their rules
are not repeated here.

## Size every edit by the report

- Each off-band card says how many px to add or cut and about how many lines
  that is. Write to that number: one line of the card's text is the unit.
  "Add 560 px (8 lines)" is a new bullet or two and a sentence, not a word.
- Aim for the number, not past it. The report already aims at the middle of
  the band, so an edit of the stated size lands safely.
- Far off (more than about 3 lines): add or cut content. Near (a line or
  less): prefer a lever, or the smallest text unit - a clause, a few words in
  a narrow column.

## Rows move together

- Cards in a row share its height, and the rows share the page. Filling the
  top row shrinks what the lower rows get; growing a full-width card (the
  takeaway) takes height from every row above.
- So expect each pass to land within a line or two, not exactly, and edit every
  off-band card in the same pass: fixing one card at a time chases the others.
- After a big pass, the next one is small. Do not undo a pass because one card
  overshot by a line; trim that card.

## Narrow columns amplify

In a narrow card one clause can wrap to two or three lines. Cutting a sentence
there can swing the card from SPILLAGE to SPARSE. Near the band, change a few
words, or use `gap` (it spreads space over the card's blocks) instead.

## Levers

- `gap`: blank space between the card's blocks; a card with many blocks moves
  a lot per px. Good for the last line of an underfilled card, never for more:
  a gap wider than about a line is a blank band the gate names ("the card is
  spread, not filled"). A card that is sized by its content does not fill this
  way either: give it content.
- `font_scale` (target `poster`): every card's text at once, so the cards keep
  one body size. It moves all cards together; it is not a way to fill one
  card. Leave it at 1 unless most cards are off the band the same way.
- `figure_scale`: shrink a figure to make room for text when the figure itself
  pushes the card over. It never enlarges one; the harness enforces the
  allowed range.
## Deadlocks

- The report names a card that crossed the band or stopped approaching it:
  stop editing its text by whole sentences; use a lever or a smaller edit.
- A card that cannot be filled within its word range, or overflows at its
  minimum, is a template mismatch: say so in `finish` rather than padding it
  with filler or cutting a claim.

## Done

The report says every card is FULL, and the reviewer's unsupported statements
have been rewritten.
