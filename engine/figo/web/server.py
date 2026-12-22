"""The HTTP side of ``figo web``: the page, its API, and the event stream.

Every route checks the token. The URL ``figo web`` prints carries it as
``?token=``; the first request with it sets an HttpOnly cookie, so the page's
own requests and the pictures it loads need nothing more. The server binds to
127.0.0.1 by default; the token is what stops another local user or a web page
in the same browser from driving pi.

The page talks to pi only through :class:`~figo.web.relay.Relay`: a new
figure, a resume, the mode and a stop are the extension's own slash commands,
so the web runs exactly what the terminal runs.
"""

from __future__ import annotations

import asyncio
import json
import queue
import re
import secrets
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from pydantic import BaseModel

from figo.web import packs
from figo.web.relay import DialogGone, Relay
from figo.web.settings import Settings

STATIC = Path(__file__).with_name("static")
COOKIE = "figo_web"
#: What a new figure may start from (figo/sources/inputs.py) plus the pictures
#: a sketch or a style reference can be.
UPLOAD_SUFFIXES = frozenset(
    {
        ".pdf",
        ".md",
        ".txt",
        ".tex",
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".png",
        ".jpg",
        ".jpeg",
    }
)
#: A comment line on the event stream at this interval keeps proxies and the
#: browser from closing a quiet connection.
PING_S = 15.0
BUSY = "A figure task is running; stop it first."
#: pi's built-ins that RPC runs only as commands of their own (``/new`` is
#: ``new_session``, ``/compact`` is ``compact``); the server routes them.
BUILTINS = [
    {"name": "new", "source": "pi",
     "description": "Start a new session; a running figure task stops and its pack is kept"},
    {"name": "compact", "source": "pi",
     "description": "Summarize the conversation to free context; add instructions after it"},
]  # fmt: skip

#: Served pack files never run as pages of this origin: a script planted in
#: an SVG (by a paper, through the agent) and opened in its own tab would
#: otherwise reach the API with the cookie, and pi runs with --approve.
FILE_HEADERS = {
    "Content-Security-Policy": "sandbox",
    "X-Content-Type-Options": "nosniff",
}


class PromptBody(BaseModel):
    text: str


class AnswerBody(BaseModel):
    id: str
    value: str | None = None
    confirmed: bool | None = None
    cancelled: bool = False


class ModeBody(BaseModel):
    mode: Literal["auto", "manual"]


class NewBody(BaseModel):
    #: What to start: a method figure (``/figo-paper``), an image edit
    #: (``/figo-edit``), or a poster (``/figo-poster``).
    task: Literal["figure", "edit", "poster"] = "figure"
    #: A path, an arXiv ID or URL: a paper, or for an edit an image.
    #: Either this or ``idea``.
    input: str = ""
    #: An idea typed in the page; it is saved as a Markdown file first.
    idea: str = ""
    aspect: str = ""
    style: str = ""
    sketch: str = ""
    ref: list[str] = []


class ModelBody(BaseModel):
    #: ``provider/id``; the id may itself hold slashes.
    model: str


class ResumeBody(BaseModel):
    figure: str


def _safe_name(name: str) -> str:
    """``name`` as one plain file name: no folders, no dots in front, nothing
    a shell or a path would read specially. Non-ASCII letters stay."""
    name = Path(name.replace("\\", "/")).name
    stem, suffix = Path(name).stem, Path(name).suffix.lower()
    stem = re.sub(r"[^\w\-]+", "-", stem).strip("-.") or "upload"
    return stem[:80] + suffix


def _new_folder(root: Path, name: str) -> Path:
    """A fresh folder under ``root`` named ``name``, or ``name-2``, ``-3``...

    The folder's name matters: figo names a pack for an idea file called
    ``idea.md`` after the folder that holds it.
    """
    root.mkdir(parents=True, exist_ok=True)
    for n in range(1, 10_000):
        folder = root / (name if n == 1 else f"{name}-{n}")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        return folder
    raise RuntimeError(f"no free folder for {name} under {root}")


