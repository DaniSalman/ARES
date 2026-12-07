"""Offline tests for operator credentials over ``POST /api/run`` (mode=live).

A FAKE Red engine captures the Objective it is handed; no docker, no network, no model, no
target. These prove the app-layer credential contract:

* ``auth`` is shape-validated by :func:`ares.red.auth.parse_auth` AFTER the scope check;
* a bad shape is a 400 ``bad_auth`` that starts nothing and never reflects a value;
* the credentials reach the engine's Objective unchanged;
* the ``/api/run`` response, the event stream and ``/api/health`` carry ONLY
  ``auth.public()`` (labels + booleans) - never a secret value;
* a run with no ``auth`` still works and reports ``auth_provided: False``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator

import pytest

pytest.importorskip("fastapi")
from starlette.testclient import TestClient  # noqa: E402

from ares.app.engines import OfflineBlueEngine  # noqa: E402
from ares.app.events import EventBroadcaster  # noqa: E402
from ares.app.orchestrator import Orchestrator  # noqa: E402
from ares.app.scenario import ScenarioRunner  # noqa: E402
from ares.app.server import create_app  # noqa: E402
from ares.red.engine import AttackTrace, Objective, Step, Target  # noqa: E402

TARGET = "http://127.0.0.1:8099"

PW = "PW-DO-NOT-LEAK-7788"
COOKIE = "session=CK-DO-NOT-LEAK-9900"
BEARER = "BR-DO-NOT-LEAK-1122"
APIKEY = "AK-DO-NOT-LEAK-3344"
SECRETS = (PW, COOKIE, BEARER, APIKEY)
AUTH_BODY = {
    "accounts": [{"label": "alice", "username": "alice", "password": PW}],
    "cookie": COOKIE,
    "bearer": BEARER,
    "headers": {"X-Api-Key": APIKEY},
}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ARES_RED_LIVE", "ARES_RED_UNSAFE_LOCAL", "ARES_RED_PRICE_CAP", "ARES_MAX_SPEND_USD",
        "ARES_BLUE_LIVE", "ARES_TARGET_ALLOWLIST", "ARES_RED_MODEL", "ARES_APP_LLM",
    ):
        monkeypatch.delenv(name, raising=False)


class CapturingRed:
    """Records the Objective it is handed and returns a benign, secret-free trace."""

    def __init__(self) -> None:
        self.objectives: list[Objective] = []
        self.started = threading.Event()

    def preflight(self) -> str | None:
        return None

    def set_progress(self, callback) -> None:  # noqa: ANN001
        self._callback = callback

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        self.objectives.append(objective)
        self.started.set()
        step = Step(index=0, thought="probe", action="exploit_sqli(url=...)",
                    observation="INJECTABLE: yes\nDUMPED: 1 rows")
        return AttackTrace(target=target, objective=objective, steps=[step], findings=[])


@pytest.fixture
def client_red(monkeypatch) -> Iterator[tuple[TestClient, CapturingRed, Orchestrator]]:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    broadcaster = EventBroadcaster()
    runner = ScenarioRunner(broadcaster, None, 100_000.0)
    red = CapturingRed()
    orch = Orchestrator(broadcaster=broadcaster, runner=runner, red_engine=red,
                        blue_engine=OfflineBlueEngine())
    orch.live._heartbeat_s = 10.0
    with TestClient(create_app(orch), base_url="http://localhost") as client:
        yield client, red, orch


def _start(client: TestClient, **extra: object):
    body = {"action": "start", "mode": "live", "target": TARGET, **extra}
    return client.post("/api/run", json=body)


def _wait_idle(client: TestClient, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        health = client.get("/api/health").json()
        if not health["live_active"]:
            return health
        time.sleep(0.02)
    raise AssertionError("the live run did not finish")


def _read_until(ws, predicate: Callable[[dict], bool], limit: int = 200) -> list[dict]:
    seen: list[dict] = []
    for _ in range(limit):
        event = ws.receive_json()
        seen.append(event)
        if predicate(event):
            return seen
    raise AssertionError(f"not seen in {limit}: {[e['type'] for e in seen]}")


def _is_done(e: dict) -> bool:
    return e["type"] == "run_state" and e["state"] == "done"


def test_auth_is_threaded_to_the_engine_and_response_is_public_only(client_red) -> None:
    client, red, _ = client_red
    res = _start(client, auth=AUTH_BODY)
    assert res.status_code == 200
    body = res.json()
    assert body["auth"] == {
        "auth_provided": True, "auth_accounts": ["alice"], "auth_headers": ["X-Api-Key"],
        "auth_cookie": True, "auth_bearer": True,
    }
    assert not any(s in res.text for s in SECRETS)  # no value anywhere in the response

    _wait_idle(client)
    obj = red.objectives[-1]  # the engine got the real credentials (engine side only)
    assert obj.auth is not None
    assert obj.auth.accounts[0].password == PW
    assert obj.auth.cookie == COOKIE and obj.auth.bearer == BEARER
    assert obj.auth.headers == (("X-Api-Key", APIKEY),)


@pytest.mark.parametrize("bad", [
    {"accounts": [{"username": "alice", "password": "SHOULD-NOT-REFLECT-55"}], "surprise": 1},
    {"accounts": [{"password": "SHOULD-NOT-REFLECT-55"}]},  # missing username
    {"headers": {"Host": "evil"}},                           # header injection attempt
])
def test_bad_auth_shape_is_400_bad_auth_and_starts_nothing(client_red, bad) -> None:
    client, red, orch = client_red
    res = _start(client, auth=bad)
    assert res.status_code == 400 and res.json()["code"] == "bad_auth"
    assert "SHOULD-NOT-REFLECT-55" not in res.text  # the error never echoes a value
    assert red.objectives == [] and orch.live.active is False
    assert orch.live.session_events() is None


def test_out_of_scope_target_is_refused_before_auth_is_parsed(client_red) -> None:
    client, red, _ = client_red
    # Both the target and the auth are bad; scope must win (403), not bad_auth.
    res = _start(client, target="http://evil.example.com",
                 auth={"accounts": [{"password": "SHOULD-NOT-REFLECT-55"}]})
    assert res.status_code == 403 and res.json()["code"] == "out_of_scope"
    assert red.objectives == []


def test_no_secret_in_the_event_stream_or_health_but_labels_are_shown(client_red) -> None:
    client, _, _ = client_red
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client, auth=AUTH_BODY).status_code == 200
        stream = _read_until(ws, _is_done)
    joined = json.dumps(stream)
    assert not any(s in joined for s in SECRETS)
    assert "alice" in joined and "X-Api-Key" in joined  # labels/names are not secret
    assert not any(s in client.get("/api/health").text for s in SECRETS)


def test_no_auth_still_works_and_reports_not_provided(client_red) -> None:
    client, red, _ = client_red
    res = _start(client)  # no "auth" key at all
    assert res.status_code == 200
    assert res.json()["auth"] == {
        "auth_provided": False, "auth_accounts": [], "auth_headers": [],
        "auth_cookie": False, "auth_bearer": False,
    }
    _wait_idle(client)
    assert red.objectives[-1].auth is None
