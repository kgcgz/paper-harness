"""The edit flow: how to edit, the revise rounds, and the SVG reconstruction.

``/figo-edit`` asks once what to do with the image: edit it with the image
model, redraw it as SVG, or both. The rounds of edits are
:mod:`figo.edit.rounds`; this module owns the choice and the order, so the CLI
only builds the pack, the pi bridge, and the summary.
"""

from __future__ import annotations

from functools import partial
from typing import Any

from figo.ask import Asker, Brief, Question
from figo.edit.pack import EditPack
from figo.session.events import enter, leave, plan

#: What ``/figo-edit`` does to the image, asked first.
EDIT, SVG, BOTH = (
    "Edit the image",
    "Reconstruct it as SVG, no edits",
    "Edit it, then reconstruct the result as SVG",
)  # fmt: skip


#: How ``edit.json`` stores the choice, so a resumed run does not ask again.
STORED = {EDIT: "edit", SVG: "svg", BOTH: "both"}


def ask_mode(asker: Asker | None) -> str:
    """Whether to edit, reconstruct, or both; :data:`EDIT` without an asker."""
    if asker is None:
        return EDIT
    options = [EDIT, SVG, BOTH]
    answer = asker.ask(
        Question(
            id="q-mode", question="What do you want to do with this image?",
            why="Editing changes it with the image model, round by round; "
            "reconstructing redraws it as editable SVG.",
            options=options, reply="options",
        ),
        accepted=Brief(),
    )  # fmt: skip
    return options[answer.option] if answer.option is not None else EDIT


def run(
    pack: EditPack,
    *,
    asker: Asker | None,
    events: Any = None,
    svg_only: bool = False,
    request: str | None = None,
) -> dict[str, Any]:
    """Do what the user chose; the summary the CLI shows.

    The choice is asked once per pack and kept in ``edit.json``; it is asked
    again when only reconstructing was chosen and the latest version's
    reconstruction already passed, since redoing it would change nothing.
    ``svg_only`` reconstructs this once and keeps the stored choice.
    """
    stored = {name: mode for mode, name in STORED.items()}.get(
        pack.meta.get("mode", "")
    )
    if stored == SVG and pack.reconstructed():
        stored = None
    if svg_only:
        mode = SVG
    else:
        mode = stored or ask_mode(asker)
        if pack.meta.get("mode") != STORED[mode]:
            pack.meta["mode"] = STORED[mode]
            pack.save()
    summary: dict[str, Any] = {"pack": str(pack.root)}
    plan(
        events,
        {EDIT: ["edit"], SVG: ["reconstruct"], BOTH: ["edit", "reconstruct"]}[mode],
    )
    if mode in (EDIT, BOTH):
        enter(events, "edit")
        try:
            summary.update(_revise(pack, asker, events, request))
            summary["status"] = "edited" if summary.get("kept") else "no edits kept"
        finally:
            leave(events, "edit")
    if mode in (SVG, BOTH):
        enter(events, "reconstruct")
        try:
            summary.update(_reconstruct(pack, events))
            summary["status"] = summary.get("svg_status") or "reconstructed"
        finally:
            leave(events, "reconstruct")
    return summary


def _revise(
    pack: EditPack, asker: Asker | None, events: Any, request: str | None
) -> dict[str, Any]:
    """The rounds of edits; what they kept."""
    from figo.edit import rounds
    from figo.edit.revise.models import EditSettings
    from figo.edit.revise.session import plan_session
    from figo.planner.pi import consult

    if asker is None:
        raise ValueError("editing needs an asker to put the user's questions to")
    settings = EditSettings.from_config()  # a broken config fails before any request
    kept = rounds.run(
        pack, settings, partial(consult, title="Edit check"), asker,
        plan_session(pack, asker, events=events), request=request, events=events,
    )  # fmt: skip
    return {"kept": kept, "image": str(pack.current)}


def _reconstruct(pack: EditPack, events: Any) -> dict[str, Any]:
    """The current version as SVG; where it ended."""
    from figo.canvas.render import open_renderer
    from figo.edit.reconstruct import pipeline as reconstruct
    from figo.figure.session import AgentOptions

    svg = reconstruct.svg_pack(pack)
    agent = AgentOptions()
    with open_renderer() as renderer:
        reconstruct.reconstruct(svg, agent, renderer, events=events)
    result = svg.result
    return {
        "svg_pack": str(svg.root),
        "svg_status": result["status"],
        "figure": str(svg.source_path),
        "exports": [str(svg.root / name) for name in result["exports"]],
        "report": str(svg.report_path),
        "gate": {"passed": result["verdict"]["passed"],
                 "counts": result["verdict"].get("counts")},
        "findings": [
            item["message"] for item in result["verdict"].get("findings", [])[:3]
        ],
    }  # fmt: skip
