"""An edit session with the user: rounds of request, plan, drawing, choice.

Each round asks for the user's request in an input box (``undo`` undoes the
last kept edit; an empty answer finishes), plans it with the user
(:mod:`figo.edit.revise.session`), draws the edit from the confirmed plan
(:mod:`figo.edit.revise.pipeline`), and keeps it as the next version if the user says
so. When it failed the checks, the user may keep it anyway, discard it, have
it planned again with what went wrong, or type a correction; the last two
start a new round. Every round's outcome lands in ``edit.json``. A run that
stopped after a plan was confirmed but before anything was drawn (the image
model failed) offers that plan again when it resumes.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import httpx

from figo.ask import Asker, Brief, Question
from figo.edit import Emit
from figo.edit.pack import EditPack, RoundRecord
from figo.edit.revise import pipeline
from figo.edit.revise.models import EditSettings
from figo.edit.revise.pipeline import Edit
from figo.edit.revise.plan import Plan, load_plan
from figo.edit.revise.session import Planner
from figo.planner.base import Consult
from figo.utils.images import open_rgb

#: Typed instead of a request: undo the last edit; finish.
UNDO_WORDS, FINISH_WORDS = {"undo"}, {"done", "finish", "quit"}
FINISH, UNDO, KEEP, KEEP_ANYWAY, DISCARD, REPLAN = (
    "Finish editing", "Undo the last edit", "Keep it", "Keep it anyway",
    "Discard this edit", "Plan it again with what went wrong",
)  # fmt: skip
#: A resumed run's choice for a round whose confirmed plan drew nothing.
REDRAW, DROP = "Draw the confirmed plan again", "Drop it"


def run(
    pack: EditPack,
    settings: EditSettings,
    consult: Consult,
    asker: Asker,
    plan: Planner,
    *,
    request: str | None = None,
    events: Emit | None = None,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Edit until the user finishes; the number of versions kept.

    ``request`` stands for the first round's answer. Without one, a round
    whose confirmed plan drew nothing (:meth:`EditPack.unfinished_round`) is
    offered first: drawn again from that plan, or dropped.
    """
    draw = _Drawing(pack, settings, consult, asker, plan, events, transport)
    kept = 0
    if request is None and (unfinished := pack.unfinished_round()) is not None:
        gained, request = draw.pick_up(unfinished)
        kept += gained
    while True:
        text = request if request is not None else _request(asker, pack)
        request = None
        if text is None:
            return kept
        if text == UNDO:
            if pack.undo():
                kept -= 1
                _show(events, pack, "undone")
            continue
        folder = pack.new_round()
        if events:
            events("stage", {"stage": "planning the edit"})
        confirmed = plan(folder, text, draw.history())
        if confirmed is None:
            pack.record_round(folder, request=text, status="cancelled")
            continue
        gained, request = draw.finish(folder, text, confirmed)
        kept += gained


