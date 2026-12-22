"""Where every placed asset came from: ``assets/provenance.json``.

One record per asset, keyed by its id. A generated picture records the
model, the prompt, its size, and the API's usage; an icon records its set,
name, and URL. The gate refuses an embedded picture without a record
(``figure.gate``), and the report lists them all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from figo.utils.clock import now
from figo.utils.io import read_json, write_json_atomic


class Provenance:
    """The records in one ``provenance.json``; written on every change."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def records(self) -> dict[str, dict[str, Any]]:
        return read_json(self.path) if self.path.is_file() else {}

    def add(self, asset_id: str, **record: Any) -> dict[str, Any]:
        """Record (or replace) the asset ``asset_id``; returns the record."""
        records = self.records()
        records[asset_id] = {"id": asset_id, **record, "created_at": now()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.path, records)
        return records[asset_id]

    def files(self) -> set[str]:
        """The recorded files, relative to the pack, as ``<image>`` links name them."""
        return {r["file"] for r in self.records().values() if r.get("file")}
