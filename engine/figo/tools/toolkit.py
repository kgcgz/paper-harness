"""Agent-facing tool container: registration, validation, dispatch, observation.

``Toolkit`` mirrors the contract RPent uses for robots, adapted to a creation
environment:

- Planners discover declarations with :meth:`Toolkit.list_tools` and call
  :meth:`Toolkit.execute_tool`. Arguments are validated strictly before any
  handler runs, and handler exceptions become structured errors.
- Readonly tools run concurrently. Stateful tools run exclusively and are
  followed by :meth:`Toolkit.observe`, which records the new state and returns
  the observation (for figures: a new revision with render and checks).
- :meth:`Toolkit.verdict` is the environment's judgement of the artifact (for
  figures, the hard gate). The agent's ``finish`` call is a claim; results
  report both separately. While the verdict fails, the agent may not stop: a
  ``finish`` call, or the end of its turn (pi's ``agent_before_settle`` event), is sent
  back with the failing findings, at most :data:`MAX_GATE_REFUSALS` times per
  session. After that the session may end and the user decides.
- Planners with hooks (pi) also route the agent's own file access
  through :meth:`Toolkit.guard_edit`, :meth:`Toolkit.guard_read`, and
  :meth:`Toolkit.after_edit`, so reads and edits made without harness tools
  are guarded and edits are recorded too.
- Validated calls are counted and, when a trace path is set, appended to a
  JSONL trace.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from collections import Counter
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from figo.tools.base import Tool, ToolResult, iter_tools, tool, tool_error
from figo.tools.file_tools import FileAccess, FileTools
from figo.utils.clock import now
from figo.utils.logging import get_logger
from figo.utils.placeholders import substitute

logger = get_logger("toolkit")

#: How many times per session the gate sends the agent back to work. After
#: that the agent may stop with the gate still failing, and the user decides
#: (``docs/design.md`` §8).
MAX_GATE_REFUSALS = 5


@dataclass
class Verdict:
    """Environment judgement of the current artifact."""

    #: No ``error`` findings and no render or parse error.
    passed: bool
    #: Findings per severity: ``error``, ``warning``, ``info``.
    counts: dict[str, int] = field(default_factory=dict)
    #: Findings as dicts (``check``, ``severity``, ``message``, optional ``ids``),
    #: errors first.
    findings: list[dict[str, Any]] = field(default_factory=list)
    #: Revision that was judged.
    revision: int | None = None
    #: Pass/fail and finding counts per gate class (``CheckReport.classes``).
    classes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, *, limit: int = 20) -> dict[str, Any]:
        """Return a JSON-serializable summary with at most ``limit`` findings."""
        return {
            "passed": self.passed,
            "counts": self.counts,
            "classes": self.classes,
            "revision": self.revision,
            "findings": self.findings[:limit],
        }


class _ReadWriteLock:
    """Shared readers, exclusive writers; waiting writers block new readers.

    Writer preference keeps a stream of readonly calls from starving a stateful
    one. The lock is not reentrant: a handler must not dispatch another tool.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._readers = 0
        self._writer = False
        self._waiting_writers = 0

    @contextmanager
    def read(self) -> Generator[None, None, None]:
        with self._condition:
            while self._writer or self._waiting_writers:
                self._condition.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._condition:
                self._readers -= 1
                if not self._readers:
                    self._condition.notify_all()

    @contextmanager
    def write(self) -> Generator[None, None, None]:
        with self._condition:
            self._waiting_writers += 1
            while self._writer or self._readers:
                self._condition.wait()
            self._waiting_writers -= 1
            self._writer = True
        try:
            yield
        finally:
            with self._condition:
                self._writer = False
                self._condition.notify_all()


