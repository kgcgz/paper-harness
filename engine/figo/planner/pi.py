"""pi as the agent: figo runs as a child process of the pi extension (``pi/``).

The extension starts ``figo new|resume ...`` and the two talk over
the child's stdin and stdout, one JSON object per line. Either side may send:

- a request ``{"id": n, "method": m, "params": {...}}``, answered by
- a response ``{"id": n, "result": ...}`` or ``{"id": n, "error": "..."}``;
- a notification ``{"method": m, "params": {...}}``, which gets no answer.

figo asks pi for ``session`` (run one agent phase in the open pi session;
answered once the agent has settled and the gate let it stop; its
``python_bin`` is the folder of figo's own Python, which pi puts first on the
agent's PATH for the phase), ``ask`` (one
question for the user), and ``consult`` (one question to pi's model about some
files: the edit's region and judge, the poster's review; an optional
``title`` names the note pi shows the answer under), and notifies ``event``
(the run's progress, shown in pi: first the ``plan``, the run's stages in
order and those already done, then each ``stage`` entered and left, tool
calls, gate verdicts, candidates: ``drawing`` names every job up front
(``jobs``: name, model, direction counted from 1) and each failed
``candidate`` attempt carries ``final`` once no try is left;
:mod:`figo.session.events`)
and ``summary`` (the run's outcome). During a session pi asks figo for
``call_tool``, ``guard`` (may pi's own file tools touch a path),
``after_edit``, and ``before_stop``: the three hooks, run by the extension
on pi's events.

The protocol owns the real stdout: :func:`connect` keeps a private copy of
file descriptor 1 and points fd 1 at stderr, so a stray ``print`` or a
library's output lands in the log instead of corrupting the stream.
"""

from __future__ import annotations

import base64
import itertools
import json
import os
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO

from figo.ask import Answer, Brief, Question
from figo.planner.base import Consult, Planner, PlannerResult, content_blocks
from figo.planner.transcript import TranscriptWriter, recorded_session
from figo.tools.toolkit import Toolkit
from figo.utils.logging import get_logger

logger = get_logger("pi")

Handler = Callable[[dict[str, Any]], Any]


class BridgeClosed(RuntimeError):
    """pi went away (the user quit or ran ``/figo-stop``) while figo waited on it."""


class Bridge:
    """Line-delimited JSON-RPC with the pi extension, in both directions.

    A reader thread routes responses to the requests waiting for them and runs
    pi's requests on a pool, so tool calls run concurrently (the toolkit's
    read/write lock orders them) while the pipeline's thread blocks in
    :meth:`request`.
    """

    def __init__(self, reader: TextIO, writer: TextIO) -> None:
        self._writer = writer
        self._write_lock = threading.Lock()
        self._ids = itertools.count(1)
        # Guards _pending and _closed: a request must either be answered or
        # fail when pi goes away, never wait on a stream that has ended.
        self._lock = threading.Lock()
        self._pending: dict[int, Future[Any]] = {}
        self._handlers: dict[str, Handler] = {}
        self._closed = False
        self._pool = ThreadPoolExecutor(thread_name_prefix="pi-call")
        threading.Thread(
            target=self._read, args=(reader,), name="pi-bridge", daemon=True
        ).start()

    def request(self, method: str, params: Mapping[str, Any]) -> Any:
        """Send a request and wait for its result.

        Raises:
            BridgeClosed: If pi closed the stream first.
            RuntimeError: With pi's message, if the request failed there.
        """
        future: Future[Any] = Future()
        request_id = next(self._ids)
        with self._lock:
            if self._closed:
                raise BridgeClosed("pi closed the connection")
            self._pending[request_id] = future
        self._send({"id": request_id, "method": method, "params": params})
        return future.result()

    def notify(self, method: str, params: Mapping[str, Any]) -> None:
        if not self._closed:
            self._send({"method": method, "params": params})

    def event(self, event_type: str, data: Any = None, **fields: Any) -> None:
        """An ``events`` callback for the pipeline (``session.events.EventSink``)."""
        self.notify("event", {"type": event_type, "data": data, **fields})

    @contextmanager
    def serving(self, handlers: Mapping[str, Handler]) -> Iterator[None]:
        """Answer pi's requests with ``handlers`` for the duration of a session."""
        self._handlers = dict(handlers)
        try:
            yield
        finally:
            self._handlers = {}

    def _send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, default=str)
        with self._write_lock:
            try:
                self._writer.write(line + "\n")
                self._writer.flush()
            except BrokenPipeError:
                # pi is gone; the reader sees the end of input and fails
                # whatever still waits for an answer.
                pass

    def _read(self, reader: TextIO) -> None:
        for line in reader:
            if not line.strip():
                continue
            message = json.loads(line)
            if "method" in message:
                self._pool.submit(self._answer, message)
                continue
            with self._lock:
                future = self._pending.pop(message.get("id"), None)
            if future is not None:
                if "error" in message:
                    future.set_exception(RuntimeError(message["error"]))
                else:
                    future.set_result(message.get("result"))
        # End of input: pi is gone, and nothing will answer what waits.
        with self._lock:
            self._closed = True
            waiting, self._pending = list(self._pending.values()), {}
        for future in waiting:
            future.set_exception(BridgeClosed("pi closed the connection"))

    def _answer(self, message: dict[str, Any]) -> None:
        handler = self._handlers.get(message["method"])
        reply: dict[str, Any] = {"id": message.get("id")}
        try:
            if handler is None:
                raise LookupError(f"no {message['method']!r} outside an agent session")
            reply["result"] = handler(message.get("params") or {})
        except Exception as exc:
            logger.exception("pi request %s failed", message["method"])
            reply["error"] = f"{type(exc).__name__}: {exc}"
        if "id" in message:
            self._send(reply)


