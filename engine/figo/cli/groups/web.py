"""``figo web``: Figo in the browser (:mod:`figo.web`).

No pi action: pi is what the web server drives, so it never starts one.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import threading
import webbrowser
from typing import Any

from figo.cli.catalog import Action
from figo.cli.output import show

HELP: dict[str, str] = {}
ACTIONS: tuple[Action, ...] = ()
#: Seconds to give the server before the browser asks it for the page.
OPEN_AFTER_S = 1.0


def register(commands: Any) -> None:
    web = commands.add_parser(
        "web", help="run figure tasks from the browser (pi in RPC mode behind it)"
    )
    web.add_argument("--host", default="127.0.0.1",
                     help="address to bind (default: this machine only)")  # fmt: skip
    web.add_argument("--port", type=int, default=3090)
    web.add_argument("--no-open", action="store_true", help="don't open a browser")
    web.set_defaults(handler=_web)


def _web(args: argparse.Namespace) -> int:
    from figo.web.relay import Relay
    from figo.web.rpc import PiProcess, pi_argv
    from figo.web.server import serve, url
    from figo.web.settings import Settings

    settings = Settings.load(host=args.host, port=args.port)
    if shutil.which("pi") is None:
        raise RuntimeError(
            "pi is not on PATH: install the version docs/pi.md names, then run figo web"
        )
    log = settings.sessions / "pi-stderr.log"
    relay = Relay(PiProcess(pi_argv(settings), cwd=settings.checkout, log=log))
    relay.start()
    try:
        address = url(settings)
        show(f"Figo web: {address}\nCtrl+C stops it and the pi behind it.",
             {"url": address})  # fmt: skip
        sys.stdout.flush()  # the server blocks next; the URL must show now
        if not args.no_open:
            threading.Timer(OPEN_AFTER_S, webbrowser.open, [address]).start()
        serve(settings, relay)
    finally:
        relay.stop()
    return 0
