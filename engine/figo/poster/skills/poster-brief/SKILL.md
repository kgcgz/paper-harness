---
name: poster-brief
description: How to plan a paper's poster with its author - what to ask, how to split the paper into the seven cards, which figure goes where, and how to write claims and the header; use it from the first question through submit_spec in the poster brief phase.
metadata:
  phases: poster-brief
---

# Planning a poster

The paper supplies the content; the user supplies what a visitor must leave
with. This session settles both and writes them down as claims. The layout,
colours, and sizes are chosen later from templates, and another session
writes each card's text from your claims. So a claim is what a card must
say, not how it says it.

## What to ask

Ask only what changes a claim, a figure's place, or the header:

- **`q-canvas`**, always: portrait A0 or landscape. If the user names a
  conference size, take the closer orientation and note it as an assumption.
- **`q-method-figure`**, when `figures/` holds a `figo-*.png`: the Method band
  shows the paper's own figure or figo's. Recommend the one that explains the
  method at a glance. A results plot is not a method figure; if the paper has
  no method figure and there is no figo one, say so in the question.
- The one message a visitor must leave with, when the paper has more than one
  candidate.
- Links and logos the paper does not print: the code repository, a project
  page, institution logos (files the user gives you to put in `figures/`; ask
  for the path). Never invent a link.

Never ask what the paper answers (names, numbers, which experiments exist)
or what is your call (which claim goes on which card, wording).

## Splitting the paper into cards

Read the abstract, introduction, method, experiments, and conclusion first.

- `problem`: the gap, concretely: what fails, when, and why it matters.
- `motivation`: the insight that makes the method possible.
- `method`: the method's steps or parts, beside the Method band's figure.
- `key-result`: the main evidence. Give it the paper's main results figure.
- `ablation-study`: what each part contributes. A paper without ablations
  has another comparison worth showing (a component on and off, a parameter
  swept); use it and say so in the brief.
- `headline-numbers`: two to four numbers, each with what it measures and
  against what. Take them from tables as printed.
- `takeaway`: one statement, with the method's scope or limit if the paper
  states one.

Two or three claims per card are usually enough; a card's text grows from
the paper later, so claims are the points that must not be lost, not every
sentence.

## Figures

Look at every figure before placing it. Place a figure where it is the
evidence for that card's claims; a wide figure in a card of a narrow column
prints small. Leave a figure out rather than force it in; the Method band's
figure goes in `header.json`, not in a section.

## Claims and numbers

- One claim, one point, in the paper's terms. Keep it short; it is a
  contract, not poster text.
- List in `numbers` every figure the card must show, copied exactly as
  `paper.md` prints it (`78.8`, not `78.80`; `0.0542`, not `5.4e-2`). Do not
  compute ratios or round; if a speedup is not printed, list the two numbers
  it comes from.

## The header

Title and authors as printed; affiliations with their `<sup>` marks; the
venue and year from the paper's first-page footer or its arXiv record. The
paper's own link goes in `paper_url` (it becomes a QR tile); `code_url` only
if the paper or the user gives one.