class _Drawing:
    """A round from its confirmed plan on: drawing, one replan, the choice."""

    def __init__(
        self,
        pack: EditPack,
        settings: EditSettings,
        consult: Consult,
        asker: Asker,
        plan: Planner,
        events: Emit | None,
        transport: httpx.BaseTransport | None,
    ) -> None:
        self.pack, self.settings, self.consult = pack, settings, consult
        self.asker, self.plan, self.events, self.transport = (
            asker,
            plan,
            events,
            transport,
        )

    def history(self) -> list[str]:
        """The kept edits' summaries, oldest first."""
        return [v["summary"] for v in self.pack.versions[1:] if v.get("summary")]

    def pick_up(self, unfinished: Path) -> tuple[int, str | None]:
        """Offer a round whose confirmed plan drew nothing: draw it again in a
        new round, or drop it. What it kept, and the next request if any."""
        pack = self.pack
        text = pack.request_of(unfinished)
        answer = self.asker.ask(
            Question(
                id="q-resume",
                question=f"Round {unfinished.name} was confirmed but drew nothing: {text}",
                why="Drawing again reuses the plan you confirmed; dropping it "
                "goes on to your next request.",
                options=[REDRAW, DROP], recommended=0,
                images=[str(p) for p in [unfinished / "regions.png"] if p.is_file()],
                reply="options",
            ),
            accepted=Brief(),
        )  # fmt: skip
        if answer.option is None:
            # Escape: no choice was made, so the round stays on offer.
            return 0, None
        if answer.option == 1:
            pack.record_round(unfinished, request=text, status="dropped")
            return 0, None
        folder = pack.new_round()
        for name in ("plan.json", "regions.png"):
            if (unfinished / name).is_file():
                shutil.copyfile(unfinished / name, folder / name)
        # The new round's record starts from the confirmation it draws.
        old = RoundRecord(unfinished).data
        record = RoundRecord(folder)
        record.data.update(answers=old["answers"], confirmations=old["confirmations"])
        record.save()
        confirmed = load_plan(folder / "plan.json")
        return self.finish(folder, text, confirmed, redraw_of=pack.relative(unfinished))

    def finish(
        self, folder: Path, text: str, confirmed: Plan, **made: str
    ) -> tuple[int, str | None]:
        """Draw ``confirmed`` in ``folder`` and let the user choose; 1 if the
        edit was kept, and the next round's request when they want it redone."""
        pack, events = self.pack, self.events
        image = open_rgb(pack.current.read_bytes())
        edit = pipeline.draw(
            image, confirmed, self.settings.models, self.consult, folder,
            events=events, transport=self.transport,
        )  # fmt: skip
        if not edit.passed and edit.image is not None:
            # One re-plan from the failed drawing and what the checks saw, then
            # one more draw: the agent can act on the failure, the models alone
            # only repeat it. Every replan gets its own round and confirmation.
            pack.record_round(folder, request=text, status="failed", **made)
            made = {}
            folder = pack.new_round()
            if events:
                events("stage", {"stage": "planning the fix"})
            fixed = self.plan(
                folder, text, self.history(), edit.image,
                _what_went_wrong(edit, confirmed),
            )  # fmt: skip
            if fixed is None:
                pack.record_round(folder, request=text, status="cancelled")
                return 0, None
            confirmed = fixed
            edit = pipeline.draw(
                image, confirmed, self.settings.models, self.consult, folder,
                events=events, transport=self.transport,
            )  # fmt: skip
        keep, follow_up = _choice(self.asker, edit, confirmed)
        if keep:
            assert edit.image is not None
            # Recorded first, so the round names the version it edited.
            pack.record_round(folder, request=text, status="kept", **made)
            pack.add_version(
                edit.image.read_bytes(), summary=confirmed.summary,
                round=pack.relative(folder), edit=pack.relative(edit.image),
                passed=edit.passed,
            )  # fmt: skip
            _show(events, pack, f"version {pack.version}")
            return 1, None
        pack.record_round(
            folder, request=text, status="discarded" if edit.passed else "failed",
            **made,
        )  # fmt: skip
        # A new round on the same request, told what went wrong or what to change.
        return 0, f"{text}\n\n{follow_up}" if follow_up is not None else None


def _request(asker: Asker, pack: EditPack) -> str | None:
    """The next request, :data:`UNDO`, or ``None`` to finish."""
    question = Question(
        id="q-edit",
        question="What should change? Name the element by its text, "
        "e.g. make the 'Encoder' box light blue",
        why="The agent restates it for you to confirm before drawing. "
        "Type undo to undo the last edit; leave it empty to finish.",
        options=[FINISH, UNDO],
        images=[str(pack.current)],
        reply="text",
    )
    answer = asker.ask(question, accepted=Brief())
    word = answer.answer.strip().casefold()
    if answer.option == 1 or word in UNDO_WORDS:
        return UNDO
    if answer.option is not None or not word or word in FINISH_WORDS:
        return None
    return answer.answer.strip()


def _choice(asker: Asker, edit: Edit, plan: Plan) -> tuple[bool, str | None]:
    """``(True, None)`` to keep the edit, or ``(False, follow-up)``: what the
    next round's request adds, when the user has the edit planned again or
    corrects it; ``None`` when they discard it."""
    shown = [str(edit.image)] if edit.image is not None else []
    if edit.passed:
        options, why = [KEEP, DISCARD], "It passed the checks."
    else:
        failed = f"It failed the checks: {edit.findings[0].message}"
        options = ([KEEP_ANYWAY] if edit.image is not None else []) + [DISCARD, REPLAN]
        why = f"{failed[:200]} Plan it again, or type what to change."
    answer = asker.ask(
        Question(
            id="q-keep",
            # The picture's path in the dialog itself, to open it before answering.
            question=f"Keep this edit? {edit.image}" if shown else "No edit was drawn.",
            why=why, options=options, recommended=options.index(KEEP if edit.passed else DISCARD),
            images=shown, reply="options" if edit.passed else "options_or_text",
        ),
        accepted=Brief(),
    )  # fmt: skip
    if answer.option is None:
        correction = answer.answer.strip()
        return (
            False,
            f"Correction after the last try: {correction}" if correction else None,
        )
    picked = options[answer.option]
    if picked in (KEEP, KEEP_ANYWAY):
        return True, None
    return False, _what_went_wrong(edit, plan) if picked == REPLAN else None


def _what_went_wrong(edit: Edit, plan: Plan) -> str:
    """The last try's plan and findings, for the next plan session."""
    return (
        f"The last try, planned as: {plan.summary.strip()}\n"
        "failed these checks:\n" + "\n".join(f"- {f.message}" for f in edit.findings)
    )


def _show(events: Emit | None, pack: EditPack, status: str) -> None:
    if events:
        events("result", {"status": status, "exports": [pack.versions[-1]["image"]]})
