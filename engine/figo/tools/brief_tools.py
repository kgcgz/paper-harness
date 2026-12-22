"""The clarify step every task's spec session shares: ``ask_user`` and ``confirm_brief``.

The agent writes its questions to ``notes/questions.json``; ``ask_user`` puts
them to the user one at a time and appends each answer to ``input/brief.json``
at once, so a resumed run picks up at the first unanswered question. Once the
questions are done, the agent summarizes every requirement in
``notes/brief.md`` and the user confirms it (``confirm_brief``); the spec is
written from that confirmed summary. The summary must declare its unresolved
points under ``## Assumptions``; the user accepts them separately, and
:meth:`BriefTools.problems` refuses a spec whose summary was not confirmed, or
changed since.

The method figure (:mod:`figo.figure.spec_tools`) and the poster
(:mod:`figo.poster.brief.toolkit`) hold their files in different packs; both
packs offer what :class:`BriefPack` names.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Protocol

from figo.ask import (
    Answer,
    Asker,
    Brief,
    Question,
    load_brief,
    load_questions,
    save_brief,
)
from figo.tools.base import ToolResult, tool, tool_error
from figo.utils.io import sha256

#: The brief section that makes an unresolved guess visible.
ASSUMPTIONS_HEADING = re.compile(r"^##\s+assumptions\b", re.IGNORECASE)
_ASSUMPTION_NONE = {"", "none", "n/a", "no assumptions", "无", "空"}


class BriefPack(Protocol):
    """The pack a brief lives in."""

    @property
    def questions_path(self) -> Path: ...  # notes/questions.json
    @property
    def answers_path(self) -> Path: ...  # input/brief.json
    @property
    def summary_path(self) -> Path: ...  # notes/brief.md
    @property
    def summary(self) -> dict[str, Any]: ...  # the confirmation record
    @property
    def spec_frozen(self) -> bool: ...
    def update(self, **fields: Any) -> None: ...


def assumptions_in(text: str) -> list[str] | None:
    """The items under ``## Assumptions``, or ``None`` if the section is missing.

    ``None`` is distinct from an empty list: a brief without the section has
    not declared its assumptions, while a section saying "None" has.
    """
    lines = text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if ASSUMPTIONS_HEADING.match(line)),
        None,
    )
    if start is None:
        return None
    items = []
    for line in lines[start + 1 :]:
        if line.startswith("## "):
            break
        value = line.strip()
        if not value:
            continue
        value = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", value).strip()
        if value.lower().rstrip(" .。") not in _ASSUMPTION_NONE:
            items.append(value)
    return items


class BriefTools:
    """``ask_user`` and ``confirm_brief`` over one pack's brief files.

    Args:
        subject: What the spec describes, in the confirmation question
            ("figure", "poster").
        writes: What the session writes from the summary ("the spec").
    """

    def __init__(
        self, pack: BriefPack, asker: Asker, *, subject: str, writes: str = "the spec"
    ) -> None:
        self.pack = pack
        self.asker = asker
        self.subject = subject
        self.writes = writes
        #: Answers so far; loaded from ``input/brief.json`` on first use so a
        #: resumed session continues where the last one stopped.
        self._brief: Brief | None = None

    @property
    def brief(self) -> Brief:
        if self._brief is None:
            self._brief = load_brief(self.pack.answers_path) or Brief()
        return self._brief

    @tool
    def ask_user(self, question_id: str) -> ToolResult:
        """Ask the user one question from notes/questions.json and record the answer. Ask the questions that only the user can answer, one call each, before writing the spec.

        Args:
            question_id: Id of a question in notes/questions.json, written before the first ask.
        """
        if self.pack.spec_frozen:
            return tool_error(
                "spec_frozen", "The spec is frozen; questions are closed."
            )
        try:
            questions = load_questions(self.pack.questions_path)
        except ValueError as exc:
            return tool_error("bad_questions", str(exc))
        question = questions.get(question_id)
        if question is None:
            return tool_error(
                "unknown_question",
                f"no question {question_id!r} in notes/questions.json",
                known=[item.id for item in questions.questions],
            )
        if (previous := self.brief.answered(question_id)) is not None:
            # Asking again would let the model grind on one question; the
            # recorded answer is what the spec is held to.
            return ToolResult(data=_answer_payload(previous, repeated=True))
        if self.brief.finished:
            return ToolResult(
                data={
                    "answer": None,
                    "finished": True,
                    "note": "The user ended the questions.",
                }
            )
        answer = self.asker.ask(question, accepted=self.brief)
        if answer.answer == "done":
            self.brief.finished = True
            self.brief.finished_by = "user"
            save_brief(self.pack.answers_path, self.brief)
            return ToolResult(
                data={
                    "answer": None,
                    "finished": True,
                    "note": "The user has said enough; fill the rest from the paper "
                    "and your judgement, then write the spec.",
                }
            )
        self.brief.record(answer)
        save_brief(self.pack.answers_path, self.brief)
        return ToolResult(data=_answer_payload(answer, repeated=False))

    @tool
    def confirm_brief(self) -> ToolResult:
        """Show the user notes/brief.md, your summary of every requirement, and record their confirmation or correction. The brief must have an `## Assumptions` section; list unresolved points or write `- None`. If it lists assumptions, the user confirms them separately. Call it once the questions are done and before writing the spec; after a correction, update the summary and call it again."""
        if self.pack.spec_frozen:
            return tool_error("spec_frozen", "The spec is frozen.")
        path = self.pack.summary_path
        data = path.read_bytes() if path.is_file() else b""
        text = data.decode("utf-8").strip()
        if not text:
            return tool_error("no_summary", "Write notes/brief.md first.")
        assumptions = assumptions_in(text)
        if assumptions is None:
            return tool_error(
                "no_assumptions",
                "notes/brief.md needs a '## Assumptions' section: list every "
                "point the inputs left open, or write '- None'.",
            )
        rounds = self.pack.summary.get("rounds", 0) + 1
        question = Question(
            id=f"q-summary-{rounds}",
            question=f"Here is everything the {self.subject} will follow. Is it right?\n\n"
            + text,
            why=f"{self.writes.capitalize()} will be written from this summary.",
            options=[
                f"Yes, write the {self.subject} from it",
                "No: type what to change",
            ],
            recommended=0,
        )
        answer = self.asker.ask(question, accepted=self.brief)
        confirmed = answer.option == 0 or answer.answer == "done"
        assumptions_confirmed = not assumptions
        if confirmed and assumptions and answer.answer != "done":
            assumption_question = Question(
                id=f"q-assumptions-{rounds}",
                question="The brief leaves these points open:\n\n"
                + "\n".join(f"- {item}" for item in assumptions)
                + "\n\nAccept them as assumptions?",
                why=f"An unconfirmed assumption is a guess the {self.subject} would make.",
                options=["Yes, accept these assumptions", "No: ask more questions"],
                recommended=0,
            )
            follow = self.asker.ask(assumption_question, accepted=self.brief)
            assumptions_confirmed = follow.option == 0 or follow.answer == "done"
        record = {
            "rounds": rounds,
            "sha256": sha256(data),
            "confirmed": confirmed,
            # ``default`` when nobody was asked (--no-ask), so the report says so.
            "by": "default" if answer.accepted_default else "user",
            "correction": None if confirmed else answer.answer,
            "assumptions": assumptions,
            "assumptions_confirmed": assumptions_confirmed,
        }
        self.pack.update(summary=record)
        if confirmed and assumptions_confirmed:
            return ToolResult(
                data={
                    "confirmed": True,
                    "note": f"Write {self.writes} from notes/brief.md.",
                }
            )
        if not confirmed:
            return ToolResult(
                data={
                    "confirmed": False,
                    "correction": answer.answer,
                    "note": "Update notes/brief.md with this correction and call "
                    "confirm_brief again.",
                }
            )
        return ToolResult(
            data={
                "confirmed": False,
                "assumptions": assumptions,
                "note": "The user did not accept these assumptions; ask questions "
                "that settle them, update notes/brief.md, and call confirm_brief again.",
            }
        )

    def problems(self) -> list[str]:
        """Why the spec may not be submitted yet: it is written from a summary
        the user confirmed, unchanged since, with its assumptions accepted."""
        record = self.pack.summary
        path = self.pack.summary_path
        if not record.get("confirmed"):
            return [
                "Summarize every requirement in notes/brief.md and have the user "
                "confirm it with confirm_brief before submitting the spec."
            ]
        if not path.is_file() or sha256(path.read_bytes()) != record["sha256"]:
            return [
                "notes/brief.md changed after the user confirmed it; call "
                "confirm_brief again."
            ]
        text = path.read_text(encoding="utf-8")
        assumptions = assumptions_in(text)
        if assumptions is None:
            return [
                "notes/brief.md needs a '## Assumptions' section: list every point "
                "the inputs left open, or write '- None'."
            ]
        if assumptions and not record.get("assumptions_confirmed"):
            return [
                "notes/brief.md lists assumptions the user did not accept: "
                + "; ".join(assumptions)
                + ". Ask questions that settle them, update the brief, and confirm it again."
            ]
        return []


def _answer_payload(answer: Answer, *, repeated: bool) -> dict[str, Any]:
    """What the agent sees after an answer."""
    data: dict[str, Any] = {"question_id": answer.question_id, "answer": answer.answer}
    if answer.accepted_default:
        data["accepted_default"] = True
    if repeated:
        data["note"] = "Already answered in this run; this is the recorded answer."
    return data
