"""``figo doctor``: what this install needs before a run, one line per check.

Each check says what it found and, when something is missing, the command
that fixes it. A failed check makes a run fail; a warning does not.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from figo.utils.config import CHECKOUT, CONFIG_TEMPLATE, home_dir, load_config
from figo.utils.extras import EXTRAS, install_hint, missing

#: The extension, which pi loads from this checkout (``pi install ./pi``).
EXTENSION = CHECKOUT / "pi"
#: pi's settings, where ``pi install`` records packages.
PI_SETTINGS = Path.home() / ".pi" / "agent" / "settings.json"


@dataclass(frozen=True)
class Check:
    name: str
    level: Literal["ok", "warn", "fail"]
    detail: str


def run_checks() -> list[Check]:
    checks: list[Callable[[], Check]] = [
        _config,
        _extras,
        _images,
        _judge,
        _browser,
        _pi,
        _extension,
        _terminal_images,
    ]
    return [check() for check in checks]


def _config() -> Check:
    path = home_dir() / "config.toml"
    if not path.is_file():
        return Check(
            "config",
            "fail",
            f"no {path}; run `cp {CONFIG_TEMPLATE} {path}` and fill in your keys",
        )
    try:
        load_config()
    except ValueError as exc:
        return Check("config", "fail", f"{path}: {exc}")
    return Check("config", "ok", str(path))


def _extras() -> Check:
    """Every extra a run uses; one missing fails that run before it starts."""
    absent = missing()
    if absent:
        names = ", ".join(
            f"{extra} ({' '.join(modules)})" for extra, modules in absent.items()
        )
        return Check("extras", "fail", f"missing {names}; {install_hint(list(absent))}")
    return Check("extras", "ok", ", ".join(EXTRAS))


def _images() -> Check:
    from figo.imagegen import ImageSettings

    try:
        settings = ImageSettings.from_config()
    except (ValueError, OSError) as exc:
        return Check("image models", "fail", str(exc))
    names = ", ".join(model.model for model in settings.models)
    detail = f"{names}; {settings.candidates} candidates"
    if settings.fallbacks:
        detail += f"; {len(settings.fallbacks)} fallback endpoint(s)"
    return Check("image models", "ok", detail)


def _judge() -> Check:
    from figo.imagegen import ImageSettings
    from figo.judge import Judge, judge_tables

    config = load_config()
    if not judge_tables(config):
        return Check(
            "judge",
            "warn",
            "none configured; only `figo library label` and `analyze` need one",
        )
    try:
        judge = Judge.from_config(config=config)
        images = ImageSettings.from_config(config)
        image_keys = {model.api_key for model in (*images.models, *images.fallbacks)}
    except ValueError as exc:
        return Check("judge", "fail", str(exc))
    # The judge must not share a key with the image models (docs/design.md §16).
    if judge.api_key in image_keys:
        return Check(
            "judge", "fail", f"{judge.model} uses an image model's key; give it its own"
        )
    return Check("judge", "ok", judge.model)


def _browser() -> Check:
    from figo.canvas.render import open_renderer

    try:
        open_renderer().close()
    except RuntimeError as exc:
        return Check("browser", "fail", f"{exc}; run `playwright install chromium`")
    return Check("browser", "ok", "renders")


def _pi() -> Check:
    if shutil.which("pi") is None:
        return Check(
            "pi", "warn", "not installed; the terminal UI needs it (docs/pi.md)"
        )
    found = subprocess.run(
        ["pi", "--version"], capture_output=True, text=True, check=False
    ).stdout.strip()
    if not EXTENSION.is_dir():
        # An installed figo ships no extension, so there is no pin to compare.
        return Check("pi", "ok", f"{found}; the extension comes from a checkout")
    # pi is pinned to the version the extension is built and tested against: the
    # hooks it relies on (agent_before_settle, tool_call) change between releases.
    pinned = json.loads((EXTENSION / "package.json").read_text(encoding="utf-8"))[
        "devDependencies"
    ]["@earendil-works/pi-coding-agent"]
    if found != pinned:
        return Check(
            "pi",
            "fail",
            f"{found}; figo is pinned to pi {pinned}: switch back to it "
            f"(~/.pi/agent/install/releases/{pinned}) or update the pin in pi/package.json",
        )
    return Check("pi", "ok", f"{found} (pinned)")


def _extension() -> Check:
    if not EXTENSION.is_dir():
        # An installed figo ships no extension: pi loads it from a checkout.
        return Check("pi extension", "warn", f"none at {EXTENSION}")
    if shutil.which("pi") is None:
        return Check("pi extension", "warn", "pi is not installed")
    packages = []
    if PI_SETTINGS.is_file():
        packages = json.loads(PI_SETTINGS.read_text(encoding="utf-8")).get(
            "packages", []
        )
    for package in packages:
        source = package["source"] if isinstance(package, dict) else package
        # Local sources are recorded relative to the settings file.
        if (PI_SETTINGS.parent / source).resolve() == EXTENSION.resolve():
            return Check("pi extension", "ok", str(EXTENSION))
    return Check(
        "pi extension", "warn", f"not registered; run `pi install {EXTENSION}`"
    )


def _terminal_images() -> Check:
    """pi shows no pictures in VS Code's terminal unless told its protocol."""
    if os.environ.get("TERM_PROGRAM") != "vscode":
        return Check("pictures", "ok", "pi detects this terminal itself")
    if os.environ.get("PI_IMAGE_PROTOCOL"):
        return Check(
            "pictures", "ok", f"PI_IMAGE_PROTOCOL={os.environ['PI_IMAGE_PROTOCOL']}"
        )
    return Check(
        "pictures",
        "warn",
        "VS Code's terminal: add `export PI_IMAGE_PROTOCOL=iterm2` to your shell's "
        "startup file (~/.bashrc, or ~/.zshrc on macOS) and "
        'set "terminal.integrated.enableImages": true',
    )
