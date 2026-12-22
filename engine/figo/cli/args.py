"""Argument types shared by the command groups: each validates at the boundary."""

from __future__ import annotations

import argparse
from pathlib import Path

from figo.figure.pack import DELIVERABLES
from figo.imagegen import parse_ratio
from figo.sources.paper import Mask


def positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive number, got {text!r}")
    return value


def aspect(text: str) -> float:
    """``2.4``, ``16:9``, ``16/9``, or ``1200x500``; ``ImageSettings.resolve_aspect``
    checks it against the ratios the image models draw."""
    try:
        return parse_ratio(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def mask(text: str) -> Mask:
    try:
        return Mask.parse(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def copy_target(text: str) -> Path:
    path = Path(text).expanduser()
    if path.suffix.lower() not in DELIVERABLES:
        raise argparse.ArgumentTypeError(
            f"must end in {', '.join(DELIVERABLES)}, got {text!r}"
        )
    return path.resolve()


def arxiv_month(text: str) -> str:
    """An arXiv month as its ids start, e.g. ``2401``."""
    if len(text) != 4 or not text.isdigit() or not 1 <= int(text[2:]) <= 12:
        raise argparse.ArgumentTypeError(f"{text!r} is not YYMM, e.g. 2401")
    return text
