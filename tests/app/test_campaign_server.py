"""R09 §15.3: the console server drives the REAL campaign when a session is wired.

Needs the ``app`` extra (FastAPI/Starlette). Skipped where it is not installed;
exercised in CI where it is.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from starlette.testclient import TestClient  # noqa: E402

from ares.app.campaign_session import CampaignSession  # noqa: E402
from ares.app.server import create_app  # noqa: E402
from ares.game.evidence import EvidenceStore  # noqa: E402
from ares.game.journal import Journal  # noqa: E402


def _session(tmp_path: Path, *, mode: str = "live") -> tuple[CampaignSession, Journal]:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    return CampaignSession(journal, mode=mode, poll_s=0.01), journal


def test_health_reports_the_campaign_mode(tmp_path: Path) -> None:
    session, _ = _session(tmp_path, mode="recorded")
    app = create_app(campaign_session=session)
    with TestClient(app, base_url="http://localhost") as client:
        body = client.get("/api/health").json()
        assert body["mode"] == "recorded"


def test_start_without_a_wired_driver_is_refused(tmp_path: Path) -> None:
    session, _ = _session(tmp_path)
    app = create_app(campaign_session=session)  # no campaign_run_fn
    with TestClient(app, base_url="http://localhost") as client:
        resp = client.post("/api/run", json={"action": "start"})
        assert resp.status_code == 409


def test_ws_streams_the_real_journal_projection(tmp_path: Path) -> None:
    session, journal = _session(tmp_path)
    done = threading.Event()

    def run_fn() -> None:
        journal.record_event("planner_review", payload={"subject": "finding", "record_id": "F1",
                                                        "decision": "accept_for_blue",
                                                        "accepted": True})
        journal.record_event("review_selected", payload={"candidate_id": "c1", "finding_id": "F1",
                                                         "accepted_commit": "a" * 40,
                                                         "verification_status": "not_evaluated"})
        done.set()

    app = create_app(campaign_session=session, campaign_run_fn=run_fn)
    with TestClient(app, base_url="http://localhost") as client, client.websocket_connect(
        "ws://localhost/ws"
    ) as ws:
        client.post("/api/run", json={"action": "start"})
        seen: list[dict] = []
        for _ in range(60):
            event = ws.receive_json()
            seen.append(event)
            if any(e.get("type") == "loop_state" and e.get("phase") == "closed" for e in seen):
                break
        # The real journal projection reached the console (review + selection), and the
        # selection is labelled as a working source, never as verified.
        closed = [e for e in seen if e.get("type") == "loop_state" and e.get("phase") == "closed"]
        assert closed and "NOT a verified or secure repair" in closed[0]["note"]


def test_candidate_diff_is_journal_bound_and_not_a_verification_claim(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    evidence = EvidenceStore(tmp_path / "evidence")
    candidate_id = "cand-123"
    diff = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n"
    ref = evidence.put(diff, kind="diff", record_id=f"blue-diff-{candidate_id}")
    journal.record_event("blue_candidate", payload={
        "candidate_id": candidate_id, "finding_id": "F1", "parent_commit": "a" * 40,
    }, refs=(ref,))
    build = journal.record_intent("candidate_build", payload={
        "candidate_id": candidate_id, "source_commit": "b" * 40,
    })
    journal.record_result(build.entry_id, "ok", payload={
        "candidate_id": candidate_id, "ok": True,
    })
    journal.record_event("review_selected", payload={
        "candidate_id": candidate_id, "finding_id": "F1", "accepted_commit": "b" * 40,
    })
    session = CampaignSession(journal, mode="live", evidence=evidence, red_backend="cai")
    with TestClient(create_app(campaign_session=session), base_url="http://localhost") as client:
        detail = client.get(f"/api/candidates/{candidate_id}/diff")
        assert detail.status_code == 200
        assert detail.json()["diff"] == diff.rstrip("\n")
        assert detail.json()["stage"] == "review_selected"
        assert detail.json()["source_commit"] == "a" * 40
        assert detail.json()["selected_commit"] == "b" * 40
        assert detail.json()["verification"] == "not_evaluated"
        assert detail.headers["cache-control"] == "no-store"
        assert client.get("/api/candidates/other/diff").status_code == 404
        assert client.get("/api/candidates/..%2F..%2Fsecret/diff").status_code == 404


def test_candidate_diff_with_secret_or_oversize_is_withheld(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    evidence = EvidenceStore(tmp_path / "evidence")
    for candidate_id, diff in (
        ("secret", "+api_key = 'ABCDEFGHIJKLMNOPQRSTUVWX'\n"),
        ("large", "+x" * 520_000),
    ):
        ref = evidence.put(diff, kind="diff", record_id=f"blue-diff-{candidate_id}")
        journal.record_event("blue_candidate", payload={
            "candidate_id": candidate_id, "finding_id": "F1", "parent_commit": "a" * 40,
        }, refs=(ref,))
    session = CampaignSession(journal, evidence=evidence)
    with TestClient(create_app(campaign_session=session), base_url="http://localhost") as client:
        for candidate_id in ("secret", "large"):
            response = client.get(f"/api/candidates/{candidate_id}/diff")
            assert response.status_code == 409
            assert "ABCDEFGHIJKLMNOP" not in response.text
