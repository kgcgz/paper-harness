"""``figo poster``: the poster task (design §18).

``figo poster new <paper>`` makes a poster pack for a paper (a PDF, an arXiv
ID, a LaTeX project, or an existing paper project) and runs it: the brief
session, the template the user picks, the fill session, and the PDF.
``figo poster resume <pack>`` goes on where a pack stopped. Both need pi's
agent and dialogs, so they run under pi (``/figo-poster``) and have no catalog
action. ``figo poster print <pack>`` prints a pack's current poster to PDF.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from figo.cli.output import fields, show
from figo.utils.extras import POSTER_RUN, require
from figo.utils.logging import setup_logging

HELP: dict[str, str] = {}
ACTIONS: tuple = ()


def register(commands: Any) -> None:
    poster = commands.add_parser("poster", help="the poster task (in pi: /figo-poster)")
    steps = poster.add_subparsers(dest="action", required=True)
    new = steps.add_parser("new", help="make a poster of a paper")
    new.add_argument(
        "input",
        help="a paper PDF, an arXiv ID, a LaTeX project, or a paper project folder",
    )
    _ask_flag(new)
    new.set_defaults(handler=_new, runs_in_pi=True)
    resume = steps.add_parser("resume", help="go on with a poster pack")
    resume.add_argument("pack", type=Path, help="the poster pack folder")
    _ask_flag(resume)
    resume.set_defaults(handler=_resume, runs_in_pi=True)
    printed = steps.add_parser(
        "print", help="print a poster pack's current poster to PDF"
    )
    printed.add_argument("pack", type=Path, help="the poster pack folder")
    printed.set_defaults(handler=_print)


def _ask_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--no-ask",
        action="store_true",
        help="take every default (questions, template) instead of asking",
    )


def _new(args: argparse.Namespace) -> int:
    from figo.planner.pi import connect
    from figo.poster.pipeline import create_pack

    require(POSTER_RUN, "a poster run")
    # The bridge is open before the pack exists, so preparing the paper shows
    # its steps in pi instead of sitting at "preparing the paper".
    bridge = connect()
    events = bridge.event if bridge is not None else None
    return _run(args, create_pack(args.input, events=events), bridge=bridge)


def _resume(args: argparse.Namespace) -> int:
    from figo.poster.pack import PosterPack

    require(POSTER_RUN, "a poster run")
    return _run(args, PosterPack.open(args.pack))


def _run(args: argparse.Namespace, pack: Any, bridge: Any = None) -> int:
    from figo.ask import DefaultAsker
    from figo.canvas.render import open_renderer
    from figo.planner.pi import BridgeAsker, connect
    from figo.poster import pipeline

    setup_logging(args.log_level, pack.root / "figo.log")
    bridge = bridge or connect()
    # The extension names the pi session this pack runs in; a later
    # `/figo-poster <pack>` goes back to it.
    reply = bridge.request(
        "pack", {"pack": str(pack.root), "progress": pipeline.progress(pack)}
    )
    if session := (reply or {}).get("session_file"):
        pack.update(pi_session=session)
    asker = DefaultAsker() if args.no_ask else BridgeAsker()
    try:
        with open_renderer() as renderer:
            status = pipeline.run(
                pack, asker=asker, renderer=renderer, events=bridge.event
            )
    except KeyboardInterrupt:
        summary = {"pack": str(pack.root), "status": pack.status, "interrupted": True,
                   "next": f'`/figo-poster "{pack.root}"` continues from here'}  # fmt: skip
        show(fields(summary), summary)
        return 130
    summary = pipeline.summary(pack, status)
    bridge.notify("summary", summary)
    picture = Path(summary.get("poster", ""))
    show(fields(summary), summary, images=[picture] if picture.is_file() else [])
    return 0 if status == "passed" else 1


def _print(args: argparse.Namespace) -> int:
    from figo.canvas.render import open_renderer
    from figo.poster.pack import PosterPack
    from figo.poster.pipeline import print_page

    pack = PosterPack.open(args.pack)
    with open_renderer() as renderer:
        output = print_page(pack, renderer)
    if output.error:
        raise ValueError(f"printing failed: {output.error}")
    summary = {
        "pdf": str(pack.pdf),
        "pages": len(output.pages),
        "fits": output.fits_canvas(),
    }
    show(fields(summary), summary)
    return 0 if output.fits_canvas() else 1
