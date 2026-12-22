"""``figo image``: the image models that draw the blueprint, from ``config.toml``.

``show`` lists every ``[[image.models]]`` entry and whether the settings hold;
``use`` chooses which entries draw: the others stay in the file with
``enabled = false``, so switching back needs no keys typed again. Keys are
written by hand in ``config.toml`` and never shown, only whether one is set.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from figo.cli.catalog import Action, Arg
from figo.cli.output import fields, show, table
from figo.utils.config import CONFIG_TEMPLATE, home_dir, load_config

HELP = {"Imager": "the image models that draw the blueprint: show, switch"}
ACTIONS = (
    Action("Imager", "show", ("image", "show"),
           "the image models in config.toml, which draw, and whether the settings hold"),
    Action("Imager", "use", ("image", "use"),
           "choose the image models that draw the blueprint candidates",
           (Arg("models", "Which image models draw?", source="image-model", many=True),),
           level="confirm", effect="rewrites config.toml: the chosen [[image.models]] "
           "entries draw, the others get enabled = false"),
)  # fmt: skip


def register(commands: Any) -> None:
    image = commands.add_parser(
        "image", help="the image models that draw the blueprint: show, use"
    )
    steps = image.add_subparsers(dest="action", required=True)
    steps.add_parser("show", help="the configured image models and which draw")
    use = steps.add_parser("use", help="choose the image models that draw")
    use.add_argument(
        "models", nargs="+", help="model names or entry numbers (see `figo image show`)"
    )
    image.set_defaults(handler=_image)


def _image(args: argparse.Namespace) -> int:
    from figo.imagegen import ImageSettings

    if args.action == "use":
        switch(args.models, "image", ImageSettings.from_config)
    return _show()


def entries(
    config: dict[str, Any] | None = None, table: str = "image"
) -> list[dict[str, Any]]:
    """Every ``[[<table>.models]]`` entry as a row, without its key: ``number``
    (from 1), ``value`` (the model name, or the number when names repeat),
    and the fields ``show`` prints."""
    models = (load_config() if config is None else config).get(table, {})
    models = models.get("models") or []
    names = [str(m.get("model", "")) for m in models]
    default_api = "openai" if table == "edit" else "gemini"
    return [
        {
            "number": number,
            "value": name if names.count(name) == 1 else str(number),
            "model": name,
            "api": m.get("api", default_api),
            "base_url": m.get("base_url", ""),
            "size": m.get("size", ""),
            "key": _key(m),
            "draws": "yes" if m.get("enabled", True) else "no",
        }
        for number, (name, m) in enumerate(zip(names, models, strict=True), start=1)
    ]


def _key(entry: dict[str, Any]) -> str:
    """Whether the entry has a key, never the key itself."""
    if str(entry.get("api_key", "")).strip():
        return "set"
    if name := str(entry.get("key_env", "")).strip():
        return f"${name}" + ("" if os.environ.get(name, "").strip() else " (unset)")
    return "missing"


def _show() -> int:
    """Every entry, then whether the settings hold and what they draw."""
    from figo.imagegen import ImageSettings

    rows = entries()
    try:
        settings = ImageSettings.from_config()
        status = "ok"
        summary = {
            "candidates": f"{len(settings.models)} model(s) x "
            f"{settings.directions} direction(s) = {settings.candidates}",
            "aspect": settings.aspect or "asked each run",
            "fallbacks": len(settings.fallbacks) or None,
        }
    except ValueError as exc:
        status, summary = f"fails: {exc}", {}
    columns = ["number", "model", "api", "base_url", "size", "key", "draws"]
    markdown = "\n\n".join(
        [table(rows, columns), fields({"settings": status, **summary})]
    )
    # A failing setting is part of the report, not a failed command.
    show(markdown, {"models": rows, "settings": status, **summary})
    return 0


def switch(
    picked: list[str], table: str, check: Callable[[dict[str, Any]], Any]
) -> None:
    """Enable the ``[[<table>.models]]`` entries ``picked`` names and disable
    the rest, then write ``config.toml`` only if ``check`` (the settings'
    ``from_config``) accepts the result.

    Raises:
        ValueError: If a name matches no entry, or the new settings fail
            (a missing key, more candidates than one choice shows).
    """
    import tomlkit

    path = _config_path()
    # tomlkit keeps the file's comments and layout; only `enabled` changes.
    document = tomlkit.parse(path.read_text(encoding="utf-8"))
    models = document.get(table, {}).get("models") or []
    rows = entries(document.unwrap(), table)
    chosen: set[int] = set()
    for word in picked:
        found = [r["number"] for r in rows if word in (r["value"], str(r["number"]))]
        if not found:
            raise ValueError(
                f"no [[{table}.models]] entry {word!r}; one of "
                f"{', '.join(r['value'] for r in rows) or '(none configured)'}"
            )
        chosen.update(found)
    for number, entry in enumerate(models, start=1):
        if number in chosen:
            entry.pop("enabled", None)  # drawing is the default
        else:
            entry["enabled"] = False
    check(document.unwrap())  # ValueError: nothing is written
    path.write_text(tomlkit.dumps(document), encoding="utf-8")


def _config_path() -> Path:
    path = home_dir() / "config.toml"
    if not path.is_file():
        raise ValueError(f"{path} does not exist; copy {CONFIG_TEMPLATE} to it")
    return path
