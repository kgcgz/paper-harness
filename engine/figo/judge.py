"""The judge: a vision-language model that reads figures, from ``config.toml``.

The libraries ask it to label and analyze their figures and posters
(``figo library label``, ``analyze``), through :meth:`Judge.consult`.
``[[judges]]`` lists judges; the first is used unless one is named.
Each table has ``api`` (``openai`` for any OpenAI-compatible
``/chat/completions`` route, or ``gemini`` for ``generateContent``),
``base_url``, ``model``, and ``api_key`` (or ``key_env``). Pick a judge from
another vendor than the image model, so it has no stake in the result.
"""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from figo.utils.apis import Api, check_api
from figo.utils.config import load_config

#: Temperature 1 and a long answer allowed: a reasoning model thinks before
#: it answers. 32k rather than its 50k, which relays reject
#: for some models.
TEMPERATURE = 1.0
MAX_OUTPUT_TOKENS = 32_000
#: A reasoning judge may think for minutes.
TIMEOUT_S = 600.0
#: Instructions over a consult: the prompt names the files it asks about.
CONSULT_SYSTEM = (
    "Answer the question about the attached files, each sent after its name."
)
#: Image formats sent, by their leading bytes.
MIME_TYPES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}

#: A part of the user message: text, or an image's bytes (PNG or JPEG), sent
#: unchanged, so the judge sees every pixel.
Part = str | bytes


def judge_tables(config: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The ``[[judges]]`` tables of ``config``."""
    return list(config.get("judges") or [])


@dataclass(frozen=True)
class Judge:
    api: Api
    model: str
    base_url: str
    api_key: str = field(repr=False)

    @classmethod
    def from_config(
        cls,
        model: str | None = None,
        config: Mapping[str, Any] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> Judge:
        """The named judge, or the first one in ``[[judges]]``.

        Raises:
            ValueError: If no judge, or no judge by that name, is configured,
                or the table lacks a field or a key.
        """
        config = load_config() if config is None else config
        entries = judge_tables(config)
        if not entries:
            raise ValueError(
                "no judge configured: add a [[judges]] table to config.toml "
                "(api, base_url, model, api_key)"
            )
        chosen = [e for e in entries if model is None or e.get("model") == model]
        if not chosen:
            raise ValueError(f"no [[judges]] table has model = {model!r}")
        entry = chosen[0]
        api = check_api(str(entry.get("api", "openai")), "[[judges]]")
        for key in ("model", "base_url"):
            if not str(entry.get(key, "")).strip():
                raise ValueError(f"[[judges]]: {key} is missing")
        environ = os.environ if environ is None else environ
        key = (
            str(entry.get("api_key", "")).strip()
            or environ.get(str(entry.get("key_env", "")), "").strip()
        )
        if not key:
            raise ValueError("[[judges]]: no key; set api_key or key_env")
        return cls(api, str(entry["model"]), str(entry["base_url"]).rstrip("/"), key)  # type: ignore[arg-type]

    def consult(self, prompt: str, files: Mapping[str, bytes]) -> str:
        """Answer ``prompt`` about ``files`` (images), each sent after its name,
        as :data:`figo.planner.base.Consult`: the library's readings use it.

        Raises:
            httpx.HTTPError: If the request fails.
        """
        parts: list[Part] = [prompt]
        for name, data in files.items():
            parts += [f"File {name}:", data]
        with httpx.Client(timeout=TIMEOUT_S) as client:
            return self.ask(CONSULT_SYSTEM, parts, client)

    def ask(self, system: str, parts: Sequence[Part], client: httpx.Client) -> str:
        """The judge's answer text to ``system`` and the user message ``parts``.

        Raises:
            httpx.HTTPError: If the request fails.
            KeyError, IndexError: If the response has no answer.
        """
        if self.api == "openai":
            content = [
                {"type": "text", "text": p}
                if isinstance(p, str)
                else {"type": "image_url", "image_url": {"url": f"data:{mime_type(p)};base64,{_base64(p)}"}}
                for p in parts
            ]  # fmt: skip
            response = client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "temperature": TEMPERATURE,
                    "max_tokens": MAX_OUTPUT_TOKENS,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": content},
                    ],
                },
            )
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"] or ""
        gemini_parts = [
            {"text": p}
            if isinstance(p, str)
            else {"inline_data": {"mime_type": mime_type(p), "data": _base64(p)}}
            for p in parts
        ]
        response = client.post(
            f"{self.base_url}/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": gemini_parts}],
                "generationConfig": {
                    "temperature": TEMPERATURE,
                    "maxOutputTokens": MAX_OUTPUT_TOKENS,
                },
            },
        )
        response.raise_for_status()
        answer = response.json()["candidates"][0]["content"]["parts"]
        # Thought parts are the judge's reasoning, not its answer.
        return "".join(p.get("text", "") for p in answer if not p.get("thought"))


def mime_type(image: bytes) -> str:
    """``image``'s media type.

    Raises:
        ValueError: If the image is neither PNG nor JPEG.
    """
    for magic, mime in MIME_TYPES.items():
        if image.startswith(magic):
            return mime
    raise ValueError("the judge takes PNG or JPEG images")


def _base64(image: bytes) -> str:
    return base64.b64encode(image).decode("ascii")
