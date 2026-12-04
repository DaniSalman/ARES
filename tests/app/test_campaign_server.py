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
from ares.game.journal import Journal  # noqa: E402


def _session(tmp_path: Path, *, mode: str = "live") -> tuple[CampaignSession, Journal]:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    return CampaignSession(journal, mode=mode, poll_s=0.01), journal


def test_health_reports_the_campaign_mode(tmp_path: Path) -> None:
    session, _ = _session(tmp_path, mode="recorded")
    app = create_app(campaign_session=session)
    with TestClient(app) as client:
        body = client.get("/api/health").json()
        assert body["mode"] == "recorded"


def test_start_without_a_wired_driver_is_refused(tmp_path: Path) -> None:
    session, _ = _session(tmp_path)
    app = create_app(campaign_session=session)  # no campaign_run_fn
    with TestClient(app) as client:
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
    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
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
