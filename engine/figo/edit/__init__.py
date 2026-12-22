"""Editing an existing image (``docs/edit.md``), apart from the figure task.

Revise stage, inner to outer:

- :mod:`~figo.edit.pack`: the edit pack, its versions and rounds.
- :mod:`~figo.edit.revise`: the revise stage, from the request to a checked
  repaint (its plan, tools, prompts, session, canvas, gate, pipeline, models).
- :mod:`~figo.edit.rounds`: the rounds with the user.
- :mod:`~figo.edit.pipeline`: the flow: whether to edit, reconstruct, or both.

Reconstruct stage:

- :mod:`~figo.edit.reconstruct`: the image redrawn as SVG, with no spec
  (its gate, prompts, session, and pipeline).
"""

from pathlib import Path

from figo.session.events import Emit

#: The skills of the edit sessions (``edit-plan``, ``reconstruct-figure``).
SKILLS_DIR = Path(__file__).resolve().parent / "skills"

__all__ = ["SKILLS_DIR", "Emit"]
