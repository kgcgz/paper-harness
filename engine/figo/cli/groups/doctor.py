"""``figo doctor``: what this checkout needs before a run (:mod:`figo.cli.doctor`)."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from typing import Any

from figo.cli.catalog import Action
from figo.cli.output import show, table

HELP = {"doctor": "check what this install needs before a run"}
ACTIONS = (
    Action("doctor", "", ("doctor",), "check what this install needs before a run"),
)


def register(commands: Any) -> None:
    doctor = commands.add_parser(
        "doctor", help="check what this install needs before a run"
    )
    doctor.set_defaults(handler=_doctor)


def _doctor(args: argparse.Namespace) -> int:
    from figo.cli.doctor import run_checks

    rows = [asdict(check) for check in run_checks()]
    show(table(rows, ["level", "name", "detail"]), rows)
    return 1 if any(row["level"] == "fail" for row in rows) else 0
