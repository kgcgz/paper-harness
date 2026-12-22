"""The image models of the revise stage: ``[[edit.models]]`` in ``config.toml``.

An entry is gpt-image (``api = "openai"``, the default here) or Gemini
(``api = "gemini"``); :func:`figo.edit.revise.paste.canvas_for` fits the image
to each one's sizes. Entries with ``enabled = false`` stay configured; ``figo
editer use`` switches between them. The candidates of one round are drawn by
the enabled models in turn.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from figo.imagegen import ImageModel, parse_model
from figo.utils.config import load_config

TABLE = "edit.models"


@dataclass
class EditSettings:
    models: list[ImageModel] = field(default_factory=list)

    @classmethod
    def from_config(
        cls,
        config: Mapping[str, Any] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> EditSettings:
        """Settings from the ``[edit]`` table.

        Raises:
            ValueError: If no entry is configured or enabled, or an entry lacks
                a field or a key, or names an unknown API.
        """
        table = (load_config() if config is None else config).get("edit", {})
        environ = os.environ if environ is None else environ
        entries = list(enumerate(table.get("models") or []))
        if not entries:
            raise ValueError(
                "no edit model configured: add an [[edit.models]] table to "
                "config.toml (base_url, model, api_key of a gpt-image or Gemini model); "
                "see docs/edit.md"
            )
        enabled = [(i, e) for i, e in entries if e.get("enabled", True)]
        if not enabled:
            raise ValueError(
                "every [[edit.models]] entry has enabled = false; "
                "choose one with `figo editer use`"
            )
        return cls(
            [
                parse_model({"api": "openai", **e}, i, environ, table=TABLE)
                for i, e in enabled
            ]
        )
