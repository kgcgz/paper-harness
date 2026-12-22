"""The spec toolkit: the environment of the spec session.

The agent reads the paper (text and page images) and the sketch, writes
``figure_spec.json``, and submits it. ``submit_spec`` validates the file
against :class:`~figo.figure.spec.FigureSpec` and against the run's
inputs, then freezes it: its hash goes into ``pack.json`` and the file becomes
read-only to the agent. The session's verdict passes once the spec is frozen,
so the agent cannot end the session without one (``Toolkit.stop_decision``).

When the user's sketch is a figure in the paper, the agent finds it and crops
it with ``use_paper_figure`` before submitting the spec.

With an :class:`~figo.ask.Asker`, the session first asks the
user what only they know (``ask_user``, :mod:`figo.tools.brief_tools`). The questions live in
``notes/questions.json`` and every answer lands in ``input/brief.json`` at
once, so a resumed run picks up at the first unanswered question. Once the
questions are done, the agent summarizes every requirement in
``notes/brief.md`` and the user confirms it (``confirm_brief``); the spec
and its image prompts are written from that confirmed summary, so an answer
that changes the input (a ratio, a label) is not lost to the input's wording.
The brief must declare its unresolved points under ``## Assumptions``; the
user accepts them separately, and ``submit_spec`` refuses an accepted summary
whose assumptions were not accepted.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from figo.ask import Asker, Brief, load_questions
from figo.figure.pack import Pack
from figo.figure.prompts import phase_skills
from figo.figure.research import FetchLog, OwnPaper, research_note
from figo.figure.spec import FigureSpec, extract_spec_formulas, load_spec
from figo.figure.style import look_violations
from figo.figure.web_tools import WebTools
from figo.fonts import (
    get_font_set,
    normalize_latex,
    render_formulas,
    tex_available,
    tex_install_hint,
)
from figo.imagegen import ImageSettings, same_ratio
from figo.ocr import words
from figo.skills import SkillTools
from figo.sources.paper import Paper, PaperTools, crop_page
from figo.tools.base import ToolResult, iter_tools, tool, tool_error
from figo.tools.brief_tools import BriefTools
from figo.tools.file_tools import FileAccess
from figo.tools.toolkit import Toolkit, Verdict

#: Words an image prompt spends per spec component, up to the cap: enough to
#: say what is drawn inside and beside each part and how large it is. Prompts
#: of 450 words for 15 components drew large, empty cards.
WORDS_PER_COMPONENT = 40
MIN_PROMPT_WORDS_CAP = 600
#: Text an image prompt asks the figure to carry: ``labelled 'X'``.
LABELLED = re.compile(
    r"\b(?:labell?ed|marked|tagged|captioned|titled)\s+"
    r"[\"'‘“]([^\"'’”]{1,80})[\"'’”]",
    re.IGNORECASE,
)
#: Letters a named text needs before it is checked; shorter ones are symbols.
MIN_TEXT_LETTERS = 3


def image_prompt_problems(spec: FigureSpec) -> list[str]:
    """Why the image prompts would draw a poor blueprint: too short to say what
    each part holds, a look the image rules exclude, or text the spec does not
    name (the image model draws every quoted label it is given)."""
    known = {
        word
        for text in [
            spec.title,
            *(c.label for c in spec.components),
            *(g.label for g in spec.groups),
            *(r.label or "" for r in spec.relations),
        ]
        for word in words(text)
    }
    need = min(WORDS_PER_COMPONENT * len(spec.components), MIN_PROMPT_WORDS_CAP)
    problems = []
    for number, prompt in enumerate(spec.image_prompts, 1):
        count = len(prompt.split())
        if count < need:
            problems.append(
                f"image prompt {number} has {count} words for "
                f"{len(spec.components)} components; write at least {need}: what "
                "is drawn inside and beside each part, and how large it is next "
                "to its neighbors"
            )
        if found := look_violations(prompt):
            problems.append(
                f"image prompt {number} asks for {', '.join(found)}; the image "
                "rules keep fills flat, corners square, and arrows straight or "
                "right-angled. Describe what each part is drawn as, not its finish"
            )
        for text in LABELLED.findall(prompt):
            said = words(text)
            if sum(len(w) for w in said if not w.isdigit()) < MIN_TEXT_LETTERS:
                continue
            if sum(1 for w in said if w in known) < len(said) / 2:
                problems.append(
                    f"image prompt {number} puts the text {text!r} in the figure, "
                    "which no component, group, or relation label of the spec "
                    "names; draw it as a picture or leave it to the caption"
                )
    return problems


class SpecTools(Toolkit):
    """Tools and judgement for writing and freezing ``figure_spec.json``."""

    def __init__(
        self,
        *,
        pack: Pack,
        paper: Paper,
        asker: Asker | None = None,
        images: ImageSettings | None = None,
        trace_path: Path | None = None,
        events: Callable[[str, Any], None] | None = None,
        web: httpx.BaseTransport | None = None,
    ) -> None:
        access = FileAccess(
            base_dir=pack.root,
            read_roots=(pack.root, *pack.shared_dirs),
            write_roots=(pack.root,),
            protected=pack.protected_paths,
        )
        super().__init__(access=access, trace_path=trace_path, events=events)
        self.pack = pack
        self.asker = asker
        #: The image models: the spec writes one image prompt per layout
        #: direction, at an aspect ratio they can draw.
        self.images = images or ImageSettings()
        #: The clarify step; ``None`` when this session may not ask.
        self.briefing = (
            BriefTools(
                pack, asker, subject="figure", writes="the spec and its image prompts"
            )
            if asker is not None
            else None
        )
        self.add_tools(iter_tools(PaperTools(paper)))
        #: Every search and fetch, the evidence ``submit_spec`` reads.
        self.research = FetchLog(pack.research_log_path)
        self.add_tools(iter_tools(WebTools(pack, transport=web, log=self.research)))
        self.add_tools(iter_tools(SkillTools(phase_skills("spec"))))
        self.add_tool(self.submit_spec)
        if self.sketch_hint is not None:
            self.add_tool(self.use_paper_figure)
        # Prompts name only the tools a session registers, so the clarify step
        # appears in the spec prompt exactly when the run may ask.
        if self.briefing is not None:
            self.add_tools(iter_tools(self.briefing))

    @property
    def sketch_hint(self) -> str | None:
        """Which paper figure the user named as the sketch, if the sketch is one."""
        sketch = self.pack.sketch or {}
        return sketch.get("hint") if sketch.get("kind") == "paper_figure" else None

    # Stateful: freezing changes what the agent may write.
    @tool
    def submit_spec(self) -> ToolResult:
        """Validate figure_spec.json and freeze it. Fix every reported problem and submit again; once accepted, the spec is read-only."""
        if self.pack.spec_frozen:
            return tool_error("spec_frozen", "The spec is already frozen. Call finish.")
        try:
            spec = load_spec(self.pack.spec_path)
        except ValueError as exc:
            return tool_error("invalid_spec", str(exc))
        problems = [
            *self._input_problems(spec.aspect_ratio, spec.sketch),
            *self._formula_problems(spec),
            *image_prompt_problems(spec),
        ]
        problems += self._aspect_question_problems()
        if self.briefing is not None:
            problems += self.briefing.problems()
        if len(spec.image_prompts) != self.images.directions:
            problems.append(
                f"image_prompts has {len(spec.image_prompts)} prompt(s); write exactly "
                f"{self.images.directions}, one per layout direction"
            )
        if problems:
            return tool_error("invalid_spec", "\n".join(problems))
        digest = self.pack.freeze_spec(by="agent")
        data: dict[str, Any] = {
            "frozen": True,
            "sha256": digest,
            "components": len(spec.components),
            "relations": len(spec.relations),
            "groups": len(spec.groups),
        }
        # Research is asked for, not required: the note says when it was skipped.
        note = research_note(
            self.pack.sources_path, self.research, own=self._own_paper()
        )
        if note is not None:
            data["research"] = note
        return ToolResult(data=data)

    def _own_paper(self) -> OwnPaper:
        """The paper being drawn, whose own pages are not research."""
        inputs = self.pack.meta.get("inputs") or {}
        arxiv = (inputs.get("arxiv") or {}).get("id") or inputs.get("source")
        return OwnPaper(arxiv=str(arxiv or ""), title=self.pack.paper().title)

    @property
    def brief(self) -> Brief | None:
        """The answers so far; ``None`` when this session may not ask."""
        return self.briefing.brief if self.briefing is not None else None

    def _formula_problems(self, spec: FigureSpec) -> list[str]:
        """Formulas the drawing session could not typeset.

        The gate requires every ``$...$`` of the spec to be typeset, and the spec
        is frozen once accepted, so a formula that does not compile would leave
        the figure unable to pass. Each one is compiled now, and the result is
        cached where the drawing session finds it, so it costs nothing twice.
        On a machine without XeLaTeX no formula can pass.
        """
        formulas = extract_spec_formulas(spec)
        if not formulas:
            return []
        if not tex_available():
            return [
                f"labels of {', '.join(formulas)} have formulas ($...$), but this machine "
                f"cannot typeset them (XeLaTeX or dvisvgm is missing; {tex_install_hint()}). "
                "Write those labels as plain text, e.g. 'Latent state z_t'."
            ]
        results = render_formulas(
            (latex for latexes in formulas.values() for latex in latexes),
            font_set=get_font_set(self.pack.options.font).name,
            cache_dir=self.pack.formula_cache_dir,
        )
        # Each failing formula is reported once, under the first label holding it.
        problems = []
        for owner, latexes in formulas.items():
            for latex in dict.fromkeys(map(normalize_latex, latexes)):
                result = results.pop(latex, None)
                if result is not None and result.error:
                    problems.append(
                        f"{owner}: the formula ${latex}$ does not compile: {result.error} "
                        "Fix the LaTeX (plain math, no packages), or write the label as plain text."
                    )
        return problems

    # Stateful: it records the user's confirmation in pack.json.
    def _aspect_question_problems(self) -> list[str]:
        """The aspect ratio must be asked when the command line did not give one.

        An aspect ratio nobody stated is asked, always, even when the input suggests one ("approximately 3:1"); the
        suggestion becomes the recommended answer. Only a run that may ask is
        held to this, and the user may end the questions before it.
        """
        if self.asker is None or self.pack.options.aspect_ratio is not None:
            return []
        brief = self.brief
        assert brief is not None
        if brief.finished_by == "user":
            return []
        try:
            questions = load_questions(self.pack.questions_path).questions
        except ValueError:
            questions = []
        asked = [
            q.id for q in questions if q.field == "aspect" and brief.answered(q.id)
        ]
        if asked:
            return []
        return [
            'The aspect ratio is not settled: write a question with field "aspect" '
            "(recommend the ratio the input suggests, if any), ask it with ask_user, "
            "and set aspect_ratio from the answer."
        ]

    def _input_problems(self, aspect_ratio: float, sketch: str) -> list[str]:
        """Where the spec contradicts the run's inputs."""
        problems = []
        # Only a ratio given on the command line is machine-readable. One chosen in an
        # answer lives in prose; the agent copies it into the spec (the prompt
        # says so), and the report shows the answer the spec answers to.
        wanted = self.pack.options.aspect_ratio
        if wanted is not None and not same_ratio(aspect_ratio, wanted):
            problems.append(f"aspect_ratio: the user asked for {wanted:.3g}; use it.")
        if problem := self.images.aspect_problem(aspect_ratio):
            problems.append(f"aspect_ratio: {problem}.")
        has_sketch = self.pack.sketch_path.is_file()
        if self.sketch_hint is not None and not has_sketch:
            problems.append(
                f"The sketch is {self.sketch_hint!r} in the paper: crop it with "
                "use_paper_figure before submitting."
            )
        elif has_sketch and not sketch.strip():
            problems.append("sketch: say where the sketch comes from.")
        elif not has_sketch and sketch.strip():
            problems.append(
                "sketch: there is no sketch; leave sketch and sketch_differences empty."
            )
        return problems

    @tool
    def use_paper_figure(self, page: int, box: list[float], figure: str) -> ToolResult:
        """Use a figure of the paper as the sketch: crop it from its page into input/sketch.png and show the crop. Call again to adjust the box.

        Args:
            page: Page number, from 1.
            box: [left, top, right, bottom] as fractions of the page width and height, origin at the top left.
            figure: The figure's name in the paper, e.g. 'Fig. 2'.
        """
        if self.pack.spec_frozen:
            return tool_error(
                "spec_frozen", "The spec is frozen; the sketch can no longer change."
            )
        if len(box) != 4:
            return tool_error(
                "bad_box", "box needs four numbers: left, top, right, bottom"
            )
        try:
            crop_page(
                self.pack.pdf_path,
                page=page,
                box=(box[0], box[1], box[2], box[3]),
                out=self.pack.sketch_path,
            )
        except ValueError as exc:
            return tool_error("bad_box", str(exc))
        sketch = {
            **(self.pack.sketch or {}),
            "figure": figure,
            "page": page,
            "box": list(box),
        }
        self.pack.update(inputs={**self.pack.meta["inputs"], "sketch": sketch})
        return ToolResult(
            data={"saved": "input/sketch.png", "figure": figure, "page": page},
            images=[self.pack.sketch_path.read_bytes()],
        )

    def verdict(self) -> Verdict:
        """Passes once the sketch (if it is a paper figure) is chosen and the spec is frozen."""
        findings: list[dict[str, Any]] = []
        if self.sketch_hint is not None and not self.pack.sketch_path.is_file():
            findings.append(
                {
                    "check": "sketch",
                    "severity": "error",
                    "message": f"The user's sketch is {self.sketch_hint!r} in the paper; "
                    "find it in the page images and crop it with use_paper_figure.",
                }
            )
        if not self.pack.spec_frozen:
            findings.append(
                {
                    "check": "spec",
                    "severity": "error",
                    "message": "Write figure_spec.json and call submit_spec until it is accepted.",
                }
            )
        return Verdict(
            passed=not findings,
            counts={"error": len(findings), "warning": 0, "info": 0},
            findings=findings,
        )
