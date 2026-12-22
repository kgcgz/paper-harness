"""The plan session's prompts: what the agent is told about its files, its
tools, and the user's words."""

from __future__ import annotations

import json
from collections.abc import Sequence

from figo.edit import SKILLS_DIR
from figo.edit.revise import PHASE
from figo.edit.revise.plan import Change
from figo.ocr import TextBox
from figo.skills import catalog, phase_skills

SYSTEM_PROMPT = """\
You plan one edit of a figure image with its user. The image model will
repaint only the regions you plan, from your words, so the plan must say
exactly what the user wants, including what they find hard to put into words.

Your files, in {round}:
- `plan.json`: the harness wrote `request` (the user's words; keep it). Fill
  `summary`, `style`, and `changes`, all in English whatever the request's
  language; the changes' fields:
{schema}
- `questions.json`, in English: `{{"questions": [...]}}` before your first `ask_user`;
  each question has `id` (`q-...`), `question`, `why`, 2-4 `options` (the one
  you recommend first, `recommended: 0`), and optionally `images`, paths of
  this pack such as `{round}/regions.png`.

Tools: `view_region` enlarges a region of the image with a grid in its
pixels; `measure_region` reads a region's colors, frame, and text size from
its pixels; `diff_region` shows, when replanning, where the last drawing
differed from the image before it. `ask_user` puts one question to the user;
`preview_regions` draws your regions on the image and lists what keeps the
plan from being drawn; `confirm_plan` shows the user your summary and the
regions, and records yes, a correction, or cancel. You may not stop until the user confirmed the plan,
unchanged since, or cancelled. Then call `finish`.
"""

USER_PROMPT = """\
The image: `{image}` ({width} x {height} px). Look at it before planning.
When `context/` exists, `context/figure_spec.json`, `context/brief.md`, and
`context/method.md` explain labels and small modules in the paper. They are
reference only: the image decides what exists, where, and how it is drawn;
never add, remove, or move something to match them.

Its text, as OCR reads it, with boxes [x, y, w, h] in pixels:
{lines}
{history}{failed}
The user's request:

{request}
"""


def prompts(
    *,
    round_dir: str,
    image: str,
    size: tuple[int, int],
    request: str,
    lines: Sequence[TextBox],
    history: Sequence[str],
    failed: str = "",
) -> tuple[str, str]:
    """The plan session's system prompt (with its skills) and user message.

    ``failed`` says how the last drawing of a plan for this request failed;
    the image shown is that drawing."""

    failure = (
        "\nThe last drawing of a plan for this request failed; the image named "
        "is that drawing. What the checks said:\n" + failed + "\n"
        "Look at it with `view_region`; `diff_region` shows where it differs from "
        "the image it was drawn from. Plan what fixes it.\n"
        if failed
        else ""
    )
    schema = "\n".join(
        f"  - `{name}`: {field.description}"
        for name, field in Change.model_fields.items()
    )
    system = "\n\n".join(filter(None, [
        SYSTEM_PROMPT.format(round=round_dir, schema=schema),
        catalog(phase_skills(SKILLS_DIR, PHASE)),
    ]))  # fmt: skip
    earlier = (
        "\nEdits kept so far, oldest first (the image already shows them):\n"
        + "".join(f"- {line}\n" for line in history)
        if history
        else ""
    )
    text = "\n".join(
        json.dumps({"text": line.text, "box": line.box.to_list(0)}, ensure_ascii=False)
        for line in lines
    )
    user = USER_PROMPT.format(
        image=image, width=size[0], height=size[1], lines=text or "(none)",
        history=earlier, failed=failure, request=request,
    )  # fmt: skip
    return system, user
