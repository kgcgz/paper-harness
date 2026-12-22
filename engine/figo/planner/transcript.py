"""Helpers shared by planner backends: transcripts, JSON conversion, and
running one recorded session.

Backends differ in how they run an agent; they should not differ in how runs
are recorded. Each keeps a small recorder of its own, for what its events
mean (turns, tool calls, cost), and writes through :class:`TranscriptWriter`.
"""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from figo.planner.base import PlannerResult
from figo.tools.toolkit import Toolkit
from figo.utils.logging import get_logger

logger = get_logger("planner")

#: Strings longer than this are truncated in transcripts.
_MAX_STRING = 20_000


def jsonable(value: Any, *, limit: int = _MAX_STRING) -> Any:
    """Convert SDK objects (pydantic models, dataclasses, containers) to JSON data.

    Long strings are truncated so transcripts stay readable; unknown objects
    become their ``repr``.
    """
    dump = getattr(value, "model_dump", None)
    if callable(dump) and not isinstance(value, type):
        try:
            return jsonable(dump(mode="json"), limit=limit)
        except Exception:
            return repr(value)[:2000]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            f.name: jsonable(getattr(value, f.name), limit=limit)
            for f in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(k): jsonable(v, limit=limit) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v, limit=limit) for v in value]
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "...[truncated]"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return repr(value)[:2000]


class TranscriptWriter:
    """Append JSON records to a run's ``transcript.jsonl`` (thread-safe).

    The file is truncated on open, and each record is flushed as it is written,
    so the transcript stays readable while the run is in progress and after a
    crash. Writes and ``close`` are serialized, so any thread may write.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._file = path.open("w", encoding="utf-8")
        self._lock = threading.Lock()

    def write(self, record_type: str, data: Any = None, **fields: Any) -> None:
        """Write one record ``{"type": ..., **fields, "data": ...}``."""
        record: dict[str, Any] = {"type": record_type, **fields}
        if data is not None:
            record["data"] = jsonable(data)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            self._file.write(line + "\n")
            self._file.flush()

    def close(self) -> None:
        with self._lock:
            self._file.close()


class SessionRecorder(Protocol):
    """What :func:`recorded_session` needs of an adapter's recorder."""

    #: A failure the agent reported (an error result), as opposed to raising.
    error: str | None

    def stats(self) -> dict[str, Any]: ...

    def close(self) -> None: ...


def recorded_session(
    *,
    backend: str,
    toolkit: Toolkit,
    recorder: SessionRecorder,
    transcript_path: Path,
    run: Callable[[], None],
    **stats: Any,
) -> PlannerResult:
    """Run one agent session and report it the way every backend does.

    ``run`` drives the agent; an exception it raises is the session's error,
    not the caller's, so the runner still judges the artifact. The transcript
    is closed either way. ``stats`` are backend settings worth recording.
    """
    started = time.perf_counter()
    error: str | None = None
    try:
        run()
    except Exception as exc:
        logger.exception("%s session failed", backend)
        error = f"{type(exc).__name__}: {exc}"
    finally:
        recorder.close()
    return PlannerResult(
        finish_result=toolkit.finish_result,
        transcript_path=str(transcript_path),
        stats={
            "backend": backend,
            "elapsed_s": round(time.perf_counter() - started, 1),
            **stats,
            **recorder.stats(),
        },
        error=error or recorder.error,
    )
