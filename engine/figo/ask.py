"""Clarifying questions: what the agent asks, what you answered, and who asks.

Before writing the spec, the spec session asks you what only you know: what the
figure must stress, the aspect ratio, how it should differ from the paper's own
drawing. The agent writes the questions to ``notes/questions.json``, the
``ask_user`` tool puts them to you one at a time (:class:`Asker`; under pi,
in pi's dialogs), and every answer is appended to ``input/brief.json`` at
once, so an interrupted run resumes at the first unanswered question
(``docs/design.md`` §6).

The question list is a file rather than a stream of prompts for one reason: it
is the record the final report quotes, and a resumed run must know what was
already asked without replaying a model conversation.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic.json_schema import SkipJsonSchema

from figo.utils.io import write_json_atomic

#: Questions one run may ask. A judgement, not a limit anyone should hit: the
#: asker stops when the spec is decidable, and this only ends a runaway loop.
MAX_QUESTIONS = 20
#: Options in a question the agent writes; the harness's own questions (a
#: reference picture out of a set of up to eight) may have more.
AGENT_OPTIONS = 4
OPTIONS_MAX = 9


class Question(BaseModel):
    """One question for the user, with its options and the recommended answer."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(
        pattern=r"^q-[a-z0-9][a-z0-9-]*$",
        description="Stable id, e.g. 'q-aspect'; answers are keyed by it.",
    )
    question: str = Field(
        min_length=1, description="What you need to know, one question, in English."
    )
    why: str = Field(
        default="",
        description="Why the answer changes the figure; one line, shown to the user.",
    )
    options: list[str] = Field(
        min_length=2,
        max_length=OPTIONS_MAX,
        description="2 to 4 answers that cover the likely choices; the user may type another.",
    )
    recommended: int = Field(
        default=0, ge=0, description="Index of the option you would choose."
    )
    field: Literal["aspect"] | None = Field(
        default=None,
        description="Marks the answer binding for a spec field ('aspect': the canvas "
        "width / height). The harness cannot read a ratio out of prose, so the agent "
        "must copy the chosen number into the spec. Leave empty for advice.",
    )
    #: Pictures the question is about (the blueprint candidates), as absolute
    #: paths, for front ends that can show them. Set by the harness, so the
    #: schema leaves it out.
    images: SkipJsonSchema[list[str]] = Field(default_factory=list)
    #: What answers the question takes. ``any``: an option, typed text, or
    #: ``done`` (the spec's questions); ``options_or_text``: an option or
    #: typed text; ``options``: an option only; ``text``: typed at once in an
    #: input box, empty taking the recommendation. Set by the harness (the
    #: edit's questions), so the schema leaves it out.
    reply: SkipJsonSchema[Literal["any", "options_or_text", "options", "text"]] = "any"

    @model_validator(mode="after")
    def _recommended_is_an_option(self) -> Question:
        if self.recommended >= len(self.options):
            raise ValueError(
                f"{self.id}: recommended is {self.recommended}, "
                f"but there are {len(self.options)} options"
            )
        return self


class Questions(BaseModel):
    """The whole list the agent intends to ask, written before the first question.

    Asking by list rather than improvising makes the session resumable: a
    resumed run reads this file and skips what ``brief.json`` already answered.
    """

    model_config = ConfigDict(extra="forbid")

    questions: list[Question] = Field(min_length=1, max_length=MAX_QUESTIONS)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Questions:
        ids = [item.id for item in self.questions]
        duplicates = sorted({item for item in ids if ids.count(item) > 1})
        if duplicates:
            raise ValueError(f"question ids must be unique: {duplicates}")
        return self

    @model_validator(mode="after")
    def _few_options(self) -> Questions:
        many = [q.id for q in self.questions if len(q.options) > AGENT_OPTIONS]
        if many:
            raise ValueError(f"{many}: give at most {AGENT_OPTIONS} options each")
        return self

    def get(self, question_id: str) -> Question | None:
        """The question with this id, if the list has it."""
        return next((item for item in self.questions if item.id == question_id), None)


