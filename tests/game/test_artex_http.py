"""R03 concrete transport: request shape + status handling against a stub httpx.

No live ARTEX is reached; a MockTransport stands in for the pinned server so we
can assert the routes, params and 200-vs-202 handling the adapter relies on.
"""

from __future__ import annotations

import json

import httpx

from ares.game.artex_http import ArtexHttpTransport

_BASE = "http://localhost:18787"


def _transport(handler: object) -> ArtexHttpTransport:
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url=_BASE)
    return ArtexHttpTransport(_BASE, client=client, config_snapshot={"llm_mode": True})


def test_routes_params_and_bodies_match_the_pin() -> None:
    seen: list[tuple[str, str, dict[str, str], object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, dict(request.url.params), body))
        path = request.url.path
        if path == "/api/tasks":
            return httpx.Response(200, json={"task_id": "T1"})
        if path == "/api/report":
            return httpx.Response(200, content=b"# report")
        if path.endswith("/retests") and request.method == "POST":
            return httpx.Response(200, json={"retest_id": "RT1"})  # reuse
        if path == "/api/chat":
            return httpx.Response(202, json={"conversation_id": "C1"})
        return httpx.Response(200, json={"ok": True})

    t = _transport(handler)
    assert t.create_task({"target": "http://localhost:3000", "goal": "g"}) == {"task_id": "T1"}
    assert t.get_activity("T1", 4)["ok"] is True
    assert t.list_findings("T1", 2, 200)["ok"] is True
    assert t.get_report("T1") == b"# report"

    ack_chat = t.post_chat("T1", "hello")
    assert ack_chat.status == 202 and ack_chat.body["conversation_id"] == "C1"
    ack_retest = t.create_retest("F1", "recheck")
    assert ack_retest.status == 200  # the adapter reads this as a reuse

    # Spot-check the recorded request shapes.
    by_path = {(m, p): (params, body) for m, p, params, body in seen}
    assert by_path[("POST", "/api/tasks")][1] == {"target": "http://localhost:3000", "goal": "g"}
    assert by_path[("GET", "/api/exploration/activity")][0] == {"task": "T1", "since": "4"}
    assert by_path[("GET", "/api/exploration/findings")][0] == {
        "task_id": "T1", "page": "2", "limit": "200",
    }
    assert ("POST", "/api/chat") in by_path
    t.close()


def test_get_config_returns_operator_snapshot_without_http() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not be hit
        raise AssertionError("get_config must not make an HTTP call")

    t = _transport(handler)
    assert t.get_config() == {"llm_mode": True}
    t.close()
