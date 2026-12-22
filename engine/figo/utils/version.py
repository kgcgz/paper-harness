"""Which code ran: the checkout's commit, recorded with every agent session.

Packs outlive the code that made them; a run made under old checks or an old
representation can mislead. Recording the commit lets a reader tell which
code a run used.
"""

from __future__ import annotations

import subprocess
from functools import cache
from pathlib import Path

#: The checkout: the folder that holds the ``figo`` package.
CHECKOUT = Path(__file__).resolve().parents[2]


@cache
def code_version() -> str | None:
    """The checkout's commit (12 hex digits), ``+dirty`` when files under
    ``figo/`` differ from it; ``None`` outside a git checkout or without git.

    Asked once per process: the code a process runs does not change under it.
    """

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=CHECKOUT, capture_output=True, text=True,
            timeout=10, check=True,
        ).stdout.strip()  # fmt: skip

    try:
        commit = git("rev-parse", "--short=12", "HEAD")
        dirty = git("status", "--porcelain", "--untracked-files=no", "--", "figo")
    except (OSError, subprocess.SubprocessError):
        return None
    return commit + ("+dirty" if dirty else "")