_bridge: Bridge | None = None


def connect() -> Bridge:
    """The bridge to the pi extension that started this process; opened once.

    The first call takes over stdout (see the module docstring), so it must
    come before anything else writes there.
    """
    global _bridge
    if _bridge is None:
        sys.stdout.flush()
        protocol = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)
        _bridge = Bridge(sys.stdin, protocol)
    return _bridge


class PiPlanner(Planner):
    """Run each agent session as a phase of the open pi session.

    The extension registers the toolkit's tools as pi tools, holds pi's own
    read/write/edit to the toolkit's path policy, and asks :meth:`Toolkit.before_stop`
    when the agent would settle; the model is whichever one pi has selected.
    """

    name = "pi"
    hooked_file_tools = True

    @classmethod
    def consultant(cls) -> Consult:
        """A question pi answers with its selected model about some files."""
        return consult

    def __init__(
        self,
        *,
        cwd: Path,
        phase: str,
        transcript_path: Path,
        allow_bash: bool,
        allow_web: bool = False,
    ) -> None:
        self._cwd = cwd
        self._phase = phase
        self._transcript_path = transcript_path
        self._allow_bash = allow_bash
        self._allow_web = allow_web

    def solve(
        self,
        *,
        system_prompt: str,
        user_message: str,
        toolkit: Toolkit,
        events: Callable[[str, Any], None] | None = None,
    ) -> PlannerResult:
        bridge = connect()
        recorder = _Recorder(self._transcript_path)
        session = {
            "phase": self._phase,
            "cwd": str(self._cwd),
            "system_prompt": system_prompt,
            "user_message": user_message,
            "allow_bash": self._allow_bash,
            "allow_web": self._allow_web,
            # The folder of the Python running figo (not resolved: a venv's
            # bin/python is a link, and the venv's folder is the one wanted).
            # pi puts it first on the agent's PATH for the phase, so `python`
            # in its shell has figo's libraries whatever the user's own is.
            "python_bin": str(Path(sys.executable).parent),
            "tools": [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in toolkit.list_tools()
            ],
        }  # fmt: skip

        def run() -> None:
            with bridge.serving(_handlers(toolkit)):
                recorder.done(bridge.request("session", session))

        return recorded_session(
            backend="pi",
            toolkit=toolkit,
            recorder=recorder,
            transcript_path=self._transcript_path,
            run=run,
        )


def consult(
    prompt: str, files: Mapping[str, bytes], *, title: str | None = None
) -> str:
    """Ask pi's model one question about ``files``; its answer.

    The files travel base64-encoded, under the names the prompt uses; pi shows
    the answer in the transcript under ``title`` (default: a visual check).
    """
    attached = [
        {"name": name, "data": base64.b64encode(data).decode("ascii")}
        for name, data in files.items()
    ]
    params: dict[str, Any] = {"prompt": prompt, "files": attached}
    if title:
        params["title"] = title
    return str(connect().request("consult", params))


def _handlers(toolkit: Toolkit) -> dict[str, Handler]:
    """What pi may ask of the toolkit during a session; paths arrive absolute."""

    def call_tool(params: dict[str, Any]) -> dict[str, Any]:
        result = toolkit.execute_tool(params["name"], params.get("arguments") or {})
        return {"content": content_blocks(result), "is_error": result.is_error}

    def guard(params: dict[str, Any]) -> dict[str, Any]:
        path = Path(params["path"])
        check = toolkit.guard_edit if params.get("write") else toolkit.guard_read
        return {"reason": check(path)}

    return {
        "call_tool": call_tool,
        "guard": guard,
        "after_edit": lambda p: {"text": toolkit.after_edit(Path(p["path"]))},
        "before_stop": lambda _: {"reason": toolkit.before_stop()},
    }


class _Recorder:
    """The session's record: pi keeps the conversation in its own session file,
    so the transcript holds the summary pi returns, which names that file."""

    def __init__(self, path: Path) -> None:
        self._writer = TranscriptWriter(path)
        self._stats: dict[str, Any] = {}
        self.error: str | None = None

    def done(self, reply: Mapping[str, Any]) -> None:
        self._writer.write("session", reply)
        self._stats = dict(reply)
        self.error = reply.get("error")

    def stats(self) -> dict[str, Any]:
        return {k: v for k, v in self._stats.items() if k != "error"}

    def close(self) -> None:
        self._writer.close()


class BridgeAsker:
    """Put the questions to the user in pi (``figo.ask.Asker``).

    pi answers ``{"option": i}`` for a chosen option (``"default": true`` when
    the user took the recommendation without choosing) or ``{"text": ...}`` for
    a typed answer; ``done`` ends the questions.
    """

    def ask(self, question: Question, *, accepted: Brief) -> Answer:
        reply = connect().request("ask", question.model_dump())
        option = reply.get("option")
        if option is not None:
            return Answer(
                question.id,
                question.options[option],
                option=option,
                accepted_default=bool(reply.get("default")),
            )
        return Answer(question.id, str(reply.get("text") or "done").strip())
