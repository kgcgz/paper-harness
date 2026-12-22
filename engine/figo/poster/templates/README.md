# Poster template parts

A page is composed from four parts when a run is created, then frozen in the
run's `template.html` (`figo/poster/templates.py`, design §18.3 step 5):

| Part | Folder | What it is |
|---|---|---|
| Layout | `layouts/<orientation>/<layout>.html` | the grid, one `{{CARD:<id>}}` slot per card, the measure hook |
| Style | `styles/<style>.css` | the cards' chrome: border, fill, heading rule |
| Titlebar | `titlebars/<orientation>/<titlebar>.html` | the header, with its `{{PLACEHOLDER}}`s |
| Scan block | `scan/<block>.html` | landscape only: the QR tiles and their caption |

The theme is not a file: `THEMES` in `templates.py` names the accent and tint
the composed page's `:root` block carries. Both orientations share the styles;
portrait leaves out `underline` and `double-rule`, whose horizontal rules read
as section dividers in its narrow columns.

The composed page's contract with the fill loop (design §18.7):

- `@page { size: <w>px <h>px }`: the canvas the page is measured and printed at.
- `data-measure-role="card"` on every card, its id in `data-section`, and one
  `{{CARD:<id>}}` slot where its body goes.
- Titlebar placeholders `{{NAME}}` (upper case), filled at run creation; one
  whose value starts with `figures/` names a file of the run's `figures/`, and a
  `QR_*` one is the link its tile encodes.
- Fonts only from `url('assets/fonts/<file>')`, a file in the checkout's
  `fonts/`; no network, no script other than the figure fitter.

## What came from Reel, and what figo changed

The parts are Reel's paper2poster
([microsoft/ResearchStudio](https://github.com/microsoft/ResearchStudio), MIT):

- layouts: portrait `full` and `half`, landscape `full`, `half`, and `3col`
  (Reel's `methoddriven` and `methoddriven4` are not ported);
- styles: all 11, themes: all 9, titlebars: `v1`–`v7` and `pv1`–`pv7`, scan
  blocks: all 7.

figo's changes, made once in the parts (the parts are edited directly from now
on; the one-off converter that made them is not kept):

- No narration: the audio player, the Listen buttons, and their scripts are
  gone; no KaTeX or MathJax.
- One bundled face: TeX Gyre Termes from `fonts/` as TrueType, instead of
  Reel's Arial (which on Linux resolved to whatever stood in for it) and its
  Inter webfont.
- One `{{CARD:<id>}}` slot per card in place of Reel's `{{PROBLEM}}`,
  `{{METHOD_1}}`, … content placeholders: the fill loop owns the whole body.
- Measure roles: `poster` and `column` mark the frame the lint requires, and
  `card` each card; Reel's `data-measure-skip` had no reader in figo and went.
- Contribution, Dataset/Benchmark, and the landscape `3col`'s commented
  Ablation card are dropped: Reel left them for a person to paste in, and figo
  fixes a layout's cards when the spec is frozen.
- The Method figure stays in the layout as a placeholder (`{{METHOD_FIGURE}}`,
  `{{METHOD_CAPTION}}`), filled from `header.json`; the portrait `full`'s hero
  holds the `method` card beside it (the section around both is
  `method-band`), so every layout has the same card ids.

Reel's fixes from §18.8 are carried in these parts: `@page` in px; the Headline
tiles' fixed height and `overflow: hidden` removed; and `fit()`'s figure floor
computed after the caption is taken out, at 91% of the card's width.
