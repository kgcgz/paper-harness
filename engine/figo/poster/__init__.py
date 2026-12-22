"""The poster task (design §18). Ported in part from ResearchStudio-Reel's
paper2poster and paper2assets (MIT, github.com/microsoft/ResearchStudio),
held to Figo's rules:
the browser measures, findings name the card and the amount, and every
threshold lives in :mod:`figo.poster.limits`.

Shared by both phases, at the root:

- :mod:`~figo.poster.pack`: the poster pack (``packs/poster/<name>/``), and
  every read and write of it.
- :mod:`~figo.poster.spec`: the frozen poster spec and header.
- :mod:`~figo.poster.crops`: a paper's figures cropped from its PDF pages.
- :mod:`~figo.poster.templates`: the template parts and the candidates shown
  to the user.
- :mod:`~figo.poster.compile`: the page from the template, fragments, levers.
- :mod:`~figo.poster.measure`: how full each card is, measured in the browser.
- :mod:`~figo.poster.gate`: the findings, from measurements, lint, and spec.
- :mod:`~figo.poster.pipeline`: from a paper to a printed poster.

The two agent phases:

- :mod:`~figo.poster.brief`: the user's answers, then the frozen spec.
- :mod:`~figo.poster.style`: each library layout's set of real posters and the
  look they share, and the user's reference pick.
- :mod:`~figo.poster.fill`: the cards filled until the gate passes, with the
  faithfulness review (:mod:`~figo.poster.fill.review`).
"""

from pathlib import Path

#: The poster task's skills (``read-poster``, the phases' own).
SKILLS = Path(__file__).resolve().parent / "skills"
