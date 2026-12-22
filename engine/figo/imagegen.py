"""Image models behind the blueprint: OpenAI-compatible gpt-image and Gemini.

Each configured model draws candidates of the whole figure (``docs/design.md``
§10). Two APIs are spoken:

* ``openai``: ``<base_url>/images/generations`` for a prompt alone and
  ``<base_url>/images/edits`` (multipart) when input images go along. Any size
  is accepted whose edges are multiples of 16, whose long side is at most
  three times the short one, and whose pixel count is in range, so the size
  follows the spec's aspect ratio (:func:`openai_size`).
* ``gemini``: ``<base_url>/models/<model>:generateContent`` with the prompt and
  any input images as parts. Gemini takes an aspect ratio from a fixed list
  and a resolution tier (:func:`gemini_aspect`).

A request takes up to a few minutes and costs money, so callers decide about
retries and record the outcome either way. Tests pass a mock transport and
never reach the network.

Settings come from ``config.toml`` (``[image]`` and its ``[[image.models]]``
tables; an entry with ``enabled = false`` is kept but draws nothing). A key
travels only in a request header and is never logged or stored with results.
"""

from __future__ import annotations

import base64
import math
import os
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from figo.utils.apis import Api, check_api
from figo.utils.config import load_config
from figo.utils.images import encode_png, open_rgb
from figo.utils.logging import get_logger

logger = get_logger("imagegen")

#: The image API of an entry that names none.
DEFAULT_API = "gemini"
#: What a ``[[image.fallbacks]]`` entry takes from the first model when it
#: does not say; its endpoint and key are always its own.
INHERITED = ("api", "model", "size", "quality")
#: A high-quality image can take minutes; the client waits this long.
TIMEOUT_S = 300.0
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
#: Most candidates one run may draw: the choice is shown as one question with
#: at most six options (``figo.ask.Question``).
MAX_CANDIDATES = 6

#: Resolution tiers a model may be configured with (``size`` in its
#: ``[[image.models]]`` table). Gemini takes the tier as is; gpt-image takes a
#: pixel budget, the tier's square (1024², 2048²), and "4K" just under the API's
#: maximum, so a tier means about the same number of pixels for both APIs.
SIZES = ("1K", "2K", "4K")
DEFAULT_SIZE = "2K"
OPENAI_PIXELS = {"1K": 1024 * 1024, "2K": 2048 * 2048, "4K": 8_200_000}
#: gpt-image size rules (OpenAI image guide): both edges multiples of
#: 16, at most 3840, long:short at most 3, and this many pixels in total.
OPENAI_MIN_PIXELS, OPENAI_MAX_PIXELS = 655_360, 8_294_400
OPENAI_MAX_EDGE, OPENAI_MAX_RATIO = 3840, 3.0
#: Aspect ratios every Gemini image model accepts (Gemini image guide).
GEMINI_ASPECTS = (
    "1:1",
    "2:3",
    "3:2",
    "3:4",
    "4:3",
    "4:5",
    "5:4",
    "9:16",
    "16:9",
    "21:9",
)

#: How far (relative) two aspect ratios may differ and still count as one: a
#: spec's 2.33 is 21:9, and a typed 1.78 is 16:9.
ASPECT_TOLERANCE = 0.01

#: An aspect ratio as text: ``2.4``, or width and height as ``16:9``,
#: ``16/9``, ``1200x500``, or ``16×9``.
RATIO = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(?:[:/xX×]\s*(\d+(?:\.\d+)?))?\s*")


def parse_ratio(text: str) -> float:
    """An aspect ratio (see :data:`RATIO`) as width / height.

    Raises:
        ValueError: If ``text`` is no ratio of positive numbers.
    """
    match = RATIO.fullmatch(text)
    width, height = (float(match[1]), float(match[2] or 1)) if match else (0.0, 0.0)
    if not width > 0 < height:
        raise ValueError(f"{text!r} is not an aspect ratio like 21:9 or 2.4")
    return width / height


def same_ratio(first: float, second: float) -> bool:
    """Whether two aspect ratios agree within :data:`ASPECT_TOLERANCE`."""
    return abs(first / second - 1) <= ASPECT_TOLERANCE


