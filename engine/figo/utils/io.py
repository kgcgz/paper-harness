"""JSON reads, atomic file writes, content hashes, and fresh run directory names: write a sibling temporary file, then rename over the target.

A reader sees the old file or the new one, never a partial write. The
temporary file sits in the target's directory because a rename is atomic only
within one volume; ``os.replace`` (unlike ``os.rename``) also overwrites an
existing target on Windows. On Windows the replace fails with
``PermissionError`` while another handle has the target open, and the target
keeps its old content. The temporary name is fixed per target, so callers must
serialize concurrent writes to the same path.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any


def sha256(data: bytes) -> str:
    """Return the hex SHA-256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def write_bytes_atomic(path: Path, data: bytes) -> Path:
    """Write ``data`` to ``path`` atomically and return ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        temporary.write_bytes(data)
        Path(temporary).replace(path)
    finally:
        # Only does something on failure; the target is then left untouched.
        temporary.unlink(missing_ok=True)
    return path


def write_text_atomic(path: Path, text: str) -> Path:
    """Write UTF-8 ``text`` to ``path`` atomically and return ``path``."""
    return write_bytes_atomic(path, text.encode("utf-8"))


def write_json_atomic(path: Path, value: Any) -> Path:
    """Write ``value`` as indented UTF-8 JSON atomically and return ``path``."""
    text = json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n"
    return write_text_atomic(path, text)


def read_json(path: Path) -> Any:
    """Read a UTF-8 JSON file, the counterpart of :func:`write_json_atomic`."""
    return json.loads(path.read_text(encoding="utf-8"))


def new_pack_dir(parent: Path, name: str) -> Path:
    """A fresh ``<YYYYMMDD>-<slug>`` directory under ``parent``.

    The slug keeps ASCII letters, digits, and dashes.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].strip("-")
    return fresh_dir(parent, f"{time.strftime('%Y%m%d')}-{slug or 'figure'}")


def fresh_dir(parent: Path, base: str) -> Path:
    """``parent / base``, with a numeric suffix if that already exists."""
    candidate, index = parent / base, 2
    while candidate.exists():
        candidate, index = parent / f"{base}-{index}", index + 1
    return candidate
