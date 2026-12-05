"""The ARES app FastAPI server (OFFLINE app shell).

Serves the operator console (``ui/index.html``) and streams the descriptive
scenario over a WebSocket using the SAME event contract the console already
consumes, so the console renders with zero view-layer changes. Routes:

* ``GET  /``            — serve the console page.
* ``GET  /ui/{path}``   — serve static assets next to the page.
* ``WS   /ws``          — restore the replay so far and stream new events as JSON.
* ``POST /api/chat``    — ``{message}`` -> ``{reply}`` via the Orchestrator.
* ``POST /api/run``     — ``{action}`` (start|pause|restart|replay|speed).
* ``GET  /api/health``  — ``{status:"ok"}``.
* ``GET  /api/review``  — the current defensive review queue.
* ``GET  /api/review/architecture`` — the configured source root's architecture brief.

Binds 127.0.0.1 only (see ``ares serve`` / the CLI). Same-origin; no CORS, no
auth (local dev). Runs nothing offensive and talks to no target. The real
Red/Blue loop is deferred — this streams a descriptive stand-in.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ares.app import events
from ares.app.architecture import ArchitectureBrief
from ares.app.orchestrator import LLM_ENV_FLAG, Orchestrator
from ares.app.review import ReviewQueue
from ares.app.scenario import ENGAGEMENT, MODEL, TARGET

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.app.campaign_session import CampaignSession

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


def create_app(
    orchestrator: Orchestrator | None = None,
    *,
    campaign_session: CampaignSession | None = None,
    campaign_run_fn: Callable[[], None] | None = None,
) -> FastAPI:
    """Build the FastAPI app. An ``Orchestrator`` can be injected for tests.

    When ``campaign_session`` is given (R09, §15.3), ``/ws`` and ``/api/run`` drive
    the REAL review-first campaign instead of the descriptive scenario: the socket
    streams the session's journal-derived events, and start/pause/resume/stop
    address the actual controller through the session's cooperative control.
    ``campaign_run_fn`` runs the assembled driver and is started on the first
    ``start``. The scenario path is unchanged when no session is supplied.
    """
    # Keep request telemetry off for the local console, even with global providers.
    app = FastAPI(
        title="ARES operator console",
        docs_url=None,
        redoc_url=None,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    orch = orchestrator or Orchestrator()
    app.state.orchestrator = orch
    app.state.campaign_session = campaign_session
    # The console socket and controls use the campaign broadcaster when live.
    stream = campaign_session.broadcaster if campaign_session is not None else orch.broadcaster

    @app.get("/api/health")
    async def health() -> JSONResponse:
        running = (
            campaign_session.running if campaign_session is not None else orch.runner.running
        )
        return JSONResponse({
            "status": "ok",
            "clients": stream.client_count,
            "running": running,
            "mode": campaign_session.mode if campaign_session is not None else "simulated",
            "llm_chat": os.environ.get(LLM_ENV_FLAG) == "1",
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

    @app.get("/api/candidates/{candidate_id}/diff")
    async def candidate_diff(candidate_id: str) -> JSONResponse:
        if campaign_session is None:
            return JSONResponse({"error": "no live candidate"}, status_code=404)
        try:
            detail = await asyncio.to_thread(campaign_session.candidate_diff, candidate_id)
        except ValueError:
            return JSONResponse({"error": "diff unavailable for safe inspection"}, status_code=409)
        if detail is None:
            return JSONResponse({"error": "candidate not found"}, status_code=404)
        return JSONResponse(detail, headers={"Cache-Control": "no-store"})

    @app.post("/api/run")
    async def run(body: RunIn) -> JSONResponse:
        action = (body.action or "").strip().lower()
        if campaign_session is not None:
            return await _campaign_run(action)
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

    async def _campaign_run(action: str) -> JSONResponse:
        if campaign_session is None:  # pragma: no cover - guarded by the caller
            return JSONResponse({"error": "no campaign session"}, status_code=500)
        if action in ("start", "run", "resume"):
            if campaign_run_fn is None and not campaign_session.started:
                return JSONResponse(
                    {"error": "no campaign is wired to run"}, status_code=409,
                )
            await campaign_session.start(campaign_run_fn or (lambda: None))
        elif action == "pause":
            await campaign_session.pause()
        elif action in ("stop", "restart", "reset"):
            await campaign_session.stop()
        else:
            return JSONResponse(
                {"error": f"unknown action: {action!r} (use start|pause|resume|stop)"},
                status_code=400,
            )
        return JSONResponse({
            "ok": True, "action": action,
            "running": campaign_session.running, "state": campaign_session.run_state_value(),
        })

    @app.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin")
        scheme = "https" if websocket.url.scheme == "wss" else "http"
        if origin is not None and origin != f"{scheme}://{websocket.headers['host']}":
            await websocket.close(code=1008)
            return
        await websocket.accept()
        # Subscribe and take the snapshot before handing control back to the runner.
        queue = stream.subscribe()
        if campaign_session is not None:
            # Live campaign: replay the journal-derived history (reconnect-safe).
            snapshot = campaign_session.emitted_events()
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
            stream.unsubscribe(queue)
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
