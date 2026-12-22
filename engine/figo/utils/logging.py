"""Project logger. Logs go to stderr so stdio MCP servers keep stdout clean."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_ROOT = "figo"
_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_logger(name: str) -> logging.Logger:
    """Return a child of the project logger."""
    return logging.getLogger(f"{_ROOT}.{name}")


def setup_logging(level: str | int = "INFO", log_file: Path | None = None) -> None:
    """Configure the project logger once per process.

    Args:
        level: Logging level name or number.
        log_file: Optional file that receives the same records as stderr.
    """
    root = logging.getLogger(_ROOT)
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    formatter = logging.Formatter(_FORMAT, "%H:%M:%S")
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    root.addHandler(stream)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    root.propagate = False
