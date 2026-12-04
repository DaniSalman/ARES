"""The FastAPI routes respond and the WebSocket streams events.

Uses Starlette's TestClient (no real network, no LLM). A fast runner is injected
so the scenario streams promptly under test.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
from opentelemetry import _logs
from opentelemetry.sdk._logs import LoggerProvider

pytest.importorskip("fastapi")
from starlette.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from ares.app import events  # noqa: E402
from ares.app.engines import OfflineBlueEngine, OfflineRedEngine  # noqa: E402
from ares.app.events import EventBroadcaster  # noqa: E402
from ares.app.orchestrator import Orchestrator  # noqa: E402
from ares.app.review import FindingReport  # noqa: E402
from ares.app.scenario import ScenarioRunner, TimedEvent  # noqa: E402
from ares.app.server import create_app  # noqa: E402


def _client(scenario: list[TimedEvent] | None = None, *, speed: float = 100_000.0) -> TestClient:
    broadcaster = EventBroadcaster()
    runner = ScenarioRunner(broadcaster, scenario, speed)
    orch = Orchestrator(broadcaster=broadcaster, runner=runner)
    return TestClient(create_app(orch), base_url="http://localhost")


def test_health_ok() -> None:
    with _client() as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["llm_chat"] is False  # LLM path off by default


def test_console_does_not_initialize_framework_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = Mock(side_effect=AssertionError("unexpected FastAPI telemetry logger"))
    provider = LoggerProvider(shutdown_on_exit=False)
    monkeypatch.setattr(_logs, "get_logger_provider", lambda: provider)
    monkeypatch.setattr(_logs, "get_logger", logger)

    with _client() as client:
        assert client.get("/api/health").status_code == 200
        with client.websocket_connect("ws://localhost/ws") as ws:
            assert ws.receive_json()["type"] == "log"
    logger.assert_not_called()


def test_index_serves_the_console_page() -> None:
    with _client() as client:
        res = client.get("/")
        assert res.status_code == 200
        assert "ARES Operator Console" in res.text
        assert "text/html" in res.headers["content-type"]


def test_chat_returns_a_reply() -> None:
    with _client() as client:
        res = client.post("/api/chat", json={"message": "explain"})
        assert res.status_code == 200
        assert "ares" in res.json()["reply"].lower()


def test_orchestrator_brief_and_review_are_available_without_agent_calls(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "service"\ndependencies = ["fastapi>=0.110"]', encoding="utf-8"
    )
    red = Mock(spec=OfflineRedEngine)
    blue = Mock(spec=OfflineBlueEngine)
    orch = Orchestrator(red_engine=red, blue_engine=blue, source_root=tmp_path)
    orch.review.submit_finding(FindingReport(
        id="F-1", title="Order access review", component="orders",
        original_check="baseline", related_checks=("related",), behavior_check="normal-behavior",
    ))

    with TestClient(create_app(orch), base_url="http://localhost") as client:
        review = client.get("/api/review")
        assert review.json()["next_review_id"] == "F-1"
        assert review.json()["reviews"][0]["phase"] == "needs_evidence"
        assert client.post("/api/review", json={}).status_code == 405
        brief = client.get("/api/review/architecture")
        assert brief.json()["manifests"][0]["project"] == "service"
        status = client.post("/api/chat", json={"message": "review status"}).json()["reply"]
        assert "F-1" in status and "independently verified" in status
        reply = client.post("/api/chat", json={"message": "review guidance F-1"}).json()["reply"]
        assert "Follow-up for F-1" in reply and "trusted record" in reply
        actual = client.post("/api/chat", json={"message": "source brief"}).json()["reply"]
        assert "fastapi >=0.110" in actual
        demo = client.post("/api/chat", json={"message": "brief"}).json()["reply"]
        assert "Scenario architecture" in demo

    red.run.assert_not_called()
    blue.remediate.assert_not_called()


def test_run_actions() -> None:
    with _client() as client:
        for action in ("start", "pause", "restart"):
            res = client.post("/api/run", json={"action": action})
            assert res.status_code == 200
            assert res.json()["ok"] is True
        bad = client.post("/api/run", json={"action": "nope"})
        assert bad.status_code == 400
        assert client.post("/api/run", json={"action": "speed", "speed": 4}).status_code == 200
        assert client.post("/api/run", json={"action": "speed", "speed": 0}).status_code == 400


def test_chat_and_controls_share_replay_state_across_websocket_connections() -> None:
    timeline = [
        {"at": 0, "event": events.run_state("running")},
        {"at": 0, "event": events.handoff("orchestrator", "red", "brief", directive="Example")},
        {"at": 30_000, "event": events.run_state("done")},
    ]
    with _client(timeline, speed=1) as client:
        with client.websocket_connect("ws://localhost/ws") as ws:
            assert ws.receive_json()["type"] == "log"
            assert ws.receive_json()["state"] == "idle"

            assert client.post("/api/chat", json={"message": "please run it"}).status_code == 200
            assert ws.receive_json()["state"] == "running"
            assert ws.receive_json()["directive"] == "Example"

            assert client.post("/api/chat", json={"message": "pause"}).status_code == 200
            assert ws.receive_json()["state"] == "paused"

            with client.websocket_connect("ws://localhost/ws") as resumed:
                assert resumed.receive_json()["type"] == "log"
                assert resumed.receive_json()["state"] == "idle"
                assert resumed.receive_json()["state"] == "running"
                assert resumed.receive_json()["directive"] == "Example"
                assert resumed.receive_json()["state"] == "paused"

                assert client.post("/api/run", json={"action": "start"}).status_code == 200
                assert resumed.receive_json()["state"] == "running"
                assert client.post("/api/run", json={"action": "replay"}).status_code == 200
                assert resumed.receive_json()["state"] == "idle"
                assert resumed.receive_json()["state"] == "running"
                assert resumed.receive_json()["directive"] == "Example"

            assert client.post("/api/run", json={"action": "pause"}).status_code == 200


def test_static_asset_traversal_is_blocked() -> None:
    with _client() as client:
        res = client.get("/ui/%2e%2e%2fpyproject.toml")
        assert res.status_code == 404


def test_console_accepts_loopback_hosts_and_same_origin_websockets() -> None:
    with _client() as client:
        assert client.get("/api/health", headers={"host": "other.invalid"}).status_code == 400
        assert client.get("/api/health", headers={"host": "127.0.0.1:8787"}).status_code == 200
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect("ws://localhost/ws", headers={"origin": "https://other.invalid"}):
                pytest.fail("A different browser origin must be rejected")
        assert error.value.code == 1008

        with client.websocket_connect(
            "ws://localhost/ws", headers={"origin": "http://localhost"},
        ) as ws:
            assert ws.receive_json()["type"] == "log"


def test_chat_rejects_oversized_messages() -> None:
    with _client() as client:
        response = client.post("/api/chat", json={"message": "x" * 8193})
        assert response.status_code == 422