def _word(text: str) -> str:
    """``text`` as one argument of a figo slash command.

    pi/figo/args.ts splits on whitespace and keeps a part in matching double
    or single quotes whole, with no escapes; a text holding both quotes and a
    space cannot be one word there.
    """
    if text and not re.search(r"[\s\"']", text):
        return text
    for quote in ('"', "'"):
        if quote not in text:
            return quote + text + quote
    raise HTTPException(
        422, f"cannot pass {text!r} to /figo-paper: it holds both quotes"
    )


def _idea_name(idea: str) -> str:
    """A folder name from an idea's first words."""
    first = next((line for line in idea.splitlines() if line.strip()), "idea")
    words = re.findall(r"\w+", first.lstrip("# "))[:6]
    return "-".join(words).lower()[:60] or "idea"


async def event_stream(
    relay: Relay, disconnected: Callable[[], Awaitable[bool]]
) -> AsyncGenerator[str]:
    """Server-sent events: the whole state first, then each new item.

    A page that reconnects draws itself from the state again, so nothing is
    lost between its streams. Items reach the queue from the relay's reader
    thread; waiting on it happens in a worker thread, a second at a time, so
    a closed page is noticed within a second.
    """
    subscriber = relay.subscribe()
    try:
        yield f"event: state\ndata: {json.dumps(relay.state(), ensure_ascii=False)}\n\n"
        quiet = 0.0
        while not await disconnected():
            try:
                item = await asyncio.to_thread(subscriber.get, True, 1.0)
            except queue.Empty:
                quiet += 1.0
                if quiet >= PING_S:
                    quiet = 0.0
                    yield ": ping\n\n"
                continue
            quiet = 0.0
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
    finally:
        relay.unsubscribe(subscriber)


