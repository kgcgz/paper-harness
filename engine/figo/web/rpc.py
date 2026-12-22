"""The pi process ``figo web`` drives: ``pi --mode rpc`` with the figo extension.

pi's RPC protocol (pi's ``docs/rpc.md``) is strict JSONL on pi's stdin and
stdout: one JSON object per record, ended by LF. Records are split on LF
only: a JSON string may hold U+2028 or U+2029, which a generic line reader
would also treat as line ends. pi's stderr is diagnostics, kept in a log.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

from figo.web.settings import Settings

#: Seconds pi gets to exit after its stdin closes, before it is killed.
STOP_WAIT_S = 5


def pi_argv(settings: Settings) -> list[str]:
    """pi in RPC mode with the figo extension. Its sessions are kept apart from
    the terminal's; ``--approve`` trusts the checkout's project files for this
    process, since RPC mode cannot show the trust prompt.

    ``-ne`` drops the extensions pi would discover itself (an explicit ``-e``
    still loads): a user who installed figo's package in pi would otherwise
    get figo's commands twice, and pi refuses to start on the conflict.
    """
    return [
        "pi", "--mode", "rpc", "-ne", "-e", str(settings.extension),
        "--session-dir", str(settings.sessions), "--approve",
    ]  # fmt: skip


class PiProcess:
    """One pi child: send commands, read its records, stop it."""

    def __init__(
        self,
        argv: list[str],
        cwd: Path,
        env: dict[str, str] | None = None,
        log: Path | None = None,
    ) -> None:
        self.argv = argv
        self.cwd = cwd
        self.env = env
        self.log = log
        self._process: subprocess.Popen[bytes] | None = None
        # One writer at a time: a command and a dialog answer must not interleave.
        self._write = threading.Lock()

    def start(self) -> None:
        stderr = subprocess.DEVNULL
        if self.log is not None:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            stderr = self.log.open("ab")
        self._process = subprocess.Popen(
            self.argv,
            cwd=self.cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            env={**os.environ, **(self.env or {})},
        )

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def send(self, record: dict) -> None:
        """Write one record. Raises ``BrokenPipeError`` when pi is gone."""
        process = self._process
        if process is None or process.stdin is None:
            raise BrokenPipeError("pi is not running")
        line = json.dumps(record, ensure_ascii=False).encode() + b"\n"
        with self._write:
            process.stdin.write(line)
            process.stdin.flush()

    def records(self) -> Iterator[dict]:
        """pi's records as they come; ends when pi closes its stdout."""
        process = self._process
        if process is None or process.stdout is None:
            return
        # readline on a binary stream splits on b"\n" only.
        while line := process.stdout.readline():
            line = line.rstrip(b"\n").rstrip(b"\r")
            if line:
                yield json.loads(line)

    def stop(self) -> None:
        process = self._process
        if process is None:
            return
        if process.stdin is not None and not process.stdin.closed:
            with contextlib.suppress(BrokenPipeError):
                process.stdin.close()
        process.terminate()
        try:
            process.wait(STOP_WAIT_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
