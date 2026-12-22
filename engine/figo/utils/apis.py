"""The model APIs Figo speaks, shared by the image models (figo.imagegen) and
the vision judge (figo.judge).

A provider is one wire format: ``openai`` for OpenAI's API and relays that
copy it, ``gemini`` for Google's. Adding one means a request function in
each module that uses it; this list is where both modules learn its name.
"""

from __future__ import annotations

from typing import Literal, cast, get_args

Api = Literal["openai", "gemini"]
#: The same names, for validating config values.
APIS: tuple[str, ...] = get_args(Api)


def check_api(api: str, where: str) -> Api:
    """``api`` if Figo speaks it; else a ValueError naming ``where``."""
    if api not in APIS:
        raise ValueError(f"{where}: api must be one of {', '.join(APIS)}, not {api!r}")
    return cast(Api, api)
