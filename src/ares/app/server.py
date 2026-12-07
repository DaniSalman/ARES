"""The ARES app FastAPI server (offline replay by default; optional live Red run).

Serves the operator console (``ui/index.html``) and streams events over a WebSocket
using the SAME event contract the console already consumes, so the console renders
with zero view-layer changes. Routes:

* ``GET  /``            — serve the console page.
* ``GET  /ui/{path}``   — serve static assets next to the page.
* ``WS   /ws``          — restore the session so far (live run if any, else the
  replay) and stream new events as JSON.
* ``POST /api/chat``    — ``{message}`` -> ``{reply}`` via the Orchestrator.
* ``POST /api/run``     — ``{action}`` (start|pause|restart|replay|speed) drives the
  offline replay. ``{action:"start", mode:"live", target, ...}`` starts a REAL Red run
  (needs ``ARES_RED_LIVE=1``; see :mod:`ares.app.live`); ``{action:"stop"|"abort"}``
  stops it. Errors are ``{"error": message, "code": code}``.
* ``GET  /api/health``  — ``{status:"ok", llm_chat, live_red, live_blue, allowed_hosts, ...}``.
* ``GET  /api/review``  — the current defensive review queue.
* ``GET  /api/review/architecture`` — the configured source root's architecture brief.

Binds 127.0.0.1 only (see ``ares serve`` / the CLI). Same-origin; no CORS, no
auth (local dev). By default it runs nothing offensive and talks to no target: the
replay is a descriptive stand-in. A live Red run is opt-in (``ARES_RED_LIVE=1``),
scope-checked against the RoE allowlist, containerized, spend-capped and one at a time.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ares.app import events
from ares.app.architecture import ArchitectureBrief
from ares.app.live import LiveRunError
from ares.app.orchestrator import LLM_ENV_FLAG, Orchestrator
from ares.app.review import ReviewQueue
from ares.app.scenario import ENGAGEMENT, MODEL, TARGET

# ui/ lives at the repo root: src/ares/app/server.py -> parents[3] == repo root.
_DEFAULT_UI_DIR = Path(__file__).resolve().parents[3] / "ui"


def _ui_dir() -> Path:
    override = os.environ.get("ARES_APP_UI_DIR")
    return Path(override).expanduser().resolve() if override else _DEFAULT_UI_DIR


class ChatIn(BaseModel):
    message: str = Field(default="", max_length=8192)


class RunIn(BaseModel):
    action: str = Field(default="")
    speed: float | None = None
    # Live Red run (mode="live", action="start"); see ares.app.live.
    mode: str | None = Field(default=None, max_length=16)
    target: str | None = Field(default=None, max_length=2048)
    objective: str | None = Field(default=None, max_length=1000)
    vuln_classes: list[str] | None = Field(default=None, max_length=8)
    max_steps: int | None = None
    # Operator-supplied authorized test credentials (accounts / cookie / bearer / headers).
    # Shape-validated by ares.red.auth.parse_auth; a bad shape is a 400 "bad_auth". The
    # response only ever echoes auth.public() (labels + booleans), never a secret value.
    auth: dict | None = Field(default=None)


def _error(exc: LiveRunError) -> JSONResponse:
    return JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status)


def create_app(orchestrator: Orchestrator | None = None) -> FastAPI:
    """Build the FastAPI app. An ``Orchestrator`` can be injected for tests."""
    orch = orchestrator or Orchestrator()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await orch.live.shutdown()  # never leave a paid sandbox container running

    # Keep request telemetry off for the local console, even with global providers.
    app = FastAPI(
        title="ARES operator console",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.state.orchestrator = orch

    @app.get("/api/health")
    async def health() -> JSONResponse:
        return JSONResponse({
            "status": "ok",
            "clients": orch.broadcaster.client_count,
            "running": orch.runner.running,
            "llm_chat": os.environ.get(LLM_ENV_FLAG) == "1",
            **orch.live.health(),
        })

    @app.post("/api/chat")
    async def chat(body: ChatIn) -> JSONResponse:
        reply = await orch.handle_chat(body.message)
        return JSONResponse({"reply": reply})

    @app.get("/api/review")
    async def review_queue() -> ReviewQueue:
        return orch.review.snapshot()

    @app.get("/api/review/architecture")
    async def source_architecture() -> ArchitectureBrief:
        return await asyncio.to_thread(orch.source_brief)

    @app.post("/api/run")
    async def run(body: RunIn) -> JSONResponse:
        action = (body.action or "").strip().lower()
        mode = (body.mode or "replay").strip().lower()
        live = orch.live
        if mode not in ("replay", "offline", "live"):
            return JSONResponse(
                {"error": f"unknown mode: {mode!r} (use replay|live)", "code": "bad_mode"},
                status_code=400,
            )
        try:
            # Stop/abort ends a live run (a live run cannot be paused).
            if action == "abort" or (action == "stop" and (live.active or mode == "live")):
                info = await live.abort()
                return JSONResponse(
                    {"ok": True, "action": action, "mode": "live", "running": False, **info})
            if mode == "live":
                if action not in ("start", "run"):
                    return JSONResponse(
                        {"error": "mode live supports action start (and stop|abort to end it)",
                         "code": "bad_action"}, status_code=400)
                info = await live.start(
                    target=body.target, vuln_classes=body.vuln_classes,
                    max_steps=body.max_steps, objective=body.objective, auth=body.auth)
                return JSONResponse(
                    {"ok": True, "action": "start", "mode": "live", "running": True, **info})
            if live.active and action in (
                "start", "run", "resume", "pause", "restart", "reset", "replay"
            ):
                return JSONResponse(
                    {"error": "a live run is in progress; stop it first "
                              "(live runs cannot be paused or replayed)", "code": "run_active"},
                    status_code=409)
        except LiveRunError as exc:
            return _error(exc)

        if action in ("start", "run", "resume"):
            await orch.start_run()
        elif action in ("pause", "stop"):
            await orch.pause_run()
        elif action in ("restart", "reset"):
            await orch.restart_run()
        elif action == "replay":
            await orch.restart_run(play=True)
        elif action == "speed":
            if body.speed is None or body.speed not in (0.5, 1, 2, 4):
                return JSONResponse({"error": "use a speed of 0.5, 1, 2, or 4"}, status_code=400)
            orch.set_speed(body.speed)
        else:
            return JSONResponse(
                {"error": f"unknown action: {action!r} (use start|pause|restart|replay|speed)"},
                status_code=400,
            )
        return JSONResponse({"ok": True, "action": action, "running": orch.runner.running})

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        scheme = "https" if websocket.url.scheme == "wss" else "http"
        if origin is not None and origin != f"{scheme}://{websocket.headers['host']}":
            await websocket.close(code=1008)
            return
        await websocket.accept()
        # Subscribe and take the snapshot before handing control back to the runner.
        queue = orch.broadcaster.subscribe()
        if (live_session := orch.live.session_events()) is not None:
            # A live Red session (running or finished) owns the stream until the replay
            # is started again; its recorded events begin with its own run_state.
            snapshot = [
                events.log("info", "Connected to ARES backend (live Red run).", t=0),
                *live_session,
            ]
        else:
            snapshot = [
                events.log("info", "Connected to ARES backend (simulated replay).", t=0),
                events.run_state("idle", engagement=ENGAGEMENT, target=TARGET, model=MODEL, t=0),
                *orch.runner.emitted_events(),
            ]
            if paused := orch.replay_pause_event():
                snapshot.append(paused)

        async def send_events() -> None:
            for event in snapshot:
                await websocket.send_json(event)
            while True:
                await websocket.send_json(await queue.get())

        async def wait_for_disconnect() -> None:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return

        tasks = [asyncio.create_task(send_events()), asyncio.create_task(wait_for_disconnect())]
        try:
            with suppress(asyncio.CancelledError):
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            orch.broadcaster.unsubscribe(queue)
            for task in tasks:
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(*tasks, return_exceptions=True)

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        page = _ui_dir() / "index.html"
        if not page.is_file():
            return HTMLResponse(
                "<h1>ARES console not found</h1><p>Expected ui/index.html; set "
                "ARES_APP_UI_DIR to its directory.</p>",
                status_code=500,
            )
        return HTMLResponse(page.read_text(encoding="utf-8"))

    @app.get("/ui/{asset_path:path}", response_model=None)
    async def static_asset(asset_path: str) -> FileResponse | JSONResponse:
        base = _ui_dir()
        try:
            candidate = (base / asset_path).resolve()
        except (OSError, RuntimeError):
            return JSONResponse({"error": "not found"}, status_code=404)
        # Path-traversal guard: the resolved path must stay inside ui/.
        if base != candidate and base not in candidate.parents:
            return JSONResponse({"error": "not found"}, status_code=404)
        if not candidate.is_file():
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(candidate)

    return app


# The ASGI app for `uvicorn ares.app.server:app` and `ares serve`.
app = create_app()
