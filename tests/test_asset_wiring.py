"""Exercise the recorder's asset registration and fact provenance offline.

Unit-level, no network: drive _GraphRecorder directly over a temp SQLite store.
"""

from ares.red.graph.store import Store
from ares.red.graph.types import NodeKind
from ares.red.sdk_engine import _GraphRecorder


def _seed(store: Store, task: str) -> int:
    store.add_node(task, NodeKind.GOAL, state="open", label="prove IDOR")
    return store.add_node(task, NodeKind.FACT, state="origin", label="seed")


def test_stdout_cannot_mark_a_url_reference_tested(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")

        rec.record_probe(
            "fixture text mentioning https://example.invalid/item",
            "[exit 0] HTTP/1.1 200 OK\nLocal fixture text only",
        )

        row = store._conn.execute(
            "SELECT id, attributes FROM assets WHERE type='endpoint' AND url=?",
            ("https://example.invalid/item",),
        ).fetchone()
        assert row is not None
        assert '"status"' not in row["attributes"]
        assert store.nodes_for_asset(row["id"]) == []

        cov = store.coverage("r1")
        assert cov["by_type"]["endpoint"] == {"mentioned": 1, "reached": 0, "effect_verified": 0}


def test_recorded_exchange_anchors_the_endpoint(tmp_path) -> None:
    # ADR-0018 Tier 2: a recorded HTTP exchange anchors its endpoint (reached), unlike a mention.
    from ares.red.http_tool import Exchange

    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")
        assert rec.authorize_probe("GET http://127.0.0.1:3000/rest/basket/1 as bob")
        rec.conclude_exchange(
            Exchange(
                method="GET",
                url="http://127.0.0.1:3000/rest/basket/1",
                status=200,
                reason="OK",
                body='{"id":1}',
                ok=True,
            )
        )

        assert store.coverage("r1")["by_type"]["endpoint"] == {
            "mentioned": 1,
            "reached": 1,
            "effect_verified": 0,
        }
        row = store._conn.execute(
            "SELECT id FROM assets WHERE type='endpoint' AND url=?",
            ("http://127.0.0.1:3000/rest/basket/1",),
        ).fetchone()
        anchored = store.nodes_for_asset(row["id"])
        assert anchored and anchored[0]["kind"] == NodeKind.FACT.value


def test_refused_probe_registers_no_asset(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")

        rec.record_probe(
            "curl http://evil.example.com/x",
            "REFUSED (out of scope): host 'evil.example.com' not on the allowlist",
        )

        assert store._conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
        assert store.coverage("r1") == {
            "mentioned": 0,
            "reached": 0,
            "effect_verified": 0,
            "by_type": {},
        }
        assert store.nodes_by_kind("r1", NodeKind.INTENT)[0]["state"] == "blocked"


def test_asset_failure_does_not_break_fact_recording(tmp_path) -> None:
    # Even if nothing parses into an asset, the probe's fact is still recorded (DP3).
    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "")  # no target fallback, no URL in command
        rec.record_probe("whoami", "[exit 0] root")

        facts = store.nodes_by_kind("r1", NodeKind.FACT)
        assert any("root" in (f["evidence"] or "") for f in facts)
        assert store._conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0


def test_authorize_precedes_the_observation_record(tmp_path) -> None:
    # #2a: the intent is authorized (running) BEFORE any fact is recorded for its result.
    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")

        assert rec.authorize_probe("curl http://127.0.0.1:3000/x") is True
        intents = store.nodes_by_kind("r1", NodeKind.INTENT)
        assert intents and intents[-1]["state"] == "running"
        before = len(store.nodes_by_kind("r1", NodeKind.FACT))

        rec.conclude_probe("curl http://127.0.0.1:3000/x", "[exit 0] ok")
        assert len(store.nodes_by_kind("r1", NodeKind.FACT)) == before + 1


def test_ungrounded_probe_is_not_authorized(tmp_path) -> None:
    # #2a: an intent anchored only on an inferred fact cannot be authorized to run.
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        inferred = store.record_fact("r1", confidence="inferred", evidence="a guess")
        rec = _GraphRecorder(store, "r1", inferred, "http://127.0.0.1:3000")

        assert rec.authorize_probe("curl http://127.0.0.1:3000/x") is False
        intents = store.nodes_by_kind("r1", NodeKind.INTENT)
        assert all(i["state"] != "running" for i in intents)  # nothing was authorized to run


def test_refused_and_failed_probes_are_inferred_not_observed(tmp_path) -> None:
    # #3a: a refusal or a non-zero exit is kept for audit as `inferred`, excluded from the
    # verified digest, and registers no asset/coverage (no contact was established).
    from ares.red.graph.digest import build_digest

    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")
        rec.record_probe(
            "curl http://127.0.0.1:3000/down", "[exit 7] Failed to connect: connection refused"
        )

        failed = [
            f
            for f in store.nodes_by_kind("r1", NodeKind.FACT)
            if "connection refused" in (f["evidence"] or "")
        ]
        assert failed and failed[0]["confidence"] == "inferred"
        assert "connection refused" not in build_digest(store, "r1")
        assert store.coverage("r1")["mentioned"] == 0
        assert store.nodes_by_kind("r1", NodeKind.INTENT)[0]["state"] == "stopped"


def test_credentials_are_redacted_in_graph_text_and_asset_metadata(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")
        url = "https://fixture-user:fixture-pass@example.invalid/item?key=fixture-query"
        rec.record_probe(f"fixture Bearer tok_alice_secret '{url}'", f"[exit 0] fixture {url}")

        text = " ".join(
            f"{n['label'] or ''} {n['evidence'] or ''}"
            for n in store.nodes_by_kind("r1", NodeKind.INTENT)
            + store.nodes_by_kind("r1", NodeKind.FACT)
        )
        for secret in ("tok_alice_secret", "fixture-user", "fixture-pass", "fixture-query"):
            assert secret not in text
        assert "Bearer ***" in text
        asset = store._conn.execute(
            "SELECT url, attributes FROM assets WHERE type='endpoint'"
        ).fetchone()
        assert asset["url"] == "https://example.invalid/item"
        assert "fixture-query" not in asset["attributes"]


def test_confirmed_finding_marks_endpoint_reached_and_effect_verified(tmp_path) -> None:
    # Gap 1: a confirmed finding whose endpoint had NO prior http_request exchange still records a
    # reached fact (the confirmer's own exchange), so effect_verified ⊆ reached holds.
    from ares.findings import (
        CrossIdentityAssertion,
        Finding,
        ProofOfConcept,
        ReplayIdentity,
        ReplayPlan,
        Verdict,
        VulnClass,
    )
    from ares.red.engine import Target

    with Store(tmp_path / "g.db") as store:
        origin = _seed(store, "r1")
        rec = _GraphRecorder(store, "r1", origin, "http://127.0.0.1:3000")
        plan = ReplayPlan(
            base_url="http://127.0.0.1:3000",
            identities=[
                ReplayIdentity(label="alice", header_value="Bearer a"),
                ReplayIdentity(label="bob", header_value="Bearer b"),
            ],
            assertion=CrossIdentityAssertion(
                object_path="/rest/basket/9", attacker="bob", victim="alice", compare_pointer="/d"
            ),
        )
        finding = Finding(
            id="F",
            title="IDOR",
            vuln_class=VulnClass.IDOR,
            target="http://127.0.0.1:3000",
            verdict=Verdict.CONFIRMED,
            poc=ProofOfConcept(
                reproduction_vector="x", observed_side_effect="y", tool="t", replay=plan
            ),
        )
        rec.record_finding(finding, Target(base_url="http://127.0.0.1:3000", host="127.0.0.1"))

        assert store.coverage("r1")["by_type"]["endpoint"] == {
            "mentioned": 1,
            "reached": 1,
            "effect_verified": 1,
        }
