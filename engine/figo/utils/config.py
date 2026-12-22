"""User-level locations, the user's ``config.toml``, and run stamps."""

from __future__ import annotations

import copy
import os
import time
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

#: The source checkout this package runs from (an editable install); under a
#: normal install this is ``site-packages``, which holds no data.
CHECKOUT = Path(__file__).resolve().parents[2]
#: Whether the package sits in a source tree (``figo/`` and ``pyproject.toml``
#: side by side) rather than in a site-packages directory.
IN_CHECKOUT = (CHECKOUT / "pyproject.toml").is_file() and (CHECKOUT / "figo").is_dir()
#: The template a user copies to ``home_dir()/config.toml``; it ships in the
#: package so an installed figo has it too.
CONFIG_TEMPLATE = Path(__file__).resolve().parents[1] / "config.example.toml"


def home_dir() -> Path:
    """Root of the user's Figo data: packs, preferences, styles, libraries.

    A checkout keeps the data next to the code, in directories git ignores
    (see ``.gitignore``). An installed figo has no checkout to write to, so
    the data goes in ``~/.figo``. ``FIGO_HOME`` overrides both, for example
    to keep the data on another drive.
    """
    env = os.environ.get("FIGO_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return CHECKOUT if IN_CHECKOUT else Path.home() / ".figo"


#: The task folders under ``packs/``.
PACK_KINDS = ("paper", "edit", "poster")


def packs_dir(kind: str | None = None) -> Path:
    """Directory that holds packs, by task kind (``paper``, ``edit``, ``poster``).

    Packs go in ``packs/<kind>/``; ``kind=None`` is the root.
    """
    root = home_dir() / "packs"
    if kind is None:
        return root
    if kind not in PACK_KINDS:
        raise ValueError(f"unknown pack kind {kind!r}; choose from {PACK_KINDS}")
    return root / kind


def cache_dir() -> Path:
    """Downloads kept between runs, such as arXiv papers (``docs/design.md`` §16)."""
    return home_dir() / "cache"


def run_stamp() -> str:
    """Sortable local timestamp such as ``20261110-213000``."""
    return time.strftime("%Y%m%d-%H%M%S")


#: The last parsed ``config.toml`` and the ``(path, mtime_ns, size)`` it was read at.
_CACHE: dict[str, Any] = {}


def load_config() -> dict[str, Any]:
    """The user's ``<home>/config.toml`` (``docs/design.md`` §16); empty if absent.

    Raises:
        ValueError: If the file is not valid TOML.
    """
    path = home_dir() / "config.toml"
    if not path.is_file():
        return {}
    # Parsed once per version of the file: a long-lived process reads it for
    # every task and still sees an edit at once. Callers get a copy to change freely.
    stat = path.stat()
    stamp = (path, stat.st_mtime_ns, stat.st_size)
    if _CACHE.get("stamp") != stamp:
        try:
            parsed = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{path} is not valid TOML: {exc}") from exc
        _CACHE.update(stamp=stamp, config=parsed)
    return copy.deepcopy(_CACHE["config"])


def get_font_set_name(config: Mapping[str, Any] | None = None) -> str | None:
    """The font set named in the ``[font]`` table of ``config.toml`` (``set = "..."``).

    Returns:
        The set's name, or ``None`` if the config does not name one.
    """
    if config is None:
        config = load_config()
    return config.get("font", {}).get("set")
