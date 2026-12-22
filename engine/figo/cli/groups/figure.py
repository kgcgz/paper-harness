"""``figo new``, ``figo resume``, and ``figo status``: run or inspect a pack.

pi runs ``new`` and ``resume`` as ``/figo-paper`` (figo then speaks the bridge
protocol, see :mod:`figo.planner.pi`); a terminal cannot run those. ``status``
is read-only and works anywhere. Exit codes report the environment's judgement,
never the agent's claim: 0 when the figure passed the gate (or the run stopped
after the spec as asked), 1 otherwise.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from figo.ask import Asker, DefaultAsker
from figo.canvas.render import Renderer, open_renderer
from figo.cli import args as types
from figo.cli.catalog import Action
from figo.cli.output import fields, show
from figo.figure import pipeline
from figo.figure.pack import Pack, Project, resolve_pack
from figo.figure.session import AgentOptions
from figo.figure.style import MAX_REFERENCES, builtin_styles
from figo.fonts import DEFAULT_FONT, FONT_SETS
from figo.imagegen import ImageSettings
from figo.utils.config import load_config
from figo.utils.extras import FIGURE_RUN, require
from figo.utils.logging import setup_logging

HELP: dict[str, str] = {}
ACTIONS: tuple[Action, ...] = ()


def register(commands: Any) -> None:
    new = commands.add_parser(
        "new", help="draw a method figure for a paper (PDF, arXiv, LaTeX) or an idea"
    )
    new.add_argument(
        "input",
        # A string, not a Path: an arXiv ID is not a file, and ``classify_input``
        # decides which it is (a path that exists always wins).
        help="a paper PDF, an arXiv ID or URL (2605.11987), a LaTeX project "
        "(a folder, .zip, .tar.gz, or .tex), an idea as .md or .txt, or an "
        "existing project with --figure",
    )
    group = new.add_argument_group("figure")
    sketch = group.add_mutually_exclusive_group()
    sketch.add_argument(
        "--sketch", type=Path, help="your preliminary drawing (PNG or JPEG)"
    )
    sketch.add_argument(
        "--sketch-figure",
        metavar="NAME",
        help="use this figure of the paper as the sketch, e.g. 'Fig. 2'",
    )
    group.add_argument(
        "--figure",
        metavar="NAME",
        help="add this figure to an existing project; give the project folder as input",
    )
    group.add_argument(
        "--spec", type=Path, help="a figure_spec.json you wrote; skips the spec session"
    )
    group.add_argument(
        "--width-cm",
        type=types.positive,
        default=17.5,
        help="printed width (default 17.5)",
    )
    group.add_argument(
        "--aspect",
        type=types.aspect,
        help="width/height, e.g. 16:9; one of [image] aspects in config.toml "
        "(default: [image] aspect, else you are asked)",
    )
    group.add_argument("--style", default="", help="one line about the wanted style")
    group.add_argument(
        "--ref",
        action="append",
        default=[],
        metavar="FILE",
        help="a style reference image (PNG, JPEG, or paper.pdf#PAGE); repeat for "
        f"more, at most {MAX_REFERENCES} are used",
    )
    group.add_argument(
        "--style-preset",
        choices=list(builtin_styles()),
        help="a built-in style, used without references and favorites",
    )
    group.add_argument(
        "--copy-to",
        type=types.copy_target,
        help="copy the figure here once it passes or you accept it (.pdf, .png, or .svg)",
    )
    group.add_argument(
        "--font",
        choices=list(FONT_SETS),
        help=f"font set for formulas (default: {DEFAULT_FONT})",
    )
    run = new.add_argument_group("run")
    run.add_argument(
        "--mask",
        type=types.mask,
        metavar="PAGE:L,T,R,B",
        help="hide this region of the paper before anyone sees it, e.g. its own "
        "figure when redrawing it from scratch (fractions of the page)",
    )
    run.add_argument(
        "--pack",
        type=Path,
        help="pack directory (default: a new one under <home>/packs)",
    )
    _run_options(run)
    new.set_defaults(handler=_new, runs_in_pi=True)

    resume = commands.add_parser("resume", help="continue a pack that stopped")
    resume.add_argument("pack", type=Path)
    _run_options(resume)
    resume.set_defaults(handler=_resume, runs_in_pi=True)

    status = commands.add_parser(
        "status", help="show where a pack stands, without running it"
    )
    status.add_argument("pack", type=Path)
    status.set_defaults(handler=_status)


def _run_options(parser: Any) -> None:
    """Options of commands that run agent sessions."""
    parser.add_argument(
        "--stop-after-spec",
        action="store_true",
        help="stop once the spec is frozen, to review it",
    )
    parser.add_argument(
        "--stop-after-style",
        action="store_true",
        help="stop once every layout direction has its set of exemplars and style",
    )
    parser.add_argument(
        "--stop-after-candidates",
        action="store_true",
        help="stop once the blueprint candidates are drawn, to pick one later "
        "(the next run asks, without drawing them again)",
    )
    parser.add_argument(
        "--allow-bash",
        action="store_true",
        help="give every session a shell, not only the spec session (which always "
        "has one for web research); the harness cannot guard it",
    )
    parser.add_argument(
        "--no-ask",
        action="store_true",
        help="answer the clarifying questions with their defaults instead of asking",
    )


def _agent(args: argparse.Namespace, pack: Pack | None = None) -> AgentOptions:
    """The agent options; ``pack`` is the pack a resumed run continues."""
    # A resumed run with no question left asks nothing.
    no_ask = args.no_ask or (pack is not None and pack.settled)
    return AgentOptions(
        allow_bash=args.allow_bash,
        asker=_asker(args, no_ask),
    )


def _asker(args: argparse.Namespace, no_ask: bool) -> Asker | None:
    """Who answers the spec session's questions and picks the blueprint.

    The user, in pi's dialogs; ``--no-ask`` takes every default instead.
    """
    from figo.planner.pi import BridgeAsker

    return DefaultAsker() if no_ask else BridgeAsker()


def _new(args: argparse.Namespace) -> int:
    # A missing extra or a broken config.toml fails now, not after a paid session.
    require(FIGURE_RUN, "a figure run")
    config = load_config()
    images = ImageSettings.from_config(config)
    options = pipeline.figure_options(
        config,
        aspect=args.aspect,
        font=args.font,
        style_preset=args.style_preset,
        width_cm=args.width_cm,
        style=args.style,
        copy_to=str(args.copy_to) if args.copy_to else None,
    )
    agent = _agent(args)
    with open_renderer() as renderer:
        path = Path(args.input).expanduser()
        if Project.is_project(path):
            if not args.figure:
                raise ValueError(
                    "this is a project; add a figure with --figure NAME, "
                    "or use /figo-edit for its current figure"
                )
            if args.pack is not None:
                raise ValueError(
                    "--pack cannot be used with a project; its figures are fixed"
                )
            if args.mask is not None:
                raise ValueError("--mask cannot be used with an existing project")
            pack = pipeline.add_figure(
                Project.open(path),
                figure=args.figure,
                options=options,
                sketch=args.sketch,
                sketch_figure=args.sketch_figure,
                spec=args.spec,
                references=args.ref,
            )
        else:
            if args.figure:
                raise ValueError("--figure needs an existing project as input")
            pack = pipeline.create_pack(
                args.input,
                options=options,
                sketch=args.sketch,
                sketch_figure=args.sketch_figure,
                spec=args.spec,
                mask=args.mask,
                root=args.pack,
                references=args.ref,
            )
        return _run(args, pack, agent, renderer, images)


def _resume(args: argparse.Namespace) -> int:
    require(FIGURE_RUN, "a figure run")
    images = ImageSettings.from_config(load_config())
    pack = resolve_pack(args.pack)
    agent = _agent(args, pack)
    with open_renderer() as renderer:
        return _run(args, pack, agent, renderer, images)


def _status(args: argparse.Namespace) -> int:
    """Read-only: the same progress a resume would show, plus the delivery."""
    pack = resolve_pack(args.pack)
    progress = pipeline.progress(pack)
    result = pack.result
    verdict = result.get("verdict") or {}
    info: dict[str, Any] = {
        "pack": str(pack.root),
        "status": pack.status,
        "next": progress["next"],
        "sessions": progress["sessions"],
        "brief": progress.get("brief"),
        "blueprint": progress.get("blueprint"),
        "render": progress.get("render"),
        "spec": str(pack.spec_path) if pack.spec_path.is_file() else None,
        "report": str(pack.report_path) if pack.report_path.is_file() else None,
        "figure": str(pack.source_path) if pack.source_path.is_file() else None,
        "exports": [str(pack.root / name) for name in result.get("exports") or []],
        "gate": verdict.get("passed"),
        "findings": [item.get("message") for item in verdict.get("findings") or []][:3],
        "log": str(pack.state_dir / "figo.log"),
        "pi_session": pack.meta.get("pi_session"),
        "archived": bool(pack.meta.get("archived")),
    }
    show(fields(info), info)
    return 0


def _run(
    args: argparse.Namespace,
    pack: Pack,
    agent: AgentOptions,
    renderer: Renderer,
    images: ImageSettings,
) -> int:
    # From here on the pack keeps its own log, appended across commands.
    setup_logging(args.log_level, pack.state_dir / "figo.log")
    # The run's events and outcome go to the extension.
    from figo.planner.pi import connect

    bridge = connect()
    # The extension shows where the pack stands and names the pi session it
    # runs in; a later `/figo-paper <pack>` goes back to that session.
    reply = bridge.request(
        "pack", {"pack": str(pack.root), "progress": pipeline.progress(pack)}
    )
    if session := (reply or {}).get("session_file"):
        pack.update(pi_session=session)
    try:
        status = pipeline.run(
            pack,
            agent,
            renderer=renderer,
            stop_after_spec=args.stop_after_spec,
            stop_after_style=args.stop_after_style,
            stop_after_candidates=args.stop_after_candidates,
            images=images,
            events=bridge.event if bridge else None,
        )
    except KeyboardInterrupt:
        # The pack keeps what it reached (answers, spec, revisions), so the
        # next step is a command to paste, not a traceback.
        summary = {"pack": str(pack.root), "status": pack.status, "interrupted": True,
                   "next": f'`/figo-paper "{pack.root}"` continues from here'}  # fmt: skip
        show(fields(summary), summary)
        return 130
    summary = _summary(pack, status)
    if bridge is not None:
        bridge.notify("summary", summary)
    show(fields(summary), summary)
    return 0 if status in ("passed", "blueprint_ready", "spec_ready") else 1


def _summary(pack: Pack, status: str) -> dict[str, Any]:
    """Where a run ended and what to do next."""
    summary: dict[str, Any] = {
        "pack": str(pack.root),
        "status": status,
        "elapsed_s": round(sum(s.get("elapsed_s") or 0 for s in pack.sessions), 1),
        "cost_usd": round(sum(s.get("cost_usd") or 0 for s in pack.sessions), 4),
    }
    if status == "new":
        summary["error"] = (
            f"the spec session ended without a frozen spec; see {pack.runs_dir}. "
            f'`/figo-paper "{pack.root}"` tries again.'
        )
    elif status == "spec_ready":
        summary["next"] = (
            f"review {pack.spec_path.name} (edit it if needed), then run "
            f'`/figo-paper "{pack.root}"`'
        )
    elif status == "blueprint_ready":
        target = pack.project_root or pack.root
        summary.update(
            report=str(pack.report_path),
            blueprint=pack.chosen,
            image=str(pack.blueprint_path),
            next=f'`/figo-edit "{target}"` reconstructs the blueprint as SVG',
        )
    else:
        result = pack.result
        verdict = result["verdict"]
        summary.update(
            report=str(pack.report_path),
            figure=str(pack.source_path),
            exports=[str(pack.root / name) for name in result["exports"]],
            gate={"passed": verdict["passed"], "counts": verdict.get("counts")},
            agent_finish=(result["agent_finish"] or {}).get("status"),
            blueprint=pack.chosen,
            copied_to=result["copied_to"],
            findings=[item["message"] for item in verdict.get("findings", [])[:3]],
        )
        if status == "needs_decision":
            summary["next"] = (
                f'read the report, then `/figo-pack decide "{pack.root}" accept` (or reject)'
            )
    return summary
