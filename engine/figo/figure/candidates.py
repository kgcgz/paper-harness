"""Candidates: the image models draw them, the user's feedback and redraws add more.

The spec holds one image prompt per layout direction. Every configured model
draws every direction (``docs/design.md`` §10); each candidate is kept as

* ``blueprint/candidates/<name>.png``: the image;
* ``blueprint/candidates/<name>.txt``: the system and user prompts, so the
  chain from spec to picture can be read without a log;
* ``blueprint/candidates/<name>.json``: the record, the provenance (API,
  model, size, the user prompt, time, usage, error), and the OCR lines.

Feedback on a candidate is an image edit that adds a new candidate
(``c1-e1``, ``c1-e2``, ...); a redraw draws one again from the same prompt
and inputs. :mod:`figo.figure.blueprint` asks the user and records the pick.

Every step lands in ``pack.json`` (``blueprint``) before the next one starts,
so an interrupted run resumes without drawing again.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx

from figo.figure.exemplars import (
    PICKED_PRECEDENCE,
    PRECEDENCE,
    ExemplarInput,
    exemplar_inputs,
)
from figo.figure.measure import screen
from figo.figure.pack import Pack
from figo.figure.spec import FigureSpec
from figo.figure.style import StyleInputs, style_inputs
from figo.imagegen import ImageModel, ImageResult, ImageSettings, generate_image
from figo.ocr import TextBox, read_text
from figo.session.events import Emit
from figo.utils.clock import now
from figo.utils.io import (
    read_json,
    write_bytes_atomic,
    write_json_atomic,
    write_text_atomic,
)
from figo.utils.logging import get_logger

logger = get_logger("blueprint")

#: The fixed system prompt of every image request: what a method figure is,
#: how little text it carries, and how clean its structure must be for the SVG
#: to reproduce it. The user prompt (the spec's image prompt) says what this
#: figure shows.
SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent / "guides" / "image_system.md"
#: The look a figure gets unless a picture sets it: the
#: user's words (preferences, note, preset) come before it where they speak,
#: and a set's shared style only adds what it leaves open; the file says so
#: to the image model.
DEFAULT_LOOK_PATH = Path(__file__).resolve().parent / "guides" / "image_look.md"


def system_prompt(*, default_look: bool) -> str:
    """The rules of every request, then the default look when it applies."""
    parts = [SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()]
    if default_look:
        parts.append(DEFAULT_LOOK_PATH.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)


def picture_sets_look(style: StyleInputs, exemplar: ExemplarInput) -> bool:
    """Whether a picture comes with the request to take the look from: the
    user's references or favorites, or the figure picked from the library."""
    return bool(style.images or exemplar.images)


#: Prompt of an edit; the user's words go in as they are.
EDIT_TEMPLATE = (
    "Edit this method figure as follows: {feedback}\n"
    "Keep everything else as it is: the components, labels, layout, and style."
)
#: How many times one endpoint is asked for a candidate before the next one
#: (``[[image.fallbacks]]``) takes over: an endpoint (or the local proxy)
#: drops a request now and then, but one that is out of quota (HTTP 429) or
#: down stays so for minutes, which another relay is not.
ATTEMPTS = 2

#: Draws one image, with :func:`figo.imagegen.generate_image`'s signature.
Generate = Callable[..., ImageResult]


class BlueprintError(RuntimeError):
    """No candidate could be drawn, so there is nothing to choose from."""


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