@dataclass
class Answer:
    """One answer, as the user gave it."""

    question_id: str
    #: The chosen option's text, or what the user typed instead.
    answer: str
    #: Index of the chosen option; ``None`` for a typed answer.
    option: int | None = None
    #: True when the user accepted the recommendation without choosing.
    accepted_default: bool = False


@dataclass
class Brief:
    """Everything asked and answered so far; ``input/brief.json`` on disk."""

    answers: dict[str, Answer] = field(default_factory=dict)
    #: The user ended the questions early with ``done``.
    finished: bool = False
    #: ``user`` when someone answered, ``defaults`` when asking was off.
    finished_by: Literal["user", "defaults"] | None = None

    def answered(self, question_id: str) -> Answer | None:
        return self.answers.get(question_id)

    def record(self, answer: Answer) -> None:
        self.answers[answer.question_id] = answer

    def to_dict(self) -> dict[str, object]:
        return {
            "finished": self.finished,
            "finished_by": self.finished_by,
            "answers": [
                {
                    "id": item.question_id,
                    "answer": item.answer,
                    "option": item.option,
                    "accepted_default": item.accepted_default,
                }
                for item in self.answers.values()
            ],
        }


class Asker(Protocol):
    """Puts one question to the user and returns the answer.

    A ``done`` answer ends the questions: the caller marks the brief finished
    and the agent writes the spec from what it has, filling the rest from the
    paper and its own judgement.
    """

    def ask(self, question: Question, *, accepted: Brief) -> Answer:
        """Ask one question.

        Args:
            question: What to ask, with its options and recommendation.
            accepted: The answers so far, for context.
        """
        ...


class DefaultAsker:
    """Take the recommendation for every question without reading input.

    Used with ``--no-ask``; the brief records that nobody answered, so the
    report can say so.
    """

    def ask(self, question: Question, *, accepted: Brief) -> Answer:
        return _choose(question, question.recommended, accepted_default=True)


def load_questions(path: Path) -> Questions:
    """Read and validate ``notes/questions.json``.

    Raises:
        ValueError: If the file is missing or does not match :class:`Questions`.
    """
    if not path.is_file():
        raise ValueError(f"no question list at {path}; write it first")
    try:
        return Questions.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise ValueError(_describe(exc)) from exc


def save_brief(path: Path, brief: Brief) -> None:
    """Write the brief atomically; every answer lands on disk before the next is asked."""
    write_json_atomic(path, brief.to_dict())


def _choose(
    question: Question, index: int, *, accepted_default: bool = False
) -> Answer:
    text = question.options[index]
    return Answer(question.id, text, option=index, accepted_default=accepted_default)


def _describe(exc: ValidationError) -> str:
    return "\n".join(
        f"- {'.'.join(str(part) for part in error['loc']) or 'questions'}: "
        f"{error['msg']}"
        for error in exc.errors(include_url=False, include_context=False)
    )


def load_brief(path: Path) -> Brief | None:
    """The answers a previous session recorded; ``None`` when the run never asked.

    A resumed session reads this to skip what was already asked, and the report
    reads it to quote the questions and answers.
    """
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    brief = Brief(
        finished=bool(data.get("finished")),
        finished_by=data.get("finished_by"),
    )
    for item in data.get("answers", []):
        brief.record(
            Answer(
                question_id=item["id"],
                answer=item["answer"],
                option=item.get("option"),
                accepted_default=bool(item.get("accepted_default")),
            )
        )
    return brief


def questions_markdown(questions: Questions, brief: Brief) -> Sequence[str]:
    """The asked questions as report lines: question, answer, and how it was given."""
    lines = []
    for item in questions.questions:
        answer = brief.answered(item.id)
        if answer is None:
            lines.append(f"- **{item.question}** — not asked")
        elif answer.answer == "done":
            lines.append(f"- **{item.question}** — questions ended here")
        else:
            how = " (recommended)" if answer.accepted_default else ""
            lines.append(f"- **{item.question}** — {answer.answer}{how}")
    return lines
