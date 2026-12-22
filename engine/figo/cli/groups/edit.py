"""``figo edit``: edit an image (``docs/edit.md``); ``figo editer``: its models.

``figo edit <image | edit pack>`` asks whether to edit, reconstruct as SVG,
or both; edits plan each round in an agent session and ask the user and pi's
model as they go, so it runs under pi (``/figo-edit``) and has no
catalog action. ``figo editer show|use`` lists and switches the
``[[edit.models]]`` entries like ``figo image`` does the blueprint's.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from figo.cli.catalog import Action, Arg
from figo.cli.groups.image import entries, switch
from figo.cli.output import fields, show, table
from figo.figure.pack import Pack, Project
from figo.utils.config import packs_dir
from figo.utils.extras import EDIT_RUN, require
from figo.utils.logging import setup_logging

HELP = {"Editer": "the image models that edit images: show, switch"}
ACTIONS = (
    Action("Editer", "show", ("editer", "show"),
           "the edit models in config.toml, which edit, and whether the settings hold"),
    Action("Editer", "use", ("editer", "use"),
           "choose the image models that edit images",
           (Arg("models", "Which models edit?", source="edit-model", many=True),),
           level="confirm", effect="rewrites config.toml: the chosen [[edit.models]] "
           "entries edit, the others get enabled = false"),
)  # fmt: skip


def register(commands: Any) -> None:
    edit = commands.add_parser(
        "edit", help="edit an image with an image model (in pi: /figo-edit)"
    )
    edit.add_argument(
        "input",
        type=Path,
        help="a PNG or JPEG, an edit pack, or a paper project / figure pack",
    )
    edit.add_argument(
        "--request",
        help="the first round's request, e.g. \"make the 'Encoder' box light blue\"",
    )
    edit.add_argument(
        "--svg-only",
        action="store_true",
        help="reconstruct the image as SVG without editing it, asking nothing",
    )
    edit.add_argument(
        "--pack",
        type=Path,
        help="where the new edit pack goes (default: packs/<date>-edit-<name>)",
    )
    edit.set_defaults(handler=_edit, runs_in_pi=True)

    editer = commands.add_parser(
        "editer", help="the image models that edit images: show, use"
    )
    steps = editer.add_subparsers(dest="action", required=True)
    steps.add_parser("show", help="the configured edit models and which edit")
    use = steps.add_parser("use", help="choose the models that edit")
    use.add_argument(
        "models",
        nargs="+",
        help="model names or entry numbers (see `figo editer show`)",
    )
    editer.set_defaults(handler=_editer)  # fmt: skip


def _edit(args: argparse.Namespace) -> int:
    from figo.edit.pack import EditPack

    require(EDIT_RUN, "an edit")
    source_pack: Pack | None = None
    project = Project.for_path(args.input)
    if project is not None:
        figure = project.current
        if figure is None:
            raise ValueError(f"the project has no figure yet: {project.root}")
        source_pack = Pack.open(project.figure_root(figure["id"]))
    elif Pack.is_pack(args.input):
        source_pack = Pack.open(args.input)
    if source_pack is not None:
        if not source_pack.blueprint_path.is_file():
            raise ValueError(f"the figure has no chosen blueprint: {source_pack.root}")
        edit_root = source_pack.root / "edits"
        pack = (
            EditPack.open(edit_root)
            if EditPack.is_pack(edit_root)
            else EditPack.create_from_figure(source_pack, packs_dir(), root=edit_root)
        )
    elif EditPack.is_pack(args.input):
        pack = EditPack.open(args.input)
    elif (
        args.input.suffix.lower() in (".png", ".jpg", ".jpeg") and args.input.is_file()
    ):
        pack = EditPack.create(args.input, packs_dir("edit"), args.pack)
    else:
        raise ValueError(
            "give a PNG or JPEG file, an edit pack, or a paper project / "
            f"figure pack: {args.input}"
        )
    setup_logging(args.log_level, pack.state_dir / "figo.log")
    from figo.edit.pipeline import run as run_edit
    from figo.planner.pi import BridgeAsker, connect

    bridge, asker = connect(), BridgeAsker()
    # The extension shows where the pack stands and names the pi session it
    # runs in; a later `/figo-edit <pack>` goes back to that session.
    reply = bridge.request(
        "pack", {"pack": str(pack.root), "progress": pack.progress()}
    )
    if session := (reply or {}).get("session_file"):
        pack.meta["pi_session"] = session
        pack.save()
    events = bridge.event
    summary = run_edit(
        pack,
        asker=asker,
        events=events,
        svg_only=args.svg_only or source_pack is not None,
        request=args.request,
    )
    # What going on with the pack does, given the kept choice (the flow asks
    # again once only reconstructing is chosen and it passed).
    summary["next"] = f'`/figo-edit "{pack.root}"` ' + (
        "goes on with the reconstruction"
        if pack.meta.get("mode") == "svg" and not pack.reconstructed()
        else "edits it further"
    )
    if bridge is not None:
        bridge.notify("summary", summary)
    show(fields(summary), summary, images=[pack.current])
    return 0 if summary.get("svg_status", "passed") == "passed" else 1


def _editer(args: argparse.Namespace) -> int:
    from figo.edit.revise.models import EditSettings

    if args.action == "use":
        switch(args.models, "edit", EditSettings.from_config)
    rows = [{**row, "edits": row["draws"]} for row in entries(table="edit")]
    try:
        settings = EditSettings.from_config()
        status, models = "ok", ", ".join(m.model for m in settings.models)
    except ValueError as exc:
        status, models = f"fails: {exc}", None
    markdown = "\n\n".join([
        table(rows, ["number", "model", "api", "base_url", "key", "edits"]),
        fields({"settings": status, "edits with": models}),
    ])  # fmt: skip
    # A failing setting is part of the report, not a failed command.
    show(markdown, {"models": rows, "settings": status})
    return 0