def compose_prompt(
    direction: str,
    *,
    style: StyleInputs | None = None,
    sketch: bool = False,
    exemplar: ExemplarInput | None = None,
) -> str:
    """The user prompt of one candidate: a request to redraw the sketch if there
    is one, the spec's direction, the style (:mod:`figo.figure.style`), and
    the look its exemplar set gives (:mod:`figo.figure.exemplars`).
    The rules live in :func:`system_prompt`."""
    parts = []
    if sketch:
        parts.append(
            "Redraw the attached sketch as a clean, publication-quality method figure "
            "that keeps its layout."
        )
    parts.append(direction.strip())
    picked = exemplar is not None and bool(exemplar.images)
    if style is not None:
        # A figure the user picked from the library sets the colors: the
        # standing preferences (the palette) give way to it.
        parts += style.lines(preferences=not picked)
    parts += exemplar.lines if exemplar is not None else ()
    if exemplar is not None and exemplar.lines and style is not None:
        if picked and (own := _own_above_picked(style)):
            parts.append(PICKED_PRECEDENCE.format(own=", ".join(own)))
        elif not picked and style.images:
            # Without the user's pictures the default look comes with the
            # request, and its own preamble states the order.
            parts.append(PRECEDENCE)
    return "\n\n".join(parts)


def _own_above_picked(style: StyleInputs) -> list[str]:
    """What of the user's own style outranks a figure picked from the library:
    their words for this figure, then their own reference images."""
    own = ["the user's style note"] if style.note or style.preset else []
    return own + (["the user's own reference images"] if style.images else [])


def prompt_record(system: str, prompt: str) -> str:
    """What a candidate's ``.txt`` holds: both prompts, under headings."""
    return f"=== SYSTEM PROMPT ===\n\n{system}\n\n=== USER PROMPT ===\n\n{prompt}\n"


# ---------------------------------------------------------------------------
# Drawing candidates
# ---------------------------------------------------------------------------


def _draw(
    pack: Pack,
    name: str,
    prompt: str,
    *,
    aspect_ratio: float,
    endpoints: Sequence[ImageModel],
    images: Sequence[tuple[str, bytes]],
    references: Sequence[tuple[str, bytes]],
    spec: FigureSpec,
    generate: Generate,
    transport: httpx.BaseTransport | None,
    extra: dict[str, Any],
    default_look: bool,
    events: Emit | None = None,
) -> dict[str, Any]:
    """Draw and screen one candidate, writing its three files; the record goes into ``pack.json``.

    ``endpoints`` are tried in order, :data:`ATTEMPTS` times each, until one
    draws; the record names the one that did (``model``, ``api``, and
    ``fallback``, its place among the fallbacks, ``None`` for the model's own).
    With ``events``, each failed attempt and the finished drawing are reported
    as ``candidate`` events, so a front end shows progress while requests wait;
    the failure of the last try carries ``final``.
    """
    directory = pack.candidates_dir
    directory.mkdir(parents=True, exist_ok=True)
    # The prompt is written before the request, so it is on disk even when
    # the request fails or the run is interrupted.
    system = system_prompt(default_look=default_look)
    write_text_atomic(directory / f"{name}.txt", prompt_record(system, prompt))
    # Every try in order: each endpoint ATTEMPTS times, the model's own first.
    tries = [
        (index, model) for index, model in enumerate(endpoints) for _ in range(ATTEMPTS)
    ]
    result, attempt = None, 0
    for attempt, (_, model) in enumerate(tries, 1):
        result = generate(
            prompt,
            system=system,
            aspect_ratio=aspect_ratio,
            model=model,
            images=images,
            references=references,
            transport=transport,
        )
        if result.png is not None:
            break
        logger.warning(
            "%s attempt %d (%s) failed: %s", name, attempt, model.base_url, result.error
        )
        if events is not None:
            failure = {"name": name, "attempt": attempt, "error": result.error}
            # The last try: the candidate stays undrawn; a front end shows it failed.
            events(
                "candidate",
                failure | ({"final": True} if attempt == len(tries) else {}),
            )
    assert result is not None
    used, model = tries[attempt - 1]
    record: dict[str, Any] = {
        "name": name,
        "model": model.model,
        "api": model.api,
        "fallback": used - 1 if used else None,
        **extra,
        "image": f"blueprint/candidates/{name}.png" if result.png else None,
        "prompt": f"blueprint/candidates/{name}.txt",
        "error": result.error if result.png is None else None,
        "attempts": attempt,
        "created_at": now(),
    }
    lines: list[TextBox] = []
    if result.png is not None:
        write_bytes_atomic(directory / f"{name}.png", result.png)
        lines = read_text(result.png)
        record["screening"] = screen(lines, spec)
        if events is not None:
            events("candidate", {"name": name, "image": record["image"]})
    write_json_atomic(
        directory / f"{name}.json",
        {
            **record,
            "provenance": result.provenance,
            "ocr": [line.to_dict() for line in lines],
        },
    )
    return record


