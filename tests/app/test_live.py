"""Offline tests for the console's LIVE Red run (``POST /api/run`` mode=live).

Everything here uses a FAKE Red engine: no docker, no network, no model call, no target
is touched. They prove the safety-relevant behaviour of :mod:`ares.app.live`: the scope
refusal happens before anything starts, ``ARES_RED_LIVE=1`` is required, one live run at
a time, Stop kills the run (and asks the engine to), the spend cap reaches the engine,
and the events keep the shapes in :mod:`ares.app.events`.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator

import pytest

pytest.importorskip("fastapi")
from starlette.testclient import TestClient  # noqa: E402

from ares.app import events  # noqa: E402
from ares.app.engines import OfflineBlueEngine  # noqa: E402
from ares.app.events import EventBroadcaster  # noqa: E402
from ares.app.live import (  # noqa: E402
    LiveRunError,
    allowed_hosts,
    normalize_target,
    parse_vuln_classes,
    spend_cap_usd,
)
from ares.app.orchestrator import Orchestrator  # noqa: E402
from ares.app.scenario import ScenarioRunner  # noqa: E402
from ares.app.server import create_app  # noqa: E402
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass  # noqa: E402
from ares.red.engine import AttackTrace, Objective, Step, Target  # noqa: E402

TARGET = "http://127.0.0.1:8099"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "ARES_RED_LIVE", "ARES_RED_UNSAFE_LOCAL", "ARES_RED_PRICE_CAP", "ARES_MAX_SPEND_USD",
        "ARES_BLUE_LIVE", "ARES_TARGET_ALLOWLIST", "ARES_RED_MODEL", "ARES_APP_LLM",
    ):
        monkeypatch.delenv(name, raising=False)


class FakeRed:
    """A RedEngine that records its call; optionally blocks until released/aborted.

    ``progress`` steps are reported through ``set_progress`` from the worker thread (as the
    real engine's session-log tailer does) before the final trace, which holds ``steps``.
    """

    def __init__(self, *, block: bool = False, fail: str | None = None,
                 preflight: str | None = None, steps: list[Step] | None = None,
                 progress: list[Step] | None = None,
                 findings: list[Finding] | None = None) -> None:
        self.block = block
        self.fail = fail
        self._preflight = preflight
        self.steps = steps
        self.progress = progress or []
        self.findings = findings
        self._callback = None
        self.started = threading.Event()
        self.release = threading.Event()
        self.runs: list[tuple[Target, Objective]] = []
        self.aborted = False
        self.cap_seen: str | None = None

    def preflight(self) -> str | None:
        return self._preflight

    def set_progress(self, callback) -> None:
        self._callback = callback

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        self.runs.append((target, objective))
        self.cap_seen = os.environ.get("ARES_RED_PRICE_CAP")
        for early in self.progress:
            if self._callback:
                self._callback(early)
        self.started.set()
        if self.block:
            self.release.wait(10)
        if self.fail:
            raise RuntimeError(self.fail)
        step = Step(index=0, thought="probe", action="exploit_sqli(url=...)",
                    observation="INJECTABLE: yes\nDUMPED: 3 rows")
        confirmed = Finding(
            id="R-001", title="SQL injection confirmed by data extraction",
            vuln_class=VulnClass.SQLI, target=target.base_url, severity="high",
            component="/search", verdict=Verdict.CONFIRMED,
            poc=ProofOfConcept(reproduction_vector="exploit_sqli(url=...)",
                               observed_side_effect="DUMPED: 3 rows", tool="exploit_sqli"))
        unconfirmed = Finding(
            id="R-002", title="Possible issue (unconfirmed)", vuln_class=VulnClass.OTHER,
            target=target.base_url, verdict=Verdict.NEEDS_VALIDATION)
        return AttackTrace(
            target=target, objective=objective,
            steps=self.steps if self.steps is not None else [step],
            findings=self.findings if self.findings is not None else [confirmed, unconfirmed])

    def abort(self) -> None:
        self.aborted = True
        self.release.set()


class _Meter:
    def __init__(self, cap_usd: float | None = None) -> None:
        self.cap_usd = cap_usd
        self.spent_usd = 0.0
        self.tokens_in = 0
        self.tokens_out = 0


class _Proposal:
    def __init__(self, diff: str, rationale: str, retest_verdict: str | None = None) -> None:
        self.diff, self.rationale = diff, rationale
        if retest_verdict is not None:
            self.retest_verdict = retest_verdict


DIFF = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@\n-q(x)\n+q_safe(x)\n"


class FakeBlue:
    """A BlueEngine with LiveBlueEngine's real signature, ``last_proposal``, ``meter`` and
    ``source_dir``. Records every call; never touches a model."""

    def __init__(self, source_dir, *, diff: str = DIFF, fail: str | None = None,
                 block: bool = False, retest_verdict: str | None = None,
                 cap: float | None = None) -> None:
        self.source_dir = source_dir
        self.diff = diff
        self.fail = fail
        self.block = block
        self.retest_verdict = retest_verdict
        self.meter = _Meter(cap)
        self.calls: list[tuple[Target, Finding]] = []
        self.caps_seen: list[float | None] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.last_proposal: _Proposal | None = None

    def remediate(self, target: Target, finding: Finding) -> AttackTrace:
        self.calls.append((target, finding))
        self.caps_seen.append(self.meter.cap_usd)
        self.started.set()
        if self.block:
            self.release.wait(10)
        if self.fail:
            raise RuntimeError(self.fail)
        self.meter.spent_usd += 0.01
        self.meter.tokens_in += 120
        self.meter.tokens_out += 30
        self.last_proposal = _Proposal(self.diff, "parameterised the query", self.retest_verdict)
        objective = Objective(vuln_classes=(finding.vuln_class,), max_steps=1)
        step = Step(index=1, thought="parameterised the query", action="propose_patch",
                    observation=self.diff)
        return AttackTrace(target=target, objective=objective, steps=[step], findings=[finding])


@pytest.fixture
def make_client() -> Iterator[Callable[..., tuple[TestClient, Orchestrator]]]:
    opened: list[TestClient] = []
    engines: list[FakeRed] = []

    def _make(engine: FakeRed | None = None, *, heartbeat_s: float = 10.0,
              blue: FakeBlue | None = None):
        broadcaster = EventBroadcaster()
        runner = ScenarioRunner(broadcaster, None, 100_000.0)
        fake = engine or FakeRed()
        engines.append(fake)
        if blue is not None:
            engines.append(blue)
        orch = Orchestrator(broadcaster=broadcaster, runner=runner, red_engine=fake,
                            blue_engine=blue or OfflineBlueEngine())
        orch.live._heartbeat_s = heartbeat_s
        client = TestClient(create_app(orch), base_url="http://localhost")
        client.__enter__()
        opened.append(client)
        return client, orch

    yield _make
    for fake in engines:
        fake.release.set()
    for client in opened:
        client.__exit__(None, None, None)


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
    raise AssertionError(f"event not seen in {limit} events: {[e['type'] for e in seen]}")


def _is_done(event: dict) -> bool:
    return event["type"] == "run_state" and event["state"] == "done"


# -- health ------------------------------------------------------------------


def test_health_reports_live_flags_and_allowed_hosts(make_client, monkeypatch) -> None:
    client, _ = make_client()
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["llm_chat"] is False  # fields the UI requires
    assert body["live_red"] is False and body["live_blue"] is False
    assert "ARES_RED_LIVE=1" in body["live_red_blocker"]
    assert "127.0.0.1" in body["allowed_hosts"] and "localhost" in body["allowed_hosts"]
    assert body["live_active"] is False and body["live_blue_handoff"] is False

    monkeypatch.setenv("ARES_RED_LIVE", "1")
    monkeypatch.setenv("ARES_BLUE_LIVE", "1")
    monkeypatch.setenv("ARES_TARGET_ALLOWLIST", "localhost,10.9.0.0/24")
    body = client.get("/api/health").json()
    assert body["live_red"] is True and body["live_red_blocker"] is None
    assert body["live_blue"] is True
    assert body["allowed_hosts"] == ["localhost", "10.9.0.0/24"]
    assert body["live_red_cap_usd"] == 1.0


def test_allowed_hosts_does_not_duplicate_bare_ips() -> None:
    assert allowed_hosts().count("127.0.0.1") == 1
    assert "127.0.0.1/32" not in allowed_hosts()


# -- refusals: nothing starts ------------------------------------------------


def test_disabled_returns_409_and_runs_nothing(make_client) -> None:
    client, orch = make_client()
    res = _start(client)
    assert res.status_code == 409
    assert res.json()["code"] == "live_disabled" and "ARES_RED_LIVE=1" in res.json()["error"]
    assert orch.red_engine.runs == [] and orch.live.active is False
    assert client.get("/api/health").json()["live_active"] is False


def test_out_of_scope_target_refused_before_anything_starts(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    for target in ("http://evil.example.com", "https://10.0.0.5:8080", "8.8.8.8"):
        res = _start(client, target=target)
        assert res.status_code == 403, target
        assert res.json()["code"] == "out_of_scope"
        assert "allowlist" in res.json()["error"]
    assert orch.red_engine.runs == []
    assert orch.live.session_events() is None  # no session was opened


def test_scope_is_checked_even_when_live_is_disabled(make_client) -> None:
    client, _ = make_client()
    assert _start(client, target="http://evil.example.com").status_code == 403


@pytest.mark.parametrize("target", [
    "http://evil.example.com\\@127.0.0.1",   # backslash: parser differential
    "http://127.0.0.1@evil.example.com",     # userinfo: the host is evil.example.com
    "http://127.0.0.1:8099 http://evil.example.com",  # whitespace
    "http://127.0.0.1:99999",                # invalid port
    "ftp://127.0.0.1",                       # wrong scheme
    "",                                      # nothing
])
def test_malformed_targets_are_rejected_not_guessed(make_client, monkeypatch, target) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    res = _start(client, target=target)
    assert res.status_code == 400 and res.json()["code"] == "bad_target"
    assert orch.red_engine.runs == []


def test_unsafe_local_is_refused_by_the_console(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    monkeypatch.setenv("ARES_RED_UNSAFE_LOCAL", "1")
    client, orch = make_client()
    res = _start(client)
    assert res.status_code == 409 and "ARES_RED_UNSAFE_LOCAL" in res.json()["error"]
    health = client.get("/api/health").json()
    assert health["live_red"] is False and "ARES_RED_UNSAFE_LOCAL" in health["live_red_blocker"]
    assert orch.red_engine.runs == []


def test_bad_parameters_are_400(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    assert _start(client, vuln_classes=["rce"]).json()["code"] == "bad_vuln_class"
    assert _start(client, max_steps=0).json()["code"] == "bad_max_steps"
    assert _start(client, max_steps=10_000).status_code == 400
    bad_mode = client.post("/api/run", json={"action": "start", "mode": "turbo"})
    assert bad_mode.status_code == 400 and bad_mode.json()["code"] == "bad_mode"
    bad_action = client.post("/api/run", json={"action": "restart", "mode": "live"})
    assert bad_action.status_code == 400 and bad_action.json()["code"] == "bad_action"
    assert orch.red_engine.runs == []


def test_sandbox_preflight_failure_is_a_409_and_releases_the_lock(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(preflight="the Red sandbox image 'ares-red-sandbox:latest' is not available")
    client, orch = make_client(fake)
    res = _start(client)
    assert res.status_code == 409 and res.json()["code"] == "sandbox_unavailable"
    assert "image" in res.json()["error"]
    assert fake.runs == [] and orch.live.active is False
    fake._preflight = None
    assert _start(client).status_code == 200  # the failed start did not wedge the lock
    _wait_idle(client)


def test_malformed_spend_cap_is_refused(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    for bad in ("abc", "0", "-1", "nan"):
        monkeypatch.setenv("ARES_MAX_SPEND_USD", bad)
        res = _start(client)
        assert res.status_code == 409 and res.json()["code"] == "bad_config", bad
    assert orch.red_engine.runs == []


def test_console_builds_the_engine_with_the_same_factory_as_the_cli(monkeypatch) -> None:
    """No injected engine: exactly ``build_red_engine()`` (as ``ares run-red --live``), and
    only after every gate passed."""
    import ares.app.engines as engines

    built = FakeRed()
    calls: list[int] = []

    def _factory() -> FakeRed:
        calls.append(1)
        return built

    monkeypatch.setattr(engines, "build_red_engine", _factory)
    broadcaster = EventBroadcaster()
    orch = Orchestrator(broadcaster=broadcaster, runner=ScenarioRunner(broadcaster, None, 1e5),
                        blue_engine=OfflineBlueEngine())  # no red_engine injected
    assert orch.red_engine_injected is False
    with TestClient(create_app(orch), base_url="http://localhost") as client:
        assert _start(client).status_code == 409  # disabled: factory not touched
        monkeypatch.setenv("ARES_RED_LIVE", "1")
        assert _start(client, target="http://evil.example.com").status_code == 403
        assert calls == []
        assert _start(client).status_code == 200
        _wait_idle(client)
    assert calls == [1] and len(built.runs) == 1


# -- a live run: contract + events ------------------------------------------


def test_start_response_and_event_stream_use_the_console_event_shapes(
    make_client, monkeypatch
) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert ws.receive_json()["type"] == "log"  # "Connected ..." snapshot
        assert ws.receive_json()["type"] == "run_state"
        res = _start(client, vuln_classes=["sqli"], max_steps=7)
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True and body["mode"] == "live" and body["running"] is True
        assert body["target"] == TARGET and body["host"] == "127.0.0.1"
        assert body["vuln_classes"] == ["sqli"] and body["max_steps"] == 7
        assert body["price_cap_usd"] == 1.0 and body["blue_handoff"] is False
        assert body["run_id"].startswith("live-")
        stream = _read_until(ws, _is_done)
        stream += _read_until(ws, lambda e: e["type"] == "log" and "complete" in e["text"])

    kinds = [e["type"] for e in stream]
    assert set(kinds) <= set(events.EVENT_TYPES)
    first = stream[0]  # the session opens with a run_state that names the engagement
    assert first["type"] == "run_state" and first["state"] == "idle"
    assert first["target"] == TARGET and first["engagement"].startswith("Live Red run")
    allow = next(e for e in stream if e["type"] == "scope_decision")
    assert allow["decision"] == "allow" and allow["target"] == TARGET and allow["agent"] == "red"
    running = next(e for e in stream if e["type"] == "run_state" and e["state"] == "running")
    assert running["target"] == TARGET and running["model"] == "gpt-5"
    step = next(e for e in stream if e["type"] == "step")
    assert {"agent", "index", "thought", "action", "observation"} <= set(step)
    assert step["agent"] == "red" and step["action"].startswith("exploit_sqli")
    findings = [e for e in stream if e["type"] == "finding"]
    assert [f["verdict"] for f in findings] == ["confirmed", "needs_validation"]
    assert findings[0]["poc"]["observed_side_effect"] == "DUMPED: 3 rows"
    loop = next(e for e in stream if e["type"] == "loop_state")
    assert loop == {**loop, "finding_id": "R-001", "phase": "exploit"}
    assert any(e["type"] == "usage" for e in stream)
    assert any(e["type"] == "agent_status" and e["status"] == "done" for e in stream)
    # the engine got the validated, scope-checked objective
    (target, objective), = orch.red_engine.runs
    assert target == Target(base_url=TARGET, host="127.0.0.1")
    assert objective.vuln_classes == (VulnClass.SQLI,) and objective.max_steps == 7
    assert _wait_idle(client)["live_state"] == "done"


def test_late_client_is_restored_from_the_recorded_session(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, _ = make_client()
    assert _start(client).status_code == 200
    assert _wait_idle(client)["live_state"] == "done"
    with client.websocket_connect("ws://localhost/ws") as ws:
        seen = _read_until(ws, lambda e: e["type"] == "log" and "complete" in e["text"])
    assert "live Red run" in seen[0]["text"]  # not the simulated-replay greeting
    assert [e["verdict"] for e in seen if e["type"] == "finding"] == [
        "confirmed", "needs_validation"]
    assert not any(e["type"] == "run_state" and e.get("engagement") == "Simulated Juice Shop"
                   for e in seen)


def test_the_offline_replay_takes_the_stream_back_after_a_live_run(
    make_client, monkeypatch
) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    assert _start(client).status_code == 200
    _wait_idle(client)
    assert orch.live.session_events() is not None
    assert client.post("/api/run", json={"action": "restart"}).status_code == 200
    assert orch.live.session_events() is None
    assert client.get("/api/health").json()["live_state"] == "idle"
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert "simulated replay" in ws.receive_json()["text"]


def test_objective_text_infers_vuln_classes(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    client, orch = make_client()
    res = _start(client, objective="Look for IDOR and server-side request forgery")
    assert res.json()["vuln_classes"] == ["ssrf", "idor"]
    _wait_idle(client)
    assert set(orch.red_engine.runs[0][1].vuln_classes) == {VulnClass.SSRF, VulnClass.IDOR}


def test_engine_failure_is_streamed_and_frees_the_lock(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(fail="docker exploded")
    client, _ = make_client(fake)
    assert _start(client).status_code == 200
    assert _wait_idle(client)["live_state"] == "error"
    with client.websocket_connect("ws://localhost/ws") as ws:
        seen = _read_until(ws, lambda e: e["type"] == "run_state" and e["state"] == "idle"
                           and e.get("engagement") is None)
    assert any(e["type"] == "log" and e["level"] == "error" and "docker exploded" in e["text"]
               for e in seen)
    fake.fail = None
    assert _start(client).status_code == 200  # a new run may start after a failure
    _wait_idle(client)


def test_heartbeat_tells_the_console_the_agent_is_still_working(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(block=True)
    client, _ = make_client(fake, heartbeat_s=0.05)
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client).status_code == 200
        beat = _read_until(
            ws, lambda e: e["type"] == "agent_status" and "sandbox" in e.get("activity", ""))[-1]
        assert beat["agent"] == "red" and beat["status"] == "tool"
    fake.release.set()
    _wait_idle(client)


# -- one run at a time, and stop ---------------------------------------------


def test_only_one_live_run_at_a_time(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(block=True)
    client, _ = make_client(fake)
    assert _start(client).status_code == 200
    assert fake.started.wait(5)

    second = _start(client)
    assert second.status_code == 409 and second.json()["code"] == "run_active"
    assert len(fake.runs) == 1
    health = client.get("/api/health").json()
    assert health["live_active"] is True and health["live_state"] == "running"
    # the replay cannot be driven (or paused) under a live run, over the API or chat
    for action in ("start", "restart", "replay", "pause"):
        res = client.post("/api/run", json={"action": action})
        assert res.status_code == 409 and res.json()["code"] == "run_active", action
    assert "live Red run is in progress" in client.post(
        "/api/chat", json={"message": "run"}).json()["reply"]

    fake.release.set()
    assert _wait_idle(client)["live_state"] == "done"
    assert _start(client).status_code == 200  # the lock is released once it finishes
    _wait_idle(client)


def test_stop_aborts_the_run_kills_the_sandbox_and_frees_the_lock(
    make_client, monkeypatch
) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(block=True)
    client, _ = make_client(fake)
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client).status_code == 200
        assert fake.started.wait(5)
        res = client.post("/api/run", json={"action": "stop"})
        assert res.status_code == 200
        assert res.json()["ok"] is True and res.json()["running"] is False
        assert res.json()["state"] == "aborted"
        seen = _read_until(ws, lambda e: e["type"] == "run_state" and e["state"] == "idle"
                           and e.get("engagement") is None)
    assert fake.aborted is True  # the engine was asked to kill its container
    assert any(e["type"] == "log" and e["level"] == "warn" and "aborted" in e["text"]
               for e in seen)
    assert not any(e["type"] in ("finding", "step") for e in seen)  # results discarded
    health = _wait_idle(client)
    assert health["live_active"] is False and health["live_state"] == "aborted"
    # a new run can start; Stop with nothing running is a 409
    fake.release.clear()
    fake.block = False
    assert _start(client).status_code == 200
    _wait_idle(client)
    nothing = client.post("/api/run", json={"action": "abort"})
    assert nothing.status_code == 409 and nothing.json()["code"] == "no_live_run"
    live_stop = client.post("/api/run", json={"action": "stop", "mode": "live"})
    assert live_stop.status_code == 409 and live_stop.json()["code"] == "no_live_run"


def test_abort_action_works_like_stop(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(block=True)
    client, _ = make_client(fake)
    assert _start(client).status_code == 200
    assert fake.started.wait(5)
    assert client.post("/api/run", json={"action": "abort"}).json()["state"] == "aborted"
    assert _wait_idle(client)["live_state"] == "aborted"


def test_stop_without_a_live_run_still_pauses_the_replay(make_client) -> None:
    client, _ = make_client()
    res = client.post("/api/run", json={"action": "stop"})
    assert res.status_code == 200 and res.json() == {"ok": True, "action": "stop", "running": False}


def test_server_shutdown_aborts_a_running_live_run(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(block=True)
    client, _ = make_client(fake)
    assert _start(client).status_code == 200
    assert fake.started.wait(5)
    client.__exit__(None, None, None)  # runs the app's shutdown
    assert fake.aborted is True
    client.__enter__()  # make_client's teardown exits it once more


# -- spend cap ----------------------------------------------------------------


def test_spend_cap_reaches_the_engine_and_is_restored(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "0.25")
    client, orch = make_client()
    res = _start(client)
    assert res.json()["price_cap_usd"] == 0.25
    _wait_idle(client)
    assert orch.red_engine.cap_seen == "0.25"  # CAI_PRICE_LIMIT is derived from this
    assert "ARES_RED_PRICE_CAP" not in os.environ  # restored after the run


def test_spend_cap_is_the_lower_of_the_two_and_defaults_to_one_dollar(monkeypatch) -> None:
    assert spend_cap_usd() == 1.0
    monkeypatch.setenv("ARES_RED_PRICE_CAP", "0.50")
    assert spend_cap_usd() == 0.5
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "2")
    assert spend_cap_usd() == 0.5
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "0.1")
    assert spend_cap_usd() == 0.1
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "inf")
    with pytest.raises(LiveRunError):
        spend_cap_usd()


# -- Incremental step streaming ------------------------------------------------


def _step(i: int, observation: str = "ok") -> Step:
    return Step(index=i, thought=f"thought {i}", action=f"tool_{i}()", observation=observation)


def test_steps_stream_as_they_complete_and_are_deduplicated_against_the_final_trace(
    make_client, monkeypatch
) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    fake = FakeRed(progress=[_step(0), _step(1)], steps=[_step(0), _step(1), _step(2)])
    client, _ = make_client(fake)
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client).status_code == 200
        stream = _read_until(ws, _is_done)
    steps = [e for e in stream if e["type"] == "step"]
    assert [e["index"] for e in steps] == [0, 1, 2]  # each exactly once, in order
    assert all(e["agent"] == "red" for e in steps)
    kinds = [e["type"] for e in stream]
    assert kinds.index("finding") > max(i for i, k in enumerate(kinds) if k == "step")
    # findings come from the final trace, which is authoritative
    assert [e["verdict"] for e in stream if e["type"] == "finding"] == [
        "confirmed", "needs_validation"]


def test_large_step_output_is_truncated_on_the_wire(make_client, monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    big = Step(index=0, thought="t" * 9000, action="a" * 9000, observation="x" * 500_000)
    client, _ = make_client(FakeRed(progress=[big], steps=[big]))
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client).status_code == 200
        stream = _read_until(ws, _is_done)
    (event,) = [e for e in stream if e["type"] == "step"]
    assert len(event["observation"]) < 4100 and "[truncated" in event["observation"]
    assert len(event["thought"]) < 1600 and len(event["action"]) < 1600
    assert event["observation"].startswith("x" * 4000)  # data passed through, never rewritten


def test_heartbeat_is_sent_only_when_no_step_arrived_in_the_window(make_client) -> None:
    import asyncio

    _, orch = make_client(heartbeat_s=0.1)
    q = orch.broadcaster.subscribe()

    async def go() -> tuple[int, int]:
        task = asyncio.create_task(orch.live._heartbeat())
        try:
            for _ in range(8):  # a step "arrives" every 40 ms for 320 ms: no heartbeat
                orch.last_step_at = time.monotonic()
                await asyncio.sleep(0.04)
            quiet = q.qsize()
            await asyncio.sleep(0.3)  # then silence: heartbeats resume
            return quiet, q.qsize()
        finally:
            task.cancel()

    quiet, later = asyncio.run(go())
    assert quiet == 0 and later >= 1


# -- Red -> Blue handoff --------------------------------------------------------


@pytest.fixture
def blue_src(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    monkeypatch.setenv("ARES_BLUE_LIVE", "1")
    monkeypatch.setenv("ARES_BLUE_SOURCE_DIR", str(src))
    return src


def _all_events(client: TestClient) -> list[dict]:
    with client.websocket_connect("ws://localhost/ws") as ws:
        return _read_until(ws, lambda e: e["type"] == "log" and "complete" in e["text"])


def test_a_confirmed_finding_is_handed_to_blue_and_blue_events_stream(
    make_client, blue_src
) -> None:
    blue = FakeBlue(blue_src)
    client, orch = make_client(blue=blue)
    health = client.get("/api/health").json()
    assert health["live_blue"] is True and health["live_blue_handoff"] is True
    assert health["live_blue_blocker"] is None
    res = _start(client)
    assert res.json()["blue_handoff"] is True and res.json()["live_blue"] is True
    _wait_idle(client)
    seen = _all_events(client)

    # one remediation, for the CONFIRMED finding only, with remediate's real signature
    ((target, finding),) = blue.calls
    assert target == Target(base_url=TARGET, host="127.0.0.1")
    assert finding.id == "R-001" and finding.verdict is Verdict.CONFIRMED
    kinds = [e["type"] for e in seen]
    assert set(kinds) <= set(events.EVENT_TYPES)
    to_blue = next(e for e in seen if e["type"] == "handoff" and e["to"] == "blue")
    assert to_blue["from"] == "red" and "R-001" in to_blue["directive"]
    assert "exploit_sqli" not in to_blue["directive"]  # descriptive only: no PoC text
    assert "Do not attack" in to_blue["directive"]
    assert any(e["type"] == "agent_status" and e["agent"] == "blue" and e["status"] == "thinking"
               for e in seen)
    assert any(e["type"] == "run_state" and e["state"] == "patching" for e in seen)
    patch_loop = [e for e in seen if e["type"] == "loop_state" and e["phase"] == "patch"]
    assert [e["finding_id"] for e in patch_loop] == ["R-001"]
    diff_step = next(e for e in seen if e["type"] == "step" and e["agent"] == "blue")
    assert diff_step["action"] == "propose_patch"
    assert diff_step["observation"] == "DIFF:" + DIFF  # the console's DIFF: step form
    back = next(e for e in seen if e["type"] == "handoff" and e["from"] == "blue")
    assert back["to"] == "orchestrator" and back["directive"] == "parameterised the query"
    assert any(e["type"] == "agent_status" and e["agent"] == "blue" and e["status"] == "done"
               for e in seen)
    # no re-test verdict in Blue's result: no retest phase is invented
    assert not any(e["type"] == "loop_state" and e["phase"] == "retest" for e in seen)
    # order: Red's loop_state exploit, then the handoff, the patch, and only then done
    order = [(e["type"], e.get("phase") or e.get("state")) for e in seen]
    assert order.index(("loop_state", "exploit")) < order.index(("loop_state", "patch"))
    assert order.index(("loop_state", "patch")) < order.index(("run_state", "done"))
    usage_event = next(e for e in seen if e["type"] == "usage")
    assert usage_event["tokens_in"] == 120 and usage_event["cost_usd"] == 0.01  # Blue's meter
    assert "1 patch(es) drafted by Blue (not applied or re-tested)" in seen[-1]["text"]
    assert orch.live.health()["live_blue_handoff"] is True


def test_a_retest_phase_appears_only_when_blues_result_has_a_retest_verdict(
    make_client, blue_src
) -> None:
    client, _ = make_client(blue=FakeBlue(blue_src, retest_verdict="Red re-test: blocked"))
    assert _start(client).status_code == 200
    _wait_idle(client)
    seen = _all_events(client)
    retest = [e for e in seen if e["type"] == "loop_state" and e["phase"] == "retest"]
    assert [(e["finding_id"], e["note"]) for e in retest] == [("R-001", "Red re-test: blocked")]
    kinds = [(e["type"], e.get("phase")) for e in seen]
    assert kinds.index(("loop_state", "patch")) < kinds.index(("loop_state", "retest"))


def test_blue_is_not_called_without_a_confirmed_finding(make_client, blue_src) -> None:
    only_unconfirmed = [Finding(
        id="R-009", title="Possible issue", vuln_class=VulnClass.OTHER, target=TARGET,
        verdict=Verdict.NEEDS_VALIDATION)]
    blue = FakeBlue(blue_src)
    client, _ = make_client(FakeRed(findings=only_unconfirmed), blue=blue)
    assert _start(client).status_code == 200
    _wait_idle(client)
    assert blue.calls == []
    assert not any(e["type"] == "handoff" for e in _all_events(client))


def test_one_remediation_per_confirmed_finding(make_client, blue_src) -> None:
    def confirmed(i: int) -> Finding:
        return Finding(
            id=f"R-00{i}", title="SQLi", vuln_class=VulnClass.SQLI, target=TARGET,
            verdict=Verdict.CONFIRMED,
            poc=ProofOfConcept(reproduction_vector="v", observed_side_effect="e", tool="t"))

    blue = FakeBlue(blue_src)
    client, _ = make_client(FakeRed(findings=[confirmed(1), confirmed(2)]), blue=blue)
    assert _start(client).status_code == 200
    _wait_idle(client)
    assert [f.id for _, f in blue.calls] == ["R-001", "R-002"]  # at most once each, no loop


def test_blue_does_not_run_unless_the_flag_is_set(make_client, blue_src, monkeypatch) -> None:
    monkeypatch.delenv("ARES_BLUE_LIVE")
    blue = FakeBlue(blue_src)
    client, _ = make_client(blue=blue)
    health = client.get("/api/health").json()
    assert health["live_blue"] is False and health["live_blue_handoff"] is False
    assert "ARES_BLUE_LIVE" in health["live_blue_blocker"]
    assert _start(client).json()["blue_handoff"] is False
    _wait_idle(client)
    assert blue.calls == []


def test_missing_blue_source_dir_warns_and_skips(make_client, blue_src, monkeypatch) -> None:
    monkeypatch.delenv("ARES_BLUE_SOURCE_DIR")
    blue = FakeBlue(None)  # an engine with nothing to patch and no env fallback
    client, _ = make_client(blue=blue)
    health = client.get("/api/health").json()
    assert health["live_blue"] is True and health["live_blue_handoff"] is False
    assert "ARES_BLUE_SOURCE_DIR" in health["live_blue_blocker"]
    res = _start(client)
    assert res.status_code == 200 and res.json()["blue_handoff"] is False
    _wait_idle(client)
    seen = _all_events(client)
    warn = next(e for e in seen if e["type"] == "log" and e["level"] == "warn"
                and "Blue will not run" in e["text"])
    assert "ARES_BLUE_SOURCE_DIR" in warn["text"]
    assert blue.calls == []
    assert any(e["type"] == "finding" for e in seen)  # Red's results are unaffected
    assert not any(e["type"] == "handoff" for e in seen)


def test_blue_source_dir_that_does_not_exist_warns_and_skips(
    make_client, blue_src, tmp_path
) -> None:
    blue = FakeBlue(tmp_path / "gone")
    client, _ = make_client(blue=blue)
    assert "not found" in client.get("/api/health").json()["live_blue_blocker"]
    assert _start(client).json()["blue_handoff"] is False
    _wait_idle(client)
    assert blue.calls == []


def test_source_that_disappears_mid_run_is_re_checked_at_handoff(make_client, blue_src) -> None:
    import shutil

    blue = FakeBlue(blue_src)
    fake = FakeRed(block=True)
    client, _ = make_client(fake, blue=blue)
    assert _start(client).json()["blue_handoff"] is True
    assert fake.started.wait(5)
    shutil.rmtree(blue_src)
    fake.release.set()
    _wait_idle(client)
    seen = _all_events(client)
    assert any(e["type"] == "log" and e["level"] == "warn" and "handoff skipped" in e["text"]
               for e in seen)
    assert blue.calls == [] and any(e["type"] == "finding" for e in seen)


def test_a_failing_blue_does_not_lose_reds_results(make_client, blue_src) -> None:
    client, _ = make_client(blue=FakeBlue(blue_src, fail="model unavailable"))
    assert _start(client).status_code == 200
    assert _wait_idle(client)["live_state"] == "done"
    seen = _all_events(client)
    assert any(e["type"] == "log" and e["level"] == "error" and "model unavailable" in e["text"]
               for e in seen)
    assert [e["verdict"] for e in seen if e["type"] == "finding"] == [
        "confirmed", "needs_validation"]
    assert any(e["type"] == "run_state" and e["state"] == "done" for e in seen)
    assert "0 patch(es) drafted by Blue (not applied or re-tested)" in seen[-1]["text"]


def test_an_empty_patch_is_reported_as_no_patch(make_client, blue_src) -> None:
    client, _ = make_client(blue=FakeBlue(blue_src, diff=""))
    assert _start(client).status_code == 200
    _wait_idle(client)
    seen = _all_events(client)
    assert any(e["type"] == "log" and e["level"] == "warn" and "no patch" in e["text"]
               for e in seen)
    assert next(e for e in seen if e["type"] == "handoff" and e["from"] == "blue")[
        "reason"] == "no patch"


def test_red_and_blue_share_one_spend_cap(make_client, blue_src, monkeypatch) -> None:
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "1.0")
    blue = FakeBlue(blue_src, cap=1.0)
    fake = FakeRed()
    client, _ = make_client(fake, blue=blue)
    health = client.get("/api/health").json()
    assert health["live_red_cap_usd"] == 0.5 and health["live_blue_cap_usd"] == 0.5
    body = _start(client).json()
    assert body["price_cap_usd"] == 0.5 and body["blue_cap_usd"] == 0.5
    assert body["price_cap_usd"] + body["blue_cap_usd"] <= 1.0
    _wait_idle(client)
    assert fake.cap_seen == "0.5"  # Red's container cap
    assert blue.caps_seen == [0.5]  # Blue's meter cap during the run: spent (0) + 0.5

    # the next run's cap is derived from the configured one again, not the lowered one
    assert _start(client).status_code == 200
    _wait_idle(client)
    assert blue.caps_seen[1] == pytest.approx(0.51)  # spent so far 0.01 + 0.5


def test_unused_red_headroom_goes_to_blue_but_never_past_the_total(
    make_client, blue_src, monkeypatch
) -> None:
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "1.0")
    monkeypatch.setenv("ARES_RED_PRICE_CAP", "0.1")
    client, _ = make_client(blue=FakeBlue(blue_src))
    body = _start(client).json()
    assert body["price_cap_usd"] == 0.1 and body["blue_cap_usd"] == pytest.approx(0.9)
    _wait_idle(client)


def test_without_a_total_cap_blue_keeps_its_own(make_client, blue_src) -> None:
    blue = FakeBlue(blue_src, cap=0.3)
    client, _ = make_client(blue=blue)
    body = _start(client).json()
    assert body["price_cap_usd"] == 1.0 and body["blue_cap_usd"] is None
    _wait_idle(client)
    assert blue.caps_seen == [0.3]


def test_stop_during_blue_stops_further_blue_model_calls(make_client, blue_src) -> None:
    blue = FakeBlue(blue_src, block=True, cap=1.0)
    client, _ = make_client(blue=blue)
    with client.websocket_connect("ws://localhost/ws") as ws:
        assert _start(client).status_code == 200
        assert blue.started.wait(5)
        res = client.post("/api/run", json={"action": "stop"})
        assert res.status_code == 200 and res.json()["state"] == "aborted"
        seen = _read_until(ws, lambda e: e["type"] == "run_state" and e["state"] == "idle"
                           and e.get("engagement") is None)
    assert blue.meter.cap_usd == 0.0  # the next model call refuses (spent >= cap)
    assert any(e["type"] == "log" and "aborted" in e["text"] for e in seen)
    blue.release.set()
    assert _wait_idle(client)["live_state"] == "aborted"


def test_misconfigured_live_blue_does_not_stop_the_console_from_starting(monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LIVE", "1")
    monkeypatch.setenv("ARES_BLUE_LIVE", "1")
    monkeypatch.delenv("ARES_BLUE_SOURCE_DIR", raising=False)
    broadcaster = EventBroadcaster()
    orch = Orchestrator(broadcaster=broadcaster, runner=ScenarioRunner(broadcaster, None, 1e5),
                        red_engine=FakeRed())  # default Blue engine: ARES_BLUE_SOURCE_DIR unset
    assert isinstance(orch.blue_engine, OfflineBlueEngine)
    with TestClient(create_app(orch), base_url="http://localhost") as client:
        health = client.get("/api/health").json()
        assert health["live_blue"] is True and health["live_blue_handoff"] is False
        assert "misconfigured" in health["live_blue_blocker"]
        assert "ARES_BLUE_SOURCE_DIR" in health["live_blue_blocker"]
        res = _start(client)
        assert res.status_code == 200 and res.json()["blue_handoff"] is False
        _wait_idle(client)


def test_the_real_live_blue_engine_is_driven_through_the_handoff(make_client, blue_src) -> None:
    """LiveBlueEngine on its real ``remediate`` signature, with a scripted FakeLLM (no model)."""
    from ares.blue.engine import LiveBlueEngine
    from ares.blue.loop import FakeLLM, LLMReply, tool_call

    (blue_src / "app.py").write_text("def search(q):\n    return query(q)\n")
    fix = LLMReply(tool_calls=[tool_call("edit", {
        "path": "app.py", "old": "    return query(q)\n", "new": "    return query_safe(q)\n"})])
    submit = LLMReply(tool_calls=[tool_call("submit", {
        "final_report": "parameterised the search query", "finding_verdict": "fixed",
        "flagged_instructions": [], "emitted_tests": []})])
    engine = LiveBlueEngine(
        source_dir=blue_src, model_name="fake/scripted", arm="ares-blue-single",
        max_spend_usd=0.5, llm_factory=lambda: FakeLLM([fix, submit]))
    client, orch = make_client(FakeRed())
    orch.blue_engine = engine
    assert client.get("/api/health").json()["live_blue_handoff"] is True
    assert _start(client).json()["blue_handoff"] is True
    _wait_idle(client)
    seen = _all_events(client)
    patch = next(e for e in seen if e["type"] == "step" and e["agent"] == "blue")
    assert patch["observation"].startswith("DIFF:diff --git")
    assert "query_safe" in patch["observation"]
    back = next(e for e in seen if e["type"] == "handoff" and e["from"] == "blue")
    assert "parameterised the search query" in back["directive"]
    assert (blue_src / "app.py").read_text() == "def search(q):\n    return query(q)\n"
    assert not any(e["type"] == "loop_state" and e["phase"] == "retest" for e in seen)


# -- pure helpers -------------------------------------------------------------


def test_normalize_target() -> None:
    assert normalize_target("127.0.0.1:8099") == "http://127.0.0.1:8099"
    assert normalize_target(" http://localhost:3000/ ") == "http://localhost:3000"
    assert normalize_target("http://[::1]:8080/app?x=1#f") == "http://[::1]:8080/app"
    with pytest.raises(LiveRunError):
        normalize_target(None)


def test_parse_vuln_classes() -> None:
    assert parse_vuln_classes(None, None) == (VulnClass.SQLI,)  # the CLI default
    assert parse_vuln_classes(["IDOR", "idor", "ssrf"], None) == (VulnClass.IDOR, VulnClass.SSRF)
    assert parse_vuln_classes(None, "find SQL injection") == (VulnClass.SQLI,)
    with pytest.raises(LiveRunError):
        parse_vuln_classes(["nope"], None)


def test_broadcaster_records_only_while_asked() -> None:
    import asyncio

    bc = EventBroadcaster()
    sink: list[dict] = []

    async def go() -> None:
        await bc.broadcast(events.log("info", "before"))
        bc.record_to(sink)
        await bc.broadcast(events.log("info", "during"))
        bc.record_to(None)
        await bc.broadcast(events.log("info", "after"))

    asyncio.run(go())
    assert [e["text"] for e in sink] == ["during"]
