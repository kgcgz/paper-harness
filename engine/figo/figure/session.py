"""The figure task's agent sessions: the spec session, then the style session.

Each session gets its toolkit, its prompts with the phase's skills, and a
planner, and leaves its run record in the pack. What runs when is the
pipeline's (:mod:`figo.figure.pipeline`); the reconstruction reuses
:class:`AgentOptions` for its own session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from figo.ask import Asker
from figo.figure.pack import Pack
from figo.figure.prompts import spec_prompts, style_prompts, with_skills
from figo.figure.spec import FigureSpec
from figo.figure.spec_tools import SpecTools
from figo.figure.style_tools import StyleTools
from figo.fonts import tex_available
from figo.imagegen import ImageSettings
from figo.library.store import Library
from figo.planner.base import Planner, build_planner
from figo.session.events import Emit
from figo.session.run_record import RunRecord
from figo.session.runner import run_session


@dataclass(frozen=True)
class AgentOptions:
    """How the sessions run; from the command line."""

    #: Give the agent a shell (``--allow-bash``); the harness cannot guard it.
    allow_bash: bool = False
    #: Who answers the spec session's clarifying questions and picks the
    #: blueprint; ``None`` runs without the ``ask_user`` tool and takes the
    #: best-screened candidate. A live object, so not a command-line value.
    asker: Asker | None = field(default=None, compare=False)

    def planner_for(self, pack: Pack, run_dir: Path, phase: str) -> Planner:
        # The spec and style sessions research the web (the `web-research`
        # skill): related papers and their figures show how to draw the method.
        # Their own tools are guarded; the spec session's shell is not, and the
        # spec's freeze hash still catches a rewrite.
        return build_planner(
            cwd=pack.root,
            run_dir=run_dir,
            phase=phase,
            allow_bash=self.allow_bash or phase == "spec",
            allow_web=phase in ("spec", "style"),
        )


def write_spec(
    pack: Pack,
    agent: AgentOptions,
    images: ImageSettings,
    *,
    events: Emit | None = None,
) -> RunRecord:
    """The spec session: the agent reads the inputs, asks what only you know, and submits the spec."""
    paper = pack.paper()
    run_dir = pack.new_run_dir("spec")
    toolkit = SpecTools(
        pack=pack,
        paper=paper,
        asker=agent.asker,
        images=images,
        trace_path=run_dir / "trace.jsonl",
        events=events,
    )
    try:
        system, user = spec_prompts(
            pack,
            paper,
            may_ask=agent.asker is not None,
            formulas=tex_available(),
            images=images,
        )
        planner = agent.planner_for(pack, run_dir, "spec")
        record = run_session(
            phase="spec",
            workdir=pack.root,
            history=pack.history,
            run_dir=run_dir,
            toolkit=toolkit,
            planner=planner,
            system_prompt=with_skills(system, "spec"),
            user_message=user,
            events=events,
        )
    finally:
        toolkit.close()
    pack.record_session(record)
    return record


def write_style(
    pack: Pack,
    spec: FigureSpec,
    agent: AgentOptions,
    images: ImageSettings,
    *,
    events: Emit | None = None,
) -> RunRecord:
    """The style session: each direction's set of library figures and the style it shares."""
    run_dir = pack.new_run_dir("style")
    toolkit = StyleTools(
        pack=pack,
        library=Library.default(),
        own_paper=pack.paper().title,
        directions=images.directions,
        trace_path=run_dir / "trace.jsonl",
        events=events,
    )
    try:
        system, user = style_prompts(pack, spec, directions=images.directions)
        record = run_session(
            phase="style",
            workdir=pack.root,
            history=pack.history,
            run_dir=run_dir,
            toolkit=toolkit,
            planner=agent.planner_for(pack, run_dir, "style"),
            system_prompt=with_skills(system, "style"),
            user_message=user,
            events=events,
        )
    finally:
        toolkit.close()
    pack.record_session(record)
    return record