def make_candidates(
    pack: Pack,
    spec: FigureSpec,
    settings: ImageSettings,
    *,
    generate: Generate | None = None,
    transport: httpx.BaseTransport | None = None,
    events: Emit | None = None,
) -> list[dict[str, Any]]:
    """Draw every model x direction once, in parallel, and record them in ``pack.json``.

    A candidate an earlier call drew for the same model and direction is kept,
    so a run whose relay dropped some requests draws only those again. With
    ``events``, a ``drawing`` event announces the jobs and each candidate
    reports its progress (:func:`_draw`).

    Raises:
        ValueError: If the spec has fewer image prompts than directions.
        BlueprintError: If not one candidate could be drawn.
    """
    prompts = spec.image_prompts
    if len(prompts) < settings.directions:
        raise ValueError(
            f"config.toml asks for {settings.directions} layout direction(s), but the spec "
            f"has {len(prompts)} image prompt(s)"
        )
    generate = generate or generate_image
    sketch = pack.sketch_path.is_file()
    images = _sketch(pack)
    style = style_inputs(pack)
    exemplars = exemplar_inputs(pack)
    jobs = [(m, d) for m in settings.models for d in range(settings.directions)]
    drawn_before = {
        c["name"]: c
        for c in pack.blueprint.get("candidates") or []
        if c.get("image") and (pack.root / c["image"]).is_file()
    }
    kept = {
        name: record
        for index, (model, direction) in enumerate(jobs, 1)
        if (record := drawn_before.get(name := f"c{index}"))
        and (record.get("model"), record.get("direction")) == (model.model, direction)
    }
    logger.info("drawing %d candidate(s), keeping %d", len(jobs) - len(kept), len(kept))
    if events is not None:
        models = sorted({model.model for model in settings.models})
        # Every job is named up front, so each slot is labeled before it is
        # drawn; directions count from 1 here, as the reference event's do.
        named = [
            {"name": f"c{index}", "model": model.model, "direction": direction + 1}
            for index, (model, direction) in enumerate(jobs, 1)
            if f"c{index}" not in kept
        ]
        events("drawing", {"total": len(named), "models": models, "jobs": named})
    # Requests wait on the network for minutes, so they run side by side.
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {
            name: pool.submit(
                _draw,
                pack,
                f"c{index}",
                compose_prompt(
                    prompts[direction],
                    style=style,
                    sketch=sketch,
                    exemplar=exemplars.for_prompt(direction),
                ),
                aspect_ratio=spec.aspect_ratio,
                endpoints=settings.endpoints(model),
                images=images,
                references=[*style.images, *exemplars.for_prompt(direction).images],
                spec=spec,
                generate=generate,
                transport=transport,
                default_look=not picture_sets_look(
                    style, exemplars.for_prompt(direction)
                ),
                extra={
                    "direction": direction,
                    "parent": None,
                    "feedback": None,
                    "style": style.source,
                    "exemplar": exemplars.for_prompt(direction).id,
                },
                events=events,
            )
            for index, (model, direction) in enumerate(jobs, 1)
            if (name := f"c{index}") not in kept
        }
        records = [
            kept[name] if name in kept else futures[name].result()
            for name in (f"c{index}" for index in range(1, len(jobs) + 1))
        ]
    pack.update(blueprint={"candidates": records, "chosen": None, "rounds": []})
    drawn = [record for record in records if record["image"]]
    if not drawn:
        errors = "; ".join(f"{r['name']}: {r['error']}" for r in records)
        raise BlueprintError(f"no candidate could be drawn ({errors})")
    return records


