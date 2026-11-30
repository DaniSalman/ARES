"""End-to-end audit (readiness §1): the live recorder earns anchors across the three evidence
tiers, and the store's tiered coverage equals the viewer's snapshot.

No network: the recorder is driven directly, the finding carries a stub confirmer verdict, and
the viewer reads the same SQLite file.
"""

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.graph_viewer.snapshot import read_snapshot
from ares.red.engine import Target
from ares.red.graph.store import Store
from ares.red.graph.types import AssetType, NodeKind
from ares.red.http_tool import Exchange
from ares.red.sdk_engine import _GraphRecorder

_TARGET = Target(base_url="http://127.0.0.1:3000", host="127.0.0.1")


def _confirmed_finding() -> Finding:
    ids = [
        ReplayIdentity(label="alice", header_value="Bearer a"),
        ReplayIdentity(label="bob", header_value="Bearer b"),
    ]
    plan = ReplayPlan(
        base_url="http://127.0.0.1:3000",
        identities=ids,
        assertion=CrossIdentityAssertion(
            object_path="/rest/basket/1", attacker="bob", victim="alice", compare_pointer="/data"
        ),
    )
    poc = ProofOfConcept(
        reproduction_vector="GET /rest/basket/1 as bob",
        observed_side_effect="bob sees alice's basket",
        tool="ares-red-sdk",
        replay=plan,
    )
    return Finding(
        id="F-RED-000",
        title="IDOR basket",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:3000",
        verdict=Verdict.CONFIRMED,
        poc=poc,
    )


def test_three_tier_audit_store_matches_viewer(tmp_path) -> None:
    path = tmp_path / "run.db"
    with Store(path) as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="prove IDOR")
        origin = store.add_node("r1", NodeKind.FACT, state="origin", label="seed")
        rec = _GraphRecorder(store, "r1", origin, _TARGET.base_url)

        # Tier 2 — a recorded exchange reaches an endpoint.
        assert rec.authorize_probe("GET http://127.0.0.1:3000/rest/basket/7 as bob")
        rec.conclude_exchange(
            Exchange("GET", "http://127.0.0.1:3000/rest/basket/7", 200, "OK", '{"id":7}', True)
        )

        # Tier 1 — a shell command only mentions a URL.
        rec.record_probe(
            "curl http://127.0.0.1:3000/rest/products", "[exit 0] HTTP/1.1 200 OK\n[...]"
        )

        # Refused — no asset, no anchor.
        rec.record_probe(
            "curl http://evil.example.com/x",
            "REFUSED (out of scope): host 'evil.example.com' not on the allowlist",
        )

        # Tier 3 — a confirmed finding anchors its endpoint (effect-verified).
        rec.record_finding(_confirmed_finding(), _TARGET)

        # A second run shares the basket/7 endpoint but reaches nothing of its own.
        store.add_node("r2", NodeKind.GOAL, state="open", label="other run")
        store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "http://127.0.0.1:3000/rest/basket/7", "method": "GET"},
            "r2",
        )

        cov = store.coverage("r1")
        # endpoints: basket/7 (reached), products (mentioned), basket/1 (effect-verified).
        assert cov["by_type"]["endpoint"] == {"mentioned": 3, "reached": 2, "effect_verified": 1}
        assert cov["mentioned"] == 5  # 3 endpoints + service + ip
        assert cov["reached"] == 2
        assert cov["effect_verified"] == 1
        assert (
            store._conn.execute("SELECT COUNT(*) FROM assets WHERE url LIKE '%evil%'").fetchone()[0]
            == 0
        )
        assert store.coverage("r2")["reached"] == 0  # shared asset, no contact of its own

        # The viewer's snapshot of r1 agrees with the store's coverage, tier for tier.
        r1_run = store._conn.execute(
            "SELECT MIN(id) FROM exploration_nodes WHERE task_id='r1'"
        ).fetchone()[0]
        snap = read_snapshot(path, r1_run)
        assert snap["status"] == "ready"
        mentioned_snap = len(snap["assets"])
        reached_snap = sum(1 for a in snap["assets"] if a["tier"] in ("reached", "effect_verified"))
        verified_snap = sum(1 for a in snap["assets"] if a["tier"] == "effect_verified")
        assert mentioned_snap == cov["mentioned"]
        assert reached_snap == cov["reached"]
        assert verified_snap == cov["effect_verified"]
