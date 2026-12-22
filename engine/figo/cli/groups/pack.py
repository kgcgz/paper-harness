"""``figo check``, ``view``, ``decide``, ``export``, and ``favorite``: one pack.

pi shows them as ``/figo-pack <action>``, the pack picked first.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from figo.cli import args as types
from figo.cli.catalog import Action, Arg
from figo.cli.output import fields, show, table
from figo.figure.pack import resolve_pack

PACK = Arg("pack", "Which pack?", source="pack")
HELP = {
    "pack": "one pack: check it, view it, decide on it, export it, keep a favorite, or archive it"
}
ACTIONS = (
    Action("pack", "check", ("check",), "judge the pack's current figure.svg with the gate",
           (PACK,)),
    Action("pack", "view", ("view",), "render the current figure.svg and show it",
           (PACK,)),
    Action("pack", "decide", ("decide",), "accept or reject a figure left for you to decide",
           (PACK, Arg("choice", "Accept or reject it?", options=("accept", "reject")),
            Arg("--note", "Why? (for the report)", required=False)),
           level="confirm", effect="records your decision in the pack and its report; "
           "accepting copies the figure to the pack's --copy-to"),
    Action("pack", "export", ("export",),
           "write the delivered figure's PDF, PNG, and draw.io files again", (PACK,)),
    Action("pack", "favorite", ("favorite",), "keep a pack's image in your style favorites",
           (PACK, Arg("candidate", "Which candidate? (none: the blueprint, else the figure)",
                      source="candidate", required=False)),
           level="confirm", effect="adds the image to preferences/ (style references)"),
    Action("pack", "archive", ("archive",),
           "hide a pack from the picker; its files stay where they are", (PACK,)),
)  # fmt: skip


def register(commands: Any) -> None:
    decide = commands.add_parser("decide", help="accept or reject a delivered figure")
    decide.add_argument("pack", type=Path)
    decide.add_argument("choice", choices=("accept", "reject"))
    decide.add_argument("--note", default="", help="why, for the report")
    decide.add_argument(
        "--copy-to",
        type=types.copy_target,
        help="where to copy an accepted figure (default: the pack's --copy-to)",
    )
    decide.set_defaults(handler=_decide)

    favorite = commands.add_parser(
        "favorite", help="keep a pack's image in your favorites (style references)"
    )
    favorite.add_argument("pack", type=Path)
    favorite.add_argument(
        "candidate",
        nargs="?",
        help="a blueprint candidate such as c1 (default: the blueprint, else the figure)",
    )
    favorite.set_defaults(handler=_favorite)

    export = commands.add_parser(
        "export",
        help="write the delivered figure's exports again (PDF, PNG, draw.io)",
    )
    export.add_argument("pack", type=Path)
    export.set_defaults(handler=_export)

    check = commands.add_parser(
        "check", help="judge the pack's current figure.svg with the gate"
    )
    check.add_argument("pack", type=Path)
    check.set_defaults(handler=_check)

    view = commands.add_parser(
        "view", help="render the pack's current figure.svg and show it"
    )
    view.add_argument("pack", type=Path)
    view.set_defaults(handler=_view)

    archive = commands.add_parser(
        "archive", help="hide a pack from the picker; its files stay where they are"
    )
    archive.add_argument("pack", type=Path)
    archive.set_defaults(handler=_archive)


def _decide(args: argparse.Namespace) -> int:
    from figo.vector import pipeline

    pack = resolve_pack(args.pack)
    copied = pipeline.decide(pack, args.choice, note=args.note, copy_to=args.copy_to)
    outcome = {"pack": str(pack.root), "status": pack.status,
               "copied_to": str(copied) if copied else None, "report": str(pack.report_path)}  # fmt: skip
    show(fields(outcome), outcome)
    return 0


def _favorite(args: argparse.Namespace) -> int:
    from figo.figure.style import add_favorite

    kept = add_favorite(resolve_pack(args.pack), args.candidate)
    show(f"Kept as a favorite: {kept}", {"favorite": str(kept)}, images=[kept])
    return 0


def _export(args: argparse.Namespace) -> int:
    from figo.canvas.render import open_renderer
    from figo.figure.report import write_report
    from figo.vector.export import export_figure

    pack = resolve_pack(args.pack)
    revision = pack.result.get("revision")
    if revision is None:
        raise ValueError(f"{pack.root.name} has no delivered figure to export")
    with open_renderer() as renderer:
        written, warnings = export_figure(pack, renderer, revision)
    pack.update(result={**pack.result, "exports": written, "drawio_warnings": warnings})
    write_report(pack)
    summary = {"pack": str(pack.root), "revision": revision, "exports": written,
               "drawio_warnings": warnings}  # fmt: skip
    lines = [f"Exported revision {revision} of {pack.root.name}: {', '.join(written)}"]
    lines += [f"- draw.io: {w}" for w in warnings]
    show("\n".join(lines), summary)
    return 0


def _check(args: argparse.Namespace) -> int:
    from figo.canvas.render import open_renderer
    from figo.edit.reconstruct import session as reconstruct

    pack = resolve_pack(args.pack)
    if not pack.source_path.is_file():
        raise FileNotFoundError(f"{pack.root.name} has no figure.svg yet")
    if not pack.meta.get("target"):
        raise ValueError(
            f"{pack.root.name} is not a reconstruction: only a figure held to its "
            "original (/figo-edit) has a gate to check"
        )
    with open_renderer() as renderer:
        # Opening the toolkit records the current source as a revision if it changed.
        toolkit = reconstruct.toolkit_for(pack, renderer)
        try:
            verdict = toolkit.final_verdict()
        finally:
            toolkit.close()
    assert verdict.revision is not None  # the figure toolkit judges a recorded revision
    revision = pack.history.get(verdict.revision)
    directory = pack.history.directory(revision.index)
    summary = {
        "pack": str(pack.root),
        "revision": revision.index,
        "browser": revision.summary.get("browser"),
        **verdict.to_dict(limit=40),
        "files": [str(directory / name) for name in revision.files],
    }
    head = f"**Gate {'passed' if verdict.passed else 'failed'}** on revision {revision.index} of {pack.root.name}"
    findings = (
        table(verdict.findings, ["severity", "check", "message"])
        if verdict.findings
        else ""
    )
    render = directory / "render.png"
    show("\n\n".join(filter(None, [head, findings])), summary,
         images=[render] if render.is_file() else [])  # fmt: skip
    return 0 if verdict.passed else 1


def _view(args: argparse.Namespace) -> int:
    from figo.canvas.render import open_renderer
    from figo.utils.io import write_bytes_atomic

    pack = resolve_pack(args.pack)
    if not pack.source_path.is_file():
        raise FileNotFoundError(f"{pack.root.name} has no figure.svg yet")
    source = pack.source_path.read_text(encoding="utf-8")
    with open_renderer() as renderer:
        output = renderer.render_svg(source, base_dir=pack.root, scale=2.0)
    if output.error or output.png is None:
        raise RuntimeError(output.error or "the figure could not be rendered")
    view = pack.state_dir / "view.png"
    write_bytes_atomic(view, output.png)
    show(
        f"Current figure: {view}",
        {"pack": str(pack.root), "view": str(view)},
        images=[view],
    )
    return 0


def _archive(args: argparse.Namespace) -> int:
    from figo.edit.pack import EditPack
    from figo.poster.pack import PosterPack

    # Each task's pack hides from its own picker the same way.
    pack: Any
    if EditPack.is_pack(args.pack):
        pack = EditPack.open(args.pack)
        pack.meta["archived"] = True
        pack.save()
    elif PosterPack.is_pack(args.pack):
        pack = PosterPack.open(args.pack)
        pack.update(archived=True)
    else:
        pack = resolve_pack(args.pack)
        pack.update(archived=True)
    summary = {"pack": str(pack.root), "archived": True}
    show(f"Archived {pack.root.name}; its files are unchanged.", summary)
    return 0