def edit_candidate(
    pack: Pack,
    spec: FigureSpec,
    settings: ImageSettings,
    parent: dict[str, Any],
    feedback: str,
    **request: Any,
) -> dict[str, Any]:
    """Apply the user's feedback to one candidate with an image edit; a new candidate."""
    return _derive(
        pack,
        spec,
        settings,
        parent,
        kind="e",
        prompt=compose_prompt(EDIT_TEMPLATE.format(feedback=feedback.strip())),
        images=[_image_of(pack, parent)],
        references=(),  # the parent already has the look
        default_look=False,  # the parent already has its look
        extra={"parent": parent["name"], "feedback": feedback.strip()},
        **request,
    )


def redraw_candidate(
    pack: Pack,
    spec: FigureSpec,
    settings: ImageSettings,
    parent: dict[str, Any],
    **request: Any,
) -> dict[str, Any]:
    """Draw a candidate again from its own prompt and inputs; a new candidate."""
    source = candidate(pack, parent["parent"]) if parent.get("parent") else None
    style = style_inputs(pack)
    exemplar = exemplar_inputs(pack).for_prompt(parent.get("direction") or 0)
    return _derive(
        pack,
        spec,
        settings,
        parent,
        kind="r",
        # The provenance keeps the user prompt as given, before any prefix the
        # client adds for its API.
        prompt=candidate_file(pack, parent["name"])["provenance"]["prompt"],
        images=[_image_of(pack, source)] if source else _sketch(pack),
        # An edit already has its parent's look; a first drawing had the style
        # references and its direction's reference picture, if the user took one.
        references=() if source else [*style.images, *exemplar.images],
        default_look=not (source or picture_sets_look(style, exemplar)),
        extra={
            "parent": parent.get("parent"),
            "feedback": parent.get("feedback"),
            "redraw_of": parent["name"],
        },
        **request,
    )


def _derive(
    pack: Pack,
    spec: FigureSpec,
    settings: ImageSettings,
    parent: dict[str, Any],
    *,
    kind: str,
    prompt: str,
    images: list[tuple[str, bytes]],
    extra: dict[str, Any],
    generate: Generate | None,
    transport: httpx.BaseTransport | None,
    references: Sequence[tuple[str, bytes]],
    default_look: bool,
) -> dict[str, Any]:
    """Draw a candidate made from ``parent`` with the parent's model, and add it."""
    model = next(
        (m for m in settings.models if m.model == parent["model"]), settings.models[0]
    )
    record = _draw(
        pack,
        _next_name(pack, parent["name"], kind),
        prompt,
        aspect_ratio=spec.aspect_ratio,
        endpoints=settings.endpoints(model),
        images=images,
        references=references,
        spec=spec,
        generate=generate or generate_image,
        transport=transport,
        default_look=default_look,
        extra={"direction": parent.get("direction"), **extra},
    )
    blueprint = pack.blueprint
    pack.update(
        blueprint={**blueprint, "candidates": [*blueprint["candidates"], record]}
    )
    return record


def _sketch(pack: Pack) -> list[tuple[str, bytes]]:
    """The sketch as an input image, or nothing without one."""
    if not pack.sketch_path.is_file():
        return []
    return [("sketch.png", pack.sketch_path.read_bytes())]


def _image_of(pack: Pack, candidate: dict[str, Any]) -> tuple[str, bytes]:
    return f"{candidate['name']}.png", (pack.root / candidate["image"]).read_bytes()


def _next_name(pack: Pack, base: str, kind: str) -> str:
    """``<base>-<kind><n>`` with the first free ``n``: ``c1-e1``, ``c1-e1-r2``."""
    taken = {c["name"] for c in pack.blueprint["candidates"]}
    index = 1
    while f"{base}-{kind}{index}" in taken:
        index += 1
    return f"{base}-{kind}{index}"


def candidate(pack: Pack, name: str) -> dict[str, Any]:
    return next(c for c in pack.blueprint["candidates"] if c["name"] == name)


def candidate_file(pack: Pack, name: str) -> dict[str, Any]:
    """A candidate's ``.json``: its record, provenance, and OCR lines."""
    return read_json(pack.candidates_dir / f"{name}.json")
