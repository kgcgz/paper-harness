---
name: intent
description: "Settle intent before the spec: interview the user about what only they know, then distill the answers and inputs into notes/brief.md, which the spec and image prompts follow. Use from the first clarifying question through confirm_brief, before writing figure_spec.json."
metadata:
  phases: spec
---

# Intent: settle the figure before drawing it

The paper (or the idea) supplies facts; only the user supplies intent. This
is the interview that settles intent before `figure_spec.json` exists: a
design tree worked in rounds, not a questionnaire fired once. Your prompt
holds the rules the harness checks (the question file, `ask_user`,
`confirm_brief`); this skill is how to use them well.

## The tree

The root is "what must this figure make obvious?". Its children are the
decisions that hang off it: what the figure stresses, what it may leave out,
how it should differ from the paper's own method figure, its aspect ratio and
audience, its visual register. Each answer reshapes the tree; a branch the
inputs already settle is not yours to ask.

## No guessing

Before asking, make a private coverage table for the fields that will enter
`figure_spec.json`: every component, relation, label, formula, the aspect
ratio, and every exclusion. Mark where each comes from: paper, idea, sketch,
an answer, or guess.

A guess that would change the figure becomes a question. If the user declines
to settle it, keep it as an **Assumption** in `notes/brief.md`; never write a
guessed value into the spec as if the input said it.

Look things up before the questions, with the `web-research` skill: how the
closest prior work drew the method, and how each concrete thing is usually
drawn. A guess the web can settle is settled there; ask the user what only
they know.

## What to ask

- **Ask** what the user alone knows: which part of the method is the
  contribution, what a reviewer should see first, whether to follow or depart
  from the paper's figure, the canvas shape, the venue's taste.
- **Never ask** what the inputs answer. Component names, structure, section
  numbers, formulas: read them. Asking shows you did not read.
- **Never ask** what you can decide. Shapes, colours, arrow weights, spacing:
  your judgement, guided by the answers you do get. Content and composition
  are not in that list: if the inputs leave them open, ask.
- **A ready prompt or brief as input** states most of the figure. Ask about
  what it leaves open, where it contradicts itself or the method, and what
  it would cost to draw everything it lists; not about what it states.

The test for every candidate question: would a different answer change a
component, a relation, a label, a formula, the aspect ratio, an exclusion, or
the image prompt? If not, drop it. One question, one decision. Give 2-4 likely answers, the one you
recommend first, and one line on why it matters.

## Rounds

1. Read the inputs: the outline, the method sections, the pages with figures,
   the sketch. Note what they settle.
2. Ask the frontier: every open decision whose prerequisites are settled,
   most consequential first.
3. Each answer can open or close questions; recompute and ask the next round.
4. Stop when every component, relation, label, formula, aspect ratio, and
   exclusion can be traced to the inputs or an answer, and every remaining
   guess is listed as an Assumption: settled enough to draw, not everything
   known. Never grind on one question.

## The aspect ratio

Unless it was given (command line or `config.toml`), ask it every run, even
when the input suggests one ("approximately 3:1"). Offer only ratios your
prompt allows: the ones that suit the layout, the closest to the input's
suggestion first and recommended, and every allowed ratio named in `why` so
the user can type another. Read the answer into the closest allowed ratio:
"wide single row, about 17.5 x 6.7 cm" is 21:9, "16:9" is 1.78. The harness
does not parse prose for you; an answer with a `field` binds the spec.

Weigh the ratio against how much the figure holds. The image model fills a
canvas that is too large for its parts by enlarging them, so a few parts on
a tall canvas come back as big, empty cards. With about six parts or fewer
along a panel, row, or flow, recommend the widest allowed ratio that suits
the layout (21:9 before 16:9); recommend a squarer one only when the parts
stack deep or the figure is dense.

## The summary

`notes/brief.md` is the figure as you distilled it, and what the spec and the
image prompts are written from:

- **Message**: what a reader must get in five seconds.
- **Shows**: split the content into `Must show` and `Supporting / left to
  caption`. `Must show` holds the components and flows that carry the
  method, with their labels, and the mechanism that makes it new: what it
  changes, and why that works, as far as the paper shows it. `Supporting`
  names what would only crowd the figure: terminal tags, proofs and
  derivations, hyperparameters, alternatives the paper mentions in passing.
  The spec and the image prompts draw only `Must show`; the caption carries
  the rest. Also list the few key symbols and at most one or two short
  equations, by name, which the spec's labels then carry exactly.
- **Composition**: reading direction, one panel per stage, the key module's
  zoom-in inset, aspect ratio.
- **Assumptions**: each point the inputs left open and the user did not
  settle, with the value the figure will use and why; empty if none.
- **Drawing**: for every `Must show` component, the picture that shows it,
  as concretely as the paper allows: inputs and outputs as real-looking
  thumbnails (the scene, the robot, the document), data as data (token
  strips, feature maps, trajectories), modules by what happens inside them,
  how the data looks when it leaves each part, and the small picture that
  shows the new mechanism (a before/after pair, a few steps, the same input
  under two transformations). The user reads this list when confirming and
  can ask for more. A palette, depth, or line style only if the user asked
  for one, in their words; the style layer owns the look.
- **Constraints**: what must or must not be shown or implied, only where the
  paper or the user makes it specific to this figure.

Distill, do not transcribe: a long input is a wish list, and the summary keeps
what the figure needs to be understood. Where an answer overrides the input,
say so. On a correction, rewrite the summary and show it again.

The split decides how rich the figure can be. Cut what only labels or
decorates; keep what explains. If the reason the method works leaves the
figure, every panel shrinks to the same chain of boxes. Propose the split
when you show the brief; the user decides what is essential.

## When the user ends early

Fill what is left from the inputs and your judgement; say in the spec's
`ref` fields where each unasked decision came from, and list every remaining
guess under Assumptions. An answer already given is the one that counts.
