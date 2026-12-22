"""One edit round's drawing: the image model repaints the plan's regions, the
edit is pasted back and checked.

:func:`draw` draws one edit and, while it fails the checks, draws it again
from the same plan, up to :data:`RETRIES` more times, the enabled models in
turn. The pixels are :mod:`figo.edit.revise.paste`'s, the verdict is
:func:`figo.edit.revise.gate.gate`'s; this module keeps every attempt in the
round's folder, failures too::

    request/prompt.txt                         what every attempt sends, with
    request/canvas-<api>.png                   the image one API got, if it was
                                               scaled or padded for it
    <n>-raw.png                                attempt n's answer, as the model gave it
    <n>.png                                    attempt n pasted back into the image

and every attempt (model, time, shift, findings) goes to the round's record
(``round.json``, :class:`~figo.edit.pack.RoundRecord`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from figo.edit import Emit
from figo.edit.pack import RoundRecord
from figo.edit.revise import gate, paste
from figo.edit.revise.gate import Finding
from figo.edit.revise.plan import Plan
from figo.imagegen import Api, ImageModel, generate_image
from figo.planner.base import Consult
from figo.utils.images import encode_png, open_rgb
from figo.utils.io import write_bytes_atomic, write_text_atomic
from figo.utils.logging import get_logger

logger = get_logger("edit")

#: Redraws of an edit that fails the checks.
RETRIES = 2


def compose_prompt(plan: Plan) -> str:
    """The image model's prompt: the plan's changes, in its words, and its style."""
    changes = "\n".join(
        f"{n}. {c.target}: {c.edit}" for n, c in enumerate(plan.changes, 1)
    )
    keep = sorted({t for c in plan.changes for t in c.keep})
    style = plan.style.strip().rstrip(".。")
    lines = [
        "Edit this figure. Change only what is listed below, and keep everything "
        "else exactly as it is: the layout, the other elements, the text, the lines.",
        f"The figure's style: {style}. Whatever you add or change must match it."
        if style
        else "",
        f"Changes:\n{changes}",
        "Keep these texts exactly as written: " + ", ".join(f"'{t}'" for t in keep)
        if keep
        else "",
    ]
    return "\n\n".join(filter(None, lines)) + "\n"


@dataclass
class Edit:
    """A round's edit, as it stands after its last attempt."""

    #: The last attempt pasted back into the image; ``None`` if it drew nothing.
    image: Path | None = None
    findings: list[Finding] = field(default_factory=list)
    attempts: int = 0

    @property
    def passed(self) -> bool:
        return self.image is not None and not self.findings


def draw(
    image: Any,
    plan: Plan,
    models: Sequence[ImageModel],
    consult: Consult,
    folder: Path,
    *,
    events: Emit | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Edit:
    """Draw and check the edit ``plan`` asks for; files go to ``folder``."""
    # gpt-image and Gemini take different sizes, so each API in use gets its
    # own canvas; it is the version's own image unless scaled or padded.
    canvases: dict[Api, tuple[paste.Canvas, bytes]] = {}
    for m in models:
        if m.api in canvases:
            continue
        surface = paste.canvas_for(image.width, image.height, m.api)
        png = encode_png(paste.on_canvas(image, surface))
        canvases[m.api] = (surface, png)
        if (surface.width, surface.height) != image.size:
            write_bytes_atomic(folder / "request" / f"canvas-{m.api}.png", png)
    prompt = compose_prompt(plan)
    write_text_atomic(folder / "request" / "prompt.txt", prompt)
    record = RoundRecord(folder)
    # The same events as the blueprint's candidates, so pi shows the same live
    # line: ✓ once the edit passed, ✗ with why an attempt failed.
    emit = events or (lambda kind, data: None)
    emit("drawing", {"total": 1, "what": "edit", "models": [m.model for m in models]})
    edit = Edit()
    for attempt in range(1, 2 + RETRIES):
        model = models[(attempt - 1) % len(models)]
        surface, canvas_png = canvases[model.api]
        result = generate_image(
            prompt, aspect_ratio=surface.width / surface.height, model=model,
            images=[("figure.png", canvas_png)],
            canvas=(surface.width, surface.height), transport=transport,
        )  # fmt: skip
        entry: dict[str, Any] = {
            "attempt": attempt, "model": model.model,
            "seconds": result.provenance.get("elapsed_s"),
        }  # fmt: skip
        if result.png is None:
            edit = Edit(None, [Finding("model", f"no image: {result.error}")], attempt)
        else:
            raw = write_bytes_atomic(folder / f"{attempt}-raw.png", result.png)
            pasted, shift = paste.paste_back(
                image, open_rgb(result.png), surface, plan.regions
            )
            path = write_bytes_atomic(folder / f"{attempt}.png", encode_png(pasted))
            entry |= {
                "raw": raw.name, "shift": [round(v, 2) for v in shift], "image": path.name,
            }  # fmt: skip
            edit = Edit(path, gate.gate(consult, plan, image, pasted, shift), attempt)
        entry["findings"] = [f.message for f in edit.findings]
        record.add("attempts", entry)
        if edit.passed:
            emit("candidate", {"name": "edit", "image": str(edit.image)})
            break
        emit(
            "candidate",
            {"name": "edit", "attempt": attempt, "error": edit.findings[0].message},
        )
        logger.info("edit try %d: %s", attempt, "; ".join(entry["findings"]))
        # Retry when: no image (network/refusal), or the figure shifted (the model
        # may stabilise on the next try). Don't retry content failures (text, judge):
        # the plan is wrong and the same plan will produce the same mistake.
        if edit.image is not None and all(f.check != "shift" for f in edit.findings):
            break
    emit("candidates", {})
    return edit
