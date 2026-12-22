"""The reconstruct agent session: one run, held to the original.

The session is the figure task's draw session with a different check context:
no spec, the original's text frozen as ``blueprint/target.json``, and the
fidelity checks. This module builds the toolkit, runs the planner, and records
how faithful the result is; :mod:`figo.edit.reconstruct.pipeline` makes the
figure pack and delivers what the session produced.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from figo.canvas.checks import SCENE_CHECKS
from figo.canvas.render import Renderer
from figo.edit import SKILLS_DIR
from figo.edit.reconstruct import PHASE
from figo.edit.reconstruct.feedback import Residual
from figo.edit.reconstruct.gate import ReconstructContext, measures
from figo.edit.reconstruct.prompts import prompts
from figo.figure.pack import Pack
from figo.figure.session import AgentOptions
from figo.ocr import TextBox, load_ocr
from figo.session.events import Emit
from figo.session.run_record import RunRecord
from figo.session.runner import run_session
from figo.skills import SkillTools, catalog, phase_skills
from figo.utils.images import image_size
from figo.utils.io import sha256
from figo.vector.layout import Scale
from figo.vector.pipeline import CANVAS_WIDTH
from figo.vector.toolkit import FigureToolkit

#: The figure task's scene checks, then the fidelity checks; the blueprint's
#: region warnings stay, as hints of what else looks unlike the original.
CHECKS = (
    *SCENE_CHECKS,
    "text_recall",
    "original_position",
    "original_regions",
    "crop_structure",
    "blueprint_regions",
)


def skills() -> list[Any]:
    """The skills a reconstruction lists: the shared ones and its own."""
    return phase_skills(SKILLS_DIR, PHASE)


def canvas_of(size: tuple[int, int]) -> tuple[int, int]:
    """The canvas, in units, of an image of ``size`` pixels: its aspect ratio."""
    width, height = size
    return CANVAS_WIDTH, max(1, round(CANVAS_WIDTH * height / width))


def target_path(pack: Pack) -> Path:
    return pack.blueprint_dir / "target.json"


def targets(pack: Pack) -> list[TextBox]:
    """The frozen target lines.

    Raises:
        ValueError: If ``target.json`` changed since the pack was made.
    """
    path = target_path(pack)
    if sha256(path.read_bytes()) != pack.meta.get("target", {}).get("sha256"):
        raise ValueError(f"{path} changed after it was frozen")
    return load_ocr(path)


def toolkit_for(
    pack: Pack,
    renderer: Renderer,
    *,
    trace_path: Path | None = None,
    events: Emit | None = None,
) -> FigureToolkit:
    """The figure toolkit, held to the original instead of a spec."""
    size = image_size(pack.blueprint_path)
    scale = Scale.of(size, canvas_of(size))
    lines = [(line.text, scale.box(line.box)) for line in targets(pack)]
    toolkit = FigureToolkit(
        pack=pack, renderer=renderer, paper=None,
        trace_path=trace_path, events=events, checks=CHECKS,
        check_context=ReconstructContext(base_dir=pack.root, lines=lines),
        critic=Residual(pack, canvas_of(size)),
    )  # fmt: skip
    toolkit.add_tool(SkillTools(skills()).read_skill)
    return toolkit


def run(
    pack: Pack,
    agent: AgentOptions,
    renderer: Renderer,
    *,
    events: Emit | None = None,
) -> RunRecord:
    """Run the reconstruct session and record its fidelity; the run record."""
    run_dir = pack.new_run_dir(PHASE)
    toolkit = toolkit_for(
        pack, renderer, trace_path=run_dir / "trace.jsonl", events=events
    )
    try:
        size = image_size(pack.blueprint_path)
        system, user = prompts(pack, canvas_of(size))
        record = run_session(
            phase=PHASE,
            workdir=pack.root,
            history=pack.history,
            run_dir=run_dir,
            toolkit=toolkit,
            planner=agent.planner_for(pack, run_dir, PHASE),
            system_prompt="\n\n".join(filter(None, [system, catalog(skills())])),
            user_message=user,
            events=events,
        )
        # How faithful the figure came out, for the report.
        measured = toolkit.measure(pack.read_source(), rasterize=True, overlay=False)
        if measured.scene is not None:
            context = toolkit.check_context
            context.render = measured.png
            pack.update(fidelity=measures(measured.scene, context))
    finally:
        toolkit.close()
    return record
