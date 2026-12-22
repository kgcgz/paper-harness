"""The timestamp of every record the harness writes."""

from __future__ import annotations

import time


def now() -> str:
    """Local time with UTC offset (ISO 8601), e.g. ``2026-11-17T09:30:00+0800``."""
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")
