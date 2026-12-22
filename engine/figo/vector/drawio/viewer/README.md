# draw.io viewer

`viewer-static.min.js` is draw.io's viewer, the script diagrams.net embeds
diagrams with. figo draws its draw.io exports with it in Chromium and compares
them with the figure (`figo/vector/drawio/compare.py`), and runs draw.io's
graph engine from it to hang edge labels on their edges
(`figo/vector/drawio/engine.py`, `docs/drawio.md`). It is
kept here because diagrams.net serves only its current viewer, at an address
without a version: a copy in the package lets every install check offline, at the
same version.

| | |
|---|---|
| Version | 32.7.5 (`EditorUi.VERSION` in the file) |
| Source | https://viewer.diagrams.net/js/viewer-static.min.js, fetched 2026-11-23 |
| SHA-256 | `e6223a15cdd7df2012b618102456360747844c6c7e8f2c7be692bb4b4eea541f` (pinned in `engine.py`) |
| License | Apache License 2.0 (`LICENSE`), © JGraph Ltd; components it bundles keep the notices inside the file |

`drawio-mathjax.min.js` is draw.io's build of MathJax, which the viewer
typesets formulas with; figo points the viewer at it (`DRAW_MATH_URL`), so
formulas are typeset offline too.

| | |
|---|---|
| Version | MathJax 4.1.3, with its fonts |
| Source | https://viewer.diagrams.net/math4/es5/drawio-mathjax.min.js, fetched 2026-11-24 |
| SHA-256 | `335bd61e5213d844d17e28bffa605ab22c7a7189526d07832687f3b93d9c0569` (pinned as `MATHJAX` in `engine.py`) |
| License | Apache License 2.0 (`LICENSE`), © The MathJax Consortium |

To move to a newer viewer or MathJax: download it from its source above,
replace the file, put its version and SHA-256 here and in `VIEWER` or
`MATHJAX` in `engine.py`,
then export a passed pack (`figo export <pack>`) and look at it.