@dataclass
class ImageModel:
    """One configured image model: which API, where, and how to authenticate."""

    api: Api
    model: str
    base_url: str
    #: ``low``, ``medium``, ``high`` (and newer tiers); OpenAI only.
    quality: str = "high"
    #: Resolution tier, one of :data:`SIZES`.
    size: str = DEFAULT_SIZE
    #: Kept out of ``repr`` so that printing the settings never shows it.
    api_key: str | None = field(default=None, repr=False)

    @property
    def slug(self) -> str:
        """The model as a file-name part, e.g. ``gpt-image-2-5-flare``."""
        return re.sub(r"[^a-z0-9]+", "-", self.model.lower()).strip("-") or "model"


@dataclass
class ImageSettings:
    """The models that draw candidates, how many layout directions each draws,
    and the aspect ratios the figure may take."""

    models: list[ImageModel] = field(default_factory=list)
    #: Other endpoints, tried in order when a model's own requests fail: the
    #: same model through another relay, or another model. They draw no
    #: candidates of their own (``[[image.fallbacks]]``).
    fallbacks: list[ImageModel] = field(default_factory=list)
    #: Layout directions per model; the spec writes one image prompt per direction.
    directions: int = 1
    #: The ratios (``"W:H"``) the spec may choose from, so that every model draws
    #: the canvas's shape: Gemini only draws its tiers, and a blueprint of another
    #: shape would be stretched onto the canvas. Empty allows any ratio.
    aspects: tuple[str, ...] = ()
    #: The user's ratio from ``config.toml``, one of :attr:`aspects`; ``None``
    #: leaves it to the spec session, which asks.
    aspect: str | None = None

    def aspect_problem(self, ratio: float) -> str | None:
        """Why the figure cannot take ``ratio`` (width / height), or ``None``."""
        if not 1 / OPENAI_MAX_RATIO <= ratio <= OPENAI_MAX_RATIO:
            return f"the aspect ratio {ratio:.3g} is beyond 1:3 to 3:1"
        if self.aspects and not any(
            same_ratio(ratio, parse_ratio(item)) for item in self.aspects
        ):
            return (
                f"the aspect ratio {ratio:.3g} is not one the image models draw; "
                f"choose one of {', '.join(self.aspects)} ([image] aspects in config.toml)"
            )
        return None

    def resolve_aspect(self, requested: float | None) -> float | None:
        """The run's aspect ratio: the one asked for (command line, ``/figo-paper``),
        else ``[image] aspect``, else ``None``, which the spec session asks.

        Raises:
            ValueError: If the ratio is not one the figure may take.
        """
        ratio = requested
        if ratio is None and self.aspect is not None:
            ratio = parse_ratio(self.aspect)
        if ratio is not None and (problem := self.aspect_problem(ratio)):
            raise ValueError(problem)
        return ratio

    @property
    def candidates(self) -> int:
        return len(self.models) * self.directions

    def endpoints(self, model: ImageModel) -> list[ImageModel]:
        """Where a candidate of ``model`` is drawn: the model first, then the
        fallbacks in order."""
        return [model, *self.fallbacks]

    @classmethod
    def from_config(
        cls,
        config: Mapping[str, Any] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> ImageSettings:
        """Settings from the ``[image]`` table of ``config.toml``.

        Raises:
            ValueError: If no model is configured, a model lacks a field or a
                key, or the models and directions make more than
                :data:`MAX_CANDIDATES` candidates.
        """
        table = (load_config() if config is None else config).get("image", {})
        environ = os.environ if environ is None else environ
        if not table.get("models"):
            raise ValueError(
                "no image model configured: add an [[image.models]] table to config.toml "
                "(api, base_url, model, api_key); see docs/design.md §16"
            )
        # An entry with ``enabled = false`` stays configured but draws nothing
        # (``figo image use`` switches between entries).
        enabled = [
            (index, entry)
            for index, entry in enumerate(table["models"])
            if entry.get("enabled", True)
        ]
        if not enabled:
            raise ValueError(
                "every [[image.models]] entry has enabled = false; "
                "choose the ones that draw with `figo image use`"
            )
        models = [parse_model(entry, index, environ) for index, entry in enabled]
        # A fallback names only what differs from the first drawing model,
        # usually the relay and its key; the rest (api, model, size, quality)
        # is inherited.
        first = enabled[0][1]
        inherited = {key: first[key] for key in INHERITED if key in first}
        fallbacks = [
            parse_model({**inherited, **entry}, index, environ, table="image.fallbacks")
            for index, entry in enumerate(table.get("fallbacks") or [])
        ]
        directions = int(table.get("directions", 1))
        if directions < 1:
            raise ValueError("[image] directions must be at least 1")
        # A fallback draws the same candidates, so it must draw the same ratios.
        aspects, aspect = _aspects(table, [*models, *fallbacks])
        settings = cls(
            models=models,
            fallbacks=fallbacks,
            directions=directions,
            aspects=aspects,
            aspect=aspect,
        )
        if settings.candidates > MAX_CANDIDATES:
            raise ValueError(
                f"{len(models)} image model(s) x {directions} direction(s) make "
                f"{settings.candidates} candidates; at most {MAX_CANDIDATES} fit one choice"
            )
        return settings


def _aspects(
    table: Mapping[str, Any], models: Sequence[ImageModel]
) -> tuple[tuple[str, ...], str | None]:
    """``aspects`` and ``aspect`` of the ``[image]`` table, checked against the models.

    Without ``aspects``, a configured Gemini model limits the choice to its
    tiers; gpt-image draws any ratio up to 3:1, so alone it limits nothing.
    """
    gemini = any(model.api == "gemini" for model in models)
    aspects = tuple(
        str(item) for item in table.get("aspects", GEMINI_ASPECTS if gemini else ())
    )
    for item in aspects:
        ratio = parse_ratio(item)  # ValueError names the bad entry
        if not 1 / OPENAI_MAX_RATIO <= ratio <= OPENAI_MAX_RATIO:
            raise ValueError(f"[image] aspects: {item} is beyond 1:3 to 3:1")
        if gemini and item not in GEMINI_ASPECTS:
            raise ValueError(
                f"[image] aspects: Gemini cannot draw {item}; its ratios are "
                f"{', '.join(GEMINI_ASPECTS)}"
            )
    aspect = str(table.get("aspect") or "").strip() or None
    if aspect is not None:
        parse_ratio(aspect)  # ValueError names a malformed ratio
        if aspects and aspect not in aspects:
            raise ValueError(
                f"[image] aspect = {aspect!r} is not in aspects ({', '.join(aspects)})"
            )
    return aspects, aspect


def parse_model(
    entry: Mapping[str, Any],
    index: int,
    environ: Mapping[str, str],
    *,
    table: str = "image.models",
) -> ImageModel:
    where = f"[[{table}]] #{index + 1}"
    api = check_api(str(entry.get("api", DEFAULT_API)), where)
    for key in ("model", "base_url"):
        if not str(entry.get(key, "")).strip():
            raise ValueError(f"{where}: {key} is missing")
    size = str(entry.get("size", DEFAULT_SIZE)).upper()
    if size not in SIZES:
        raise ValueError(
            f"{where}: size must be one of {', '.join(SIZES)}, not {size!r}"
        )
    key = str(entry.get("api_key", "")).strip()
    if not key and (name := str(entry.get("key_env", "")).strip()):
        key = environ.get(name, "").strip()
    if not key:
        raise ValueError(
            f"{where}: no key; set api_key, or key_env to an environment variable"
        )
    return ImageModel(
        api=api,  # type: ignore[arg-type]
        model=str(entry["model"]),
        base_url=str(entry["base_url"]).rstrip("/"),
        quality=str(entry.get("quality", "high")),
        size=size,
        api_key=key,
    )


@dataclass
class ImageResult:
    """One generated image, or why there is none, with its provenance."""

    png: bytes | None
    #: What was asked and what came back: API, model, size, prompt, input
    #: images, time, usage, and any error. Never holds the key.
    provenance: dict[str, Any] = field(default_factory=dict)

    @property
    def error(self) -> str | None:
        return self.provenance.get("error")


def openai_size(aspect_ratio: float, size: str = DEFAULT_SIZE) -> tuple[int, int]:
    """The gpt-image size for an aspect ratio at a tier: its :data:`OPENAI_PIXELS`, in 16s.

    The ratio is clamped to 1:3..3:1 first; rounding to multiples of 16 moves
    it by well under 1% at this size.
    """
    ratio = min(max(aspect_ratio, 1 / OPENAI_MAX_RATIO), OPENAI_MAX_RATIO)
    width = math.sqrt(OPENAI_PIXELS[size] * ratio)
    height = width / ratio
    scale = min(1.0, OPENAI_MAX_EDGE / max(width, height))

    def sixteen(value: float) -> int:
        return max(16, round(value * scale / 16) * 16)

    width_px, height_px = sixteen(width), sixteen(height)
    # Rounding may step past 3:1 at the extremes; trim the long side back.
    while max(width_px, height_px) > OPENAI_MAX_RATIO * min(width_px, height_px):
        if width_px > height_px:
            width_px -= 16
        else:
            height_px -= 16
    assert OPENAI_MIN_PIXELS <= width_px * height_px <= OPENAI_MAX_PIXELS
    return width_px, height_px


#: Opens a gpt-image prompt drawn on :func:`blank_canvas`.
ON_CANVAS = (
    "The attached image is a blank white canvas. Draw the complete figure described "
    "below onto it, filling the canvas."
)


def blank_canvas(aspect_ratio: float, size: str = DEFAULT_SIZE) -> bytes:
    """A white PNG of the gpt-image size for ``aspect_ratio`` at tier ``size``.

    A gpt-image request without input images is sent as an edit of this canvas
    rather than as a plain generation. A relay may put a
    model in front of the image endpoint that reads a prompt describing photos
    inside a figure ("a small photo of a desk") as a request to edit a photo it
    was not given, and refuses it; the same prompt with a blank canvas attached
    goes through. The canvas also fixes the output size.
    """
    from PIL import Image

    return encode_png(Image.new("RGB", openai_size(aspect_ratio, size), "white"))


def gemini_aspect(aspect_ratio: float) -> str:
    """The Gemini aspect ratio closest to ``aspect_ratio`` on a log scale."""

    def value(text: str) -> float:
        width, height = text.split(":")
        return int(width) / int(height)

    return min(
        GEMINI_ASPECTS, key=lambda item: abs(math.log(value(item) / aspect_ratio))
    )


def generate_image(
    prompt: str,
    *,
    aspect_ratio: float,
    model: ImageModel,
    images: Sequence[tuple[str, bytes]] = (),
    references: Sequence[tuple[str, bytes]] = (),
    system: str = "",
    transparent: bool = False,
    canvas: tuple[int, int] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> ImageResult:
    """Generate one image; failures come back in the result, never raised.

    Args:
        prompt: The user prompt: what this figure shows.
        aspect_ratio: Wanted width / height.
        model: Which model, where, and its key.
        images: Input images as ``(file name, PNG bytes)``: the sketch, or the
            candidate an edit starts from.
        references: Style reference images, after ``images``; the prompt says
            what to take from them.
        transparent: Ask for a transparent background. Only gpt-image takes
            the request; callers clear the background themselves where the
            model draws one (``figo.assets.background``).
        canvas: gpt-image only: the exact output size, in place of the one
            the aspect ratio and the model's tier give; it must follow the
            API's size rules (:data:`OPENAI_MIN_PIXELS` and the rest).
        system: Fixed instructions over every prompt. Gemini takes them as
            ``systemInstruction``; the OpenAI images API has no such field, so
            they go before the prompt, separated by a blank line. Without input
            images, gpt-image draws on :func:`blank_canvas`.
        transport: HTTP transport, for tests.
    """
    provenance: dict[str, Any] = {
        "api": model.api,
        "model": model.model,
        "prompt": prompt,
        "system": bool(system),
        "input_images": [name for name, _ in images],
        "references": [name for name, _ in references],
    }
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            if model.api == "openai":
                # An edit changes the first input image, so without one to
                # redraw the figure goes on a blank canvas, references after it.
                if not images:
                    images = [("canvas.png", blank_canvas(aspect_ratio, model.size))]
                    prompt = f"{ON_CANVAS}\n\n{prompt}"
                    provenance["canvas"] = True
                text = f"{system.strip()}\n\n{prompt}" if system.strip() else prompt
                image, details = _openai(
                    client,
                    text,
                    aspect_ratio,
                    model,
                    [*images, *references],
                    transparent=transparent,
                    canvas=canvas,
                )
            else:
                image, details = _gemini(
                    client, prompt, aspect_ratio, model, [*images, *references], system
                )
        provenance.update(details)
        png = _as_png(image)
    except _ApiError as exc:
        provenance.update(exc.details, error=str(exc))
        png = None
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ImportError,  # Pillow, from the optional ``blueprint`` extra
    ) as exc:
        provenance["error"] = f"{type(exc).__name__}: {exc}"
        png = None
    provenance["elapsed_s"] = round(time.perf_counter() - started, 1)
    if png is not None:
        logger.info(
            "%s image %s in %.0f s",
            model.model,
            provenance.get("size") or provenance.get("aspect_ratio"),
            provenance["elapsed_s"],
        )
    return ImageResult(png, provenance)


class _ApiError(Exception):
    """The API answered, but with no image; ``details`` go into the provenance."""

    def __init__(self, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.details = details


def _openai(
    client: httpx.Client,
    prompt: str,
    aspect_ratio: float,
    model: ImageModel,
    images: Sequence[tuple[str, bytes]],
    *,
    transparent: bool = False,
    canvas: tuple[int, int] | None = None,
) -> tuple[bytes, dict[str, Any]]:
    width, height = canvas or openai_size(aspect_ratio, model.size)
    endpoint = "edits" if images else "generations"
    details: dict[str, Any] = {
        "endpoint": endpoint,
        "size": f"{width}x{height}",
        "quality": model.quality,
    }
    fields = {
        "model": model.model,
        "prompt": prompt,
        "size": details["size"],
        "quality": model.quality,
        "n": 1,
    }
    if transparent:
        fields |= {"background": "transparent", "output_format": "png"}
        details["background"] = "transparent"
    url = f"{model.base_url}/images/{endpoint}"
    headers = {"Authorization": f"Bearer {model.api_key}"}
    if images:
        # The edits endpoint is multipart; ``image`` repeats once per input.
        files = [("image", (name, data, "image/png")) for name, data in images]
        response = client.post(
            url,
            headers=headers,
            data={name: str(value) for name, value in fields.items()},
            files=files,
        )
    else:
        response = client.post(url, headers=headers, json=fields)
    if response.status_code != 200:
        raise _ApiError(f"HTTP {response.status_code}: {response.text[:500]}", details)
    body = response.json()
    item = (body.get("data") or [{}])[0]
    details.update(usage=body.get("usage"), revised_prompt=item.get("revised_prompt"))
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"]), details
    if item.get("url"):
        # Some relays return a link instead of the image itself. It is fetched
        # without the key, which belongs to the API alone, and not kept in the
        # provenance because it may be signed.
        return client.get(item["url"]).content, details
    raise _ApiError("the response holds no image", details)


def _gemini(
    client: httpx.Client,
    prompt: str,
    aspect_ratio: float,
    model: ImageModel,
    images: Sequence[tuple[str, bytes]],
    system: str,
) -> tuple[bytes, dict[str, Any]]:
    ratio = gemini_aspect(aspect_ratio)
    details: dict[str, Any] = {
        "endpoint": "generateContent",
        "aspect_ratio": ratio,
        "image_size": model.size,
    }
    parts: list[dict[str, Any]] = [{"text": prompt}]
    parts += [
        {
            "inline_data": {
                "mime_type": "image/png",
                "data": base64.b64encode(data).decode(),
            }
        }
        for _, data in images
    ]
    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": ratio, "imageSize": model.size},
        },
    }
    if system.strip():
        body["systemInstruction"] = {"parts": [{"text": system.strip()}]}
    response = client.post(
        f"{model.base_url}/models/{model.model}:generateContent",
        headers={"x-goog-api-key": model.api_key or ""},
        json=body,
    )
    if response.status_code != 200:
        raise _ApiError(f"HTTP {response.status_code}: {response.text[:500]}", details)
    answer = response.json()
    details["usage"] = answer.get("usageMetadata")
    for candidate in answer.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            # The REST API answers in camelCase; some relays keep snake_case.
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"]), details
    reason = next(
        (
            c.get("finishReason")
            for c in answer.get("candidates") or []
            if c.get("finishReason")
        ),
        None,
    )
    raise _ApiError(f"the response holds no image (finish reason: {reason})", details)


def _as_png(data: bytes) -> bytes:
    """The image as PNG; JPEG and WebP answers are converted.

    Raises:
        ValueError: If the bytes are not an image Pillow can read.
    """
    if data.startswith(PNG_MAGIC):
        return data
    try:
        return encode_png(open_rgb(data))
    except ImportError as exc:
        raise ValueError(
            "the image is not a PNG, and converting it needs the 'blueprint' extra"
        ) from exc
    except OSError as exc:
        raise ValueError("the response holds no readable image") from exc