class Toolkit:
    """Base toolkit: common file tools, ``finish``, and dispatch.

    Task toolkits call ``super().__init__()`` first, register their tools with
    :meth:`add_tool`/:meth:`add_tools`, and implement :meth:`observe` and
    :meth:`verdict`. Override :meth:`close` to release resources the toolkit
    owns; the renderer belongs to the caller, which closes it.
    """

    def __init__(
        self,
        *,
        access: FileAccess,
        variables: Mapping[str, Any] | None = None,
        trace_path: Path | None = None,
        events: Callable[[str, Any], None] | None = None,
    ) -> None:
        self._tools: dict[str, Tool] = {}
        self._lock = _ReadWriteLock()
        self._access = access
        self._variables = dict(variables or {})
        self._trace_path = trace_path
        #: Optional event stream for live viewers (under pi, the bridge). Called
        #: ``(kind, data)``, plus ``revision=`` where the event belongs to one.
        self._events: Callable[..., None] | None = events
        self._trace_lock = threading.Lock()
        self._finish: dict[str, Any] | None = None
        #: Times the gate has sent the agent back (see :meth:`stop_decision`).
        self.gate_refusals = 0
        #: Each time the agent said it was done, in order (:meth:`_claim`): the
        #: run record keeps them, so a claim can be set against its verdict.
        self.claims: list[dict[str, Any]] = []
        #: Calls per tool name. Unknown tools and invalid arguments are rejected
        #: before counting.
        self.tool_counts: Counter[str] = Counter()
        self.add_tools(iter_tools(FileTools(access)))
        self.add_tool(self.finish)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def add_tool(self, declaration: Tool, *, replace_existing: bool = False) -> None:
        """Register a bound tool; replacing a name must be explicit."""
        if declaration.unbound_method:
            raise TypeError(
                "register an instance's tool method, not the unbound method"
            )
        if declaration.name in self._tools and not replace_existing:
            raise ValueError(f"tool already registered: {declaration.name}")
        self._tools[declaration.name] = declaration

    def add_tools(self, declarations: Iterable[Tool]) -> None:
        """Register several tools."""
        for declaration in declarations:
            self.add_tool(declaration)

    def remove_tools(self, names: Iterable[str]) -> None:
        """Unregister tools by name; names not registered are ignored."""
        for name in names:
            self._tools.pop(name, None)

    def tool_names(self) -> list[str]:
        """Return registered tool names in registration order."""
        return list(self._tools)

    # ------------------------------------------------------------------
    # Planner-facing API
    # ------------------------------------------------------------------

    def list_tools(self) -> tuple[Tool, ...]:
        """Return declarations with run variables substituted into descriptions.

        Substitution is lenient: unknown ``{{placeholders}}`` stay as written.
        """
        return tuple(
            replace(item, description=substitute(item.description, self._variables))
            for item in self._tools.values()
        )

    def execute_tool(
        self, name: str, arguments: Mapping[str, Any] | None
    ) -> ToolResult:
        """Validate and run one call; observe the state after stateful tools.

        Never raises for agent mistakes: an unknown tool, invalid arguments, and
        handler exceptions all come back as structured errors.
        """
        declaration = self._tools.get(name)
        if declaration is None:
            return tool_error(
                "unknown_tool", f"unknown tool: {name}", available=sorted(self._tools)
            )
        arguments = dict(arguments or {})
        try:
            parsed = declaration.args_model.model_validate(arguments, strict=True)
        except ValidationError as exc:
            return tool_error(
                "bad_arguments",
                f"bad arguments for {name}",
                errors=exc.errors(include_url=False, include_context=False),
            )
        kwargs = {key: getattr(parsed, key) for key in type(parsed).model_fields}
        started = time.perf_counter()
        # Readonly calls share the lock and may run in parallel when a planner
        # calls tools from several threads. A stateful call holds the lock
        # exclusively through its handler and the observation, so no other
        # harness tool can change the source before its revision is recorded.
        guard = self._lock.read() if declaration.readonly else self._lock.write()
        with guard:
            result = self._call(declaration, kwargs)
            if not declaration.readonly:
                command = {"tool": name, "arguments": arguments}
                try:
                    result = self.observe(command=command, result=result)
                except Exception as exc:
                    # Keep the tool's own outcome; a failed capture must not hide it.
                    logger.exception("observation failed after %s", name)
                    result.data["observation_error"] = f"{type(exc).__name__}: {exc}"
        result = _ensure_serializable(result)
        self._trace(name, arguments, result, time.perf_counter() - started)
        return result

    def _call(self, declaration: Tool, kwargs: dict[str, Any]) -> ToolResult:
        # ``PermissionError`` is how the file policy refuses a path (the OS may
        # raise it too): an expected outcome, returned without a traceback.
        try:
            return declaration(**kwargs)
        except PermissionError as exc:
            return tool_error("permission_denied", str(exc))
        except Exception as exc:
            logger.exception("tool %s failed", declaration.name)
            return tool_error(
                "tool_exception",
                f"{type(exc).__name__}: {exc}",
                traceback=traceback.format_exc(limit=4)[-2000:],
            )

    # ------------------------------------------------------------------
    # Environment hooks implemented by task toolkits
    # ------------------------------------------------------------------

    def observe(self, *, command: dict[str, Any], result: ToolResult) -> ToolResult:
        """Record and return the state after a stateful tool. Default: no-op.

        Runs right after the handler, still under the exclusive lock.
        ``command`` holds the tool name and its raw arguments, for storing with
        the revision the observation records.
        """
        return result

    def verdict(self) -> Verdict | None:
        """Judge the current artifact with the environment's own checks.

        The base toolkit has no artifact to judge and returns ``None``; task
        toolkits override this.
        """
        return None

    def final_verdict(self) -> Verdict | None:
        """The verdict recorded when a session ends; by default :meth:`verdict`."""
        return self.verdict()

    def stop_decision(self) -> tuple[bool, Verdict | None]:
        """Whether the agent may stop now, and the verdict that decided it.

        A failing verdict sends the agent back, which counts as one refusal;
        once :data:`MAX_GATE_REFUSALS` are used up the agent may stop anyway.
        Callers hold the exclusive lock, because judging may record a revision.
        """
        verdict = self.verdict()
        if verdict is None or verdict.passed:
            return True, verdict
        if self.gate_refusals >= MAX_GATE_REFUSALS:
            return True, verdict
        self.gate_refusals += 1
        return False, verdict

    def guard_edit(self, path: Path) -> str | None:
        """Why the agent's own tools may not write ``path``, or ``None`` to allow.

        The same policy as the harness file tools: the agent writes only where
        ``write_text_file`` may.
        """
        try:
            self._access.resolve(path, write=True)
        except PermissionError as exc:
            return str(exc)
        return None

    def guard_read(self, path: Path) -> str | None:
        """Why the agent's own tools may not read ``path``, or ``None`` to allow."""
        try:
            self._access.resolve(path, write=False)
        except PermissionError as exc:
            return str(exc)
        return None

    def after_edit(self, path: Path) -> str | None:
        """Record the state after the agent's own tools wrote ``path``.

        Returns feedback for the agent, or ``None`` when there is nothing to say.
        """
        return None

    def before_stop(self) -> str | None:
        """Why the agent may not end its turn yet, or ``None`` to let it stop.

        pi's ``agent_before_settle`` hook calls this. An accepted ``finish`` already went
        through the gate, so only a turn that ends without one is judged here.
        """
        if self._finish is not None:
            return None
        with self._lock.write():
            may_stop, verdict = self.stop_decision()
            if may_stop:
                critique = self._critique_passed(verdict)
                self._claim("turn_end", None, verdict, critique)
                return critique
            self._claim("turn_end", None, verdict, None, refused=True)
        return (
            "The gate has not passed, so you may not stop yet "
            f"(refusal {self.gate_refusals} of {MAX_GATE_REFUSALS}). Fix these "
            "findings, then call finish:\n" + findings_text(verdict)
        )

    def critique(self) -> str | None:
        """A last word before the agent stops, once the gate has passed: what to
        improve beyond the gate, or ``None``. The base toolkit has none; the
        figure toolkit asks its critic. Callers hold the exclusive lock."""
        return None

    def _claim(
        self,
        via: str,
        status: str | None,
        verdict: Verdict | None,
        critique: str | None,
        *,
        refused: bool = False,
    ) -> None:
        """Record one claim of being done: ``via`` a ``finish`` call (with its
        ``status``) or a ``turn_end`` without one; the revision judged, whether
        the gate passed and which classes failed; and what followed, ``refused``
        by the gate, sent back by the ``critique``, or ``stopped``."""
        failed = [] if verdict is None else [
            name for name, report in verdict.classes.items()
            if not report.get("passed", True)
        ]  # fmt: skip
        outcome = "stopped" if critique is None else "critique"
        if refused:
            outcome = "refused"
        self.claims.append(
            {
                "via": via,
                "status": status,
                "revision": None if verdict is None else verdict.revision,
                "passed": None if verdict is None else verdict.passed,
                "failed": sorted(failed),
                "errors": 0 if verdict is None else verdict.counts.get("error", 0),
                "outcome": outcome,
                "time": now(),
            }
        )

    def _critique_passed(self, verdict: Verdict | None) -> str | None:
        """:meth:`critique`, only for an artifact that passed the gate: a stop
        allowed because the refusals ran out is not reviewed."""
        if verdict is not None and verdict.passed:
            return self.critique()
        return None

    def close(self) -> None:
        """Release resources the toolkit owns; the base toolkit holds none."""

    # ------------------------------------------------------------------
    # Finish protocol
    # ------------------------------------------------------------------

    # Stateful: judging may record a revision, so ``finish`` runs exclusively and
    # cannot interleave with an edit.
    @tool
    def finish(
        self, status: Literal["success", "failure", "stuck"], summary: str
    ) -> ToolResult:
        """End the current task. The harness judges the result itself and sends you back to work while its gate fails.

        Args:
            status: 'success', 'failure', or 'stuck'.
            summary: What was produced or changed, and any known remaining problems.
        """
        # Every claim is judged, whatever its status: the gate decides when the
        # agent may stop, up to MAX_GATE_REFUSALS refusals.
        may_stop, verdict = self.stop_decision()
        if not may_stop:
            assert verdict is not None
            self._claim("finish", status, verdict, None, refused=True)
            return tool_error(
                "finish_refused",
                f"The gate has not passed (refusal {self.gate_refusals} of "
                f"{MAX_GATE_REFUSALS}). Fix the findings and render again.",
                verdict=verdict.to_dict(limit=10),
            )
        critique = self._critique_passed(verdict)
        self._claim("finish", status, verdict, critique)
        if critique is not None:
            return tool_error("review", critique)
        # The latest accepted call wins. Planners read it from ``finish_result``;
        # ``_finish`` only marks the payload.
        self._finish = {"status": status, "summary": summary}
        data: dict[str, Any] = {"_finish": True, "status": status, "summary": summary}
        if verdict is not None:
            data["verdict"] = verdict.to_dict(limit=5)
        return ToolResult(data=data)

    @property
    def finish_result(self) -> dict[str, Any] | None:
        """The accepted ``finish`` call of this session, if any."""
        return self._finish

    # ------------------------------------------------------------------
    # Trace
    # ------------------------------------------------------------------

    def _trace(
        self, name: str, arguments: dict[str, Any], result: ToolResult, elapsed: float
    ) -> None:
        """Count a call and, with a trace path, append one JSON line for it.

        Counting lives here so calls are counted with or without a trace file.
        Arguments are shortened; a revision recorded by a stateful call keeps
        the full arguments in the manifest.
        """
        self.tool_counts[name] += 1
        error = result.data.get("error")
        record = {
            "time": round(time.time(), 3),
            "tool": name,
            "arguments": _shorten(arguments),
            "error": error.get("code") if isinstance(error, dict) else error,
            "revision": result.data.get("revision"),
            "images": len(result.images),
            "elapsed_s": round(elapsed, 3),
        }
        if self._events is not None:
            # One event per call, carrying the same fields as the trace line:
            # a live viewer and the run's record show the same call.
            self._events("tool", record)
        if self._trace_path is None:
            return
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._trace_lock:
            self._trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self._trace_path.open("a", encoding="utf-8") as file:
                file.write(line + "\n")


def findings_text(verdict: Verdict | None, limit: int = 10) -> str:
    """Errors first, one line each, for messages that go back to the agent."""
    if verdict is None:
        return "- no verdict"
    lines = [
        f"- [{item['severity']}] {item['check']}: {item['message']}"
        for item in verdict.findings[:limit]
    ]
    return "\n".join(lines) or "- no findings"


def _shorten(value: Any, limit: int = 300) -> Any:
    """Cut long strings and lists (at most 50 items) so trace lines stay small."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"...[{len(value)} chars]"
    if isinstance(value, dict):
        return {key: _shorten(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return [_shorten(item, limit) for item in value[:50]]
    return value


def _ensure_serializable(result: ToolResult) -> ToolResult:
    """Replace a payload that is not strict JSON (e.g. NaN) with an error.

    Uses the same encoding rules as :meth:`ToolResult.to_text`, so planners
    never fail while encoding a result. Images are kept.
    """
    try:
        json.dumps(result.data, allow_nan=False, default=str)
    except (TypeError, ValueError) as exc:
        return ToolResult(
            data={"error": {"code": "serialization", "message": str(exc)}},
            images=result.images,
        )
    return result