def create_app(settings: Settings, relay: Relay) -> FastAPI:
    app = FastAPI(title="Figo", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def token(request: Request, call_next: Callable) -> Any:
        given = request.query_params.get("token") or request.cookies.get(COOKIE) or ""
        if not secrets.compare_digest(given.encode(), settings.token.encode()):
            return JSONResponse(
                {"error": "Open the URL figo web printed."}, status_code=403
            )
        response = await call_next(request)
        if request.query_params.get("token"):
            response.set_cookie(
                COOKIE, settings.token, httponly=True, samesite="strict"
            )
        return response

    def figure(figure_id: str) -> Path:
        try:
            return packs.figure_dir(settings.packs, figure_id)
        except packs.NotFound as error:
            raise HTTPException(404, str(error)) from error

    def idle() -> None:
        if relay.state()["busy"]:
            raise HTTPException(409, BUSY)

    @app.exception_handler(BrokenPipeError)
    async def pi_gone(_request: Request, _exc: BrokenPipeError) -> JSONResponse:
        # The relay restarts pi once; after that a command has nowhere to go.
        where = f"; its errors are in {relay.pi.log}" if relay.pi.log else ""
        return JSONResponse({"error": f"pi is not running{where}. Restart figo web."},
                            status_code=503)  # fmt: skip

    @app.exception_handler(HTTPException)
    async def error(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    # -- the page -----------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

    @app.get("/static/{path:path}")
    def static(path: str) -> FileResponse:
        try:
            return FileResponse(packs.safe_file(STATIC, path))
        except packs.NotFound as error:
            raise HTTPException(404, str(error)) from error

    # -- pi -----------------------------------------------------------------

    @app.get("/api/state")
    def state() -> dict:
        return relay.state()

    @app.get("/api/events")
    async def events(request: Request) -> StreamingResponse:
        return StreamingResponse(
            event_stream(relay, request.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/commands")
    def commands() -> dict:
        """What ``/`` offers: pi's own list (extension commands, prompt
        templates, skills), then the built-ins the server runs itself. A pi
        that cannot answer leaves the built-ins."""
        try:
            listed = (relay.request({"type": "get_commands"}) or {}).get("commands", [])
        except (RuntimeError, TimeoutError, OSError):
            listed = []
        found = [{"name": c["name"], "description": c.get("description") or "",
                  "source": c.get("source") or "extension"}
                 for c in listed if isinstance(c, dict) and c.get("name")]  # fmt: skip
        return {"commands": found + BUILTINS}

    @app.post("/api/prompt")
    def prompt(body: PromptBody) -> dict:
        # pi's built-ins are not prompts in RPC mode: sent as one, /new and
        # /compact would reach the model as plain text.
        name, _, rest = body.text.strip().partition(" ")
        if name == "/new" and not rest.strip():
            return {"ok": True, "new": run_pi(relay.new_session)}
        if name == "/compact":
            command = {"type": "compact"}
            if rest.strip():
                command["customInstructions"] = rest.strip()
            # Compacting is one model call over the whole conversation.
            return {
                "ok": True,
                "compact": run_pi(lambda: relay.request(command, timeout=600.0)),
            }
        relay.prompt(body.text)
        return {"ok": True}

    @app.post("/api/abort")
    def abort() -> dict:
        relay.abort()
        return {"ok": True}

    @app.post("/api/answer")
    def answer(body: AnswerBody) -> dict:
        try:
            relay.answer(body.id, body.value, body.confirmed, body.cancelled)
        except DialogGone as gone:
            raise HTTPException(409, "That question was already answered.") from gone
        return {"ok": True}

    @app.post("/api/mode")
    def mode(body: ModeBody) -> dict:
        relay.prompt(f"/figo-mode {body.mode}")
        return {"ok": True}

    @app.post("/api/stop")
    def stop() -> dict:
        relay.prompt("/figo-stop")
        return {"ok": True}

    def ask_pi(command: dict) -> Any:
        return run_pi(lambda: relay.request(command))

    def run_pi(call: Callable[[], Any]) -> Any:
        """``call`` a request to pi; its refusal and silence become HTTP errors."""
        try:
            return call()
        except RuntimeError as error:
            raise HTTPException(400, str(error)) from error
        except TimeoutError as error:
            raise HTTPException(504, str(error)) from error

    def ref(model: dict | None) -> str | None:
        return f"{model['provider']}/{model['id']}" if model else None

    @app.get("/api/models")
    def models() -> dict:
        """pi's models and the session's: in RPC mode pi has no picker, and a
        default it cannot resolve falls back to a model the user may not have."""
        available = (ask_pi({"type": "get_available_models"}) or {}).get("models", [])
        current = (ask_pi({"type": "get_state"}) or {}).get("model")
        return {
            "current": ref(current),
            "models": [{"ref": ref(m), "name": m.get("name") or m["id"],
                        "provider": m["provider"]} for m in available],
        }  # fmt: skip

    @app.post("/api/model")
    def model(body: ModelBody) -> dict:
        provider, _, model_id = body.model.partition("/")
        if not provider or not model_id:
            raise HTTPException(422, f"{body.model}: give the model as provider/id")
        ask_pi({"type": "set_model", "provider": provider, "modelId": model_id})
        return {"ok": True}

    @app.post("/api/upload")
    async def upload(request: Request, name: str) -> dict:
        safe = _safe_name(name)
        if Path(safe).suffix not in UPLOAD_SUFFIXES:
            allowed = " ".join(sorted(UPLOAD_SUFFIXES))
            raise HTTPException(400, f"{name}: figo takes {allowed}")
        folder = _new_folder(settings.uploads, Path(safe).stem)
        path = folder / safe
        path.write_bytes(await request.body())
        return {"path": str(path)}

    @app.post("/api/new")
    def new(body: NewBody) -> dict:
        idle()
        # A path copied from a file manager often comes quoted; /figo-paper
        # strips one pair the same way (pi/figo/args.ts, ``unquote``).
        source = re.sub(r"^([\"'])(.*)\1$", r"\2", body.input.strip(), flags=re.DOTALL)
        if body.task != "figure":
            # /figo-edit takes an image and /figo-poster a paper; neither takes
            # an idea or the figure's options, so they are refused, not dropped.
            given = [name for name, value in (
                ("an idea", body.idea), ("an aspect", body.aspect),
                ("a style", body.style), ("a sketch", body.sketch),
                ("references", "".join(body.ref)),
            ) if value.strip()]  # fmt: skip
            if given:
                raise HTTPException(
                    422, f"/figo-{body.task} takes no {', '.join(given)}"
                )
            if not source:
                wanted = "an image" if body.task == "edit" else "a paper or an arXiv ID"
                raise HTTPException(422, f"Give {wanted}.")
            relay.prompt(f"/figo-{body.task} {_word(source)}")
            return {"ok": True}
        if body.idea.strip():
            path = _new_folder(settings.uploads, _idea_name(body.idea)) / "idea.md"
            path.write_text(body.idea, encoding="utf-8")
            source = str(path)
        if not source:
            raise HTTPException(422, "Give a paper, an arXiv ID, or an idea.")
        words = [_word(source)]
        for flag, value in (("--aspect", body.aspect), ("--style", body.style),
                            ("--sketch", body.sketch)):  # fmt: skip
            if value.strip():
                words += [flag, _word(value.strip())]
        for ref in body.ref:
            words += ["--ref", _word(ref)]
        relay.prompt("/figo-paper " + " ".join(words))
        return {"ok": True}

    @app.post("/api/resume")
    def resume(body: ResumeBody) -> dict:
        idle()
        path = figure(body.figure)
        command = {
            "edit": "/figo-edit",
            "poster": "/figo-poster",
        }.get(packs.pack_kind(path), "/figo-paper")
        relay.prompt(f"{command} {_word(str(path))}")
        return {"ok": True}

    # -- packs --------------------------------------------------------------

    @app.get("/api/progress/assets")
    def progress_assets(pack: str = "", stage: str = "") -> dict:
        """The pictures and text a running stage made so far, for the board.
        A pack that is not a figure pack under the packs (edit, poster, not
        written yet) has none: an empty answer, never an error."""
        figure_id = packs.figure_id(settings.packs, pack)
        if figure_id is None:
            return {"figure": None, "images": [], "text": None}
        return {"figure": figure_id, **packs.stage_assets(figure(figure_id), stage)}

    @app.get("/api/projects")
    def projects() -> list:
        return packs.projects(settings.packs)

    @app.get("/api/file")
    def any_file(path: str) -> FileResponse:
        """A file a note names by its absolute path (a candidate, a picture),
        served only from the packs or the uploads."""
        wanted = Path(path)
        if wanted.is_absolute():
            for root in (settings.packs, settings.uploads):
                root = root.resolve()
                try:
                    found = packs.safe_file(root, str(wanted.relative_to(root)))
                    return FileResponse(found, headers=FILE_HEADERS)
                except (ValueError, packs.NotFound):
                    continue
        raise HTTPException(404, f"{path} is not a file in the packs or the uploads")

    @app.get("/api/figures/{figure_id:path}/candidates")
    def candidates(figure_id: str) -> dict:
        return packs.candidates(figure(figure_id))

    @app.get("/api/figures/{figure_id:path}/runs/{run_id}")
    def run(figure_id: str, run_id: str) -> dict:
        try:
            return packs.run(figure(figure_id), run_id)
        except packs.NotFound as error:
            raise HTTPException(404, str(error)) from error

    @app.get("/api/figures/{figure_id:path}/runs")
    def runs(figure_id: str) -> list:
        return packs.runs(figure(figure_id))

    @app.get("/api/figures/{figure_id:path}/tree")
    def tree(figure_id: str) -> list:
        return packs.tree(figure(figure_id))

    @app.get("/api/figures/{figure_id:path}/report")
    def report(figure_id: str) -> dict:
        return {"markdown": packs.report(figure(figure_id))}

    @app.get("/api/figures/{figure_id:path}/file")
    def file(figure_id: str, path: str) -> FileResponse:
        try:
            found = packs.safe_file(figure(figure_id), path)
            return FileResponse(found, headers=FILE_HEADERS)
        except packs.NotFound as error:
            raise HTTPException(404, str(error)) from error

    return app


def url(settings: Settings) -> str:
    """The address to open, token included. A server bound to every address
    (``0.0.0.0``, ``::``) is still opened through this machine."""
    host = "127.0.0.1" if settings.host in ("0.0.0.0", "::", "") else settings.host
    return f"http://{host}:{settings.port}/?token={settings.token}"


def serve(settings: Settings, relay: Relay) -> None:
    """Serve the page until Ctrl+C or SIGTERM; uvicorn handles both and
    returns, and the caller stops pi."""
    import uvicorn

    config = uvicorn.Config(
        create_app(settings, relay), host=settings.host, port=settings.port,
        log_level="warning",
    )  # fmt: skip
    uvicorn.Server(config).run()
