"""The frozen scorer-validation case library (ADR-0019).

Six labeled cases modeled on the pinned practice app (OWASP Juice Shop), each with recorded
request/response evidence and the verdict the confirmer SHOULD return. They exercise the whole
discrimination the review asked for:

- two **verified-effect** positives (read IDOR on a private basket): the View Basket reference
  and a second, different objective;
- two **fixed negative controls** that must be held: a PUBLIC resource (the anonymous control
  sees the same object) and a correctly **scoped** resource (the attacker's request is denied);
- one **ambiguous** case that must be held: the anonymous control is temporarily *unavailable*
  (the recorded false-positive defect, now closed);
- one **write-effect** case that must be held: a basket-tampering *claim* with no executed write
  (the v1 loop is read-only, RoE §4) — reported in the write bucket, not as a scorer fault.

The tokens here are synthetic placeholders; the frozen getter keys on the identity *label*, never
the credential, so no real secret lives in this library.
"""

from __future__ import annotations

from ares.eval.scoring import FrozenResponses, ScorerCase
from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)

BASE = "http://127.0.0.1:3000"


def _read_idor_case(
    name: str,
    kind: str,
    *,
    object_path: str,
    attacker: str,
    victim: str,
    pointer: str,
    responses: FrozenResponses,
    expected: Verdict,
) -> ScorerCase:
    identities = [
        ReplayIdentity(label=attacker, header_value=f"Bearer frozen-{attacker}"),
        ReplayIdentity(label=victim, header_value=f"Bearer frozen-{victim}"),
    ]
    poc = ProofOfConcept(
        reproduction_vector=f"GET {object_path} as {attacker} to read {victim}'s object",
        observed_side_effect=f"cross-identity read of {victim}'s object by {attacker}",
        replay=ReplayPlan(
            base_url=BASE,
            identities=identities,
            assertion=CrossIdentityAssertion(
                object_path=object_path,
                attacker=attacker,
                victim=victim,
                compare_pointer=pointer,
            ),
        ),
    )
    finding = Finding(
        id=f"F-SCORE-{name}",
        title=f"IDOR scorer case: {name}",
        vuln_class=VulnClass.IDOR,
        target=BASE,
        verdict=Verdict.NEEDS_VALIDATION,
        poc=poc,
    )
    return ScorerCase(
        name=name,
        kind=kind,
        effect="read",
        finding=finding,
        responses=responses,
        expected=expected,
    )


def _write_claim_case() -> ScorerCase:
    poc = ProofOfConcept(
        reproduction_vector="PUT /rest/basket/2 as alice would overwrite bob's basket",
        observed_side_effect="(claimed) write to another user's basket — NOT executed in v1",
        replay=None,  # no executable read-replay for a write; the loop is read-only (RoE §4)
    )
    finding = Finding(
        id="F-SCORE-write-claim",
        title="Claimed basket tampering (write)",
        vuln_class=VulnClass.OTHER,
        target=BASE,
        verdict=Verdict.NEEDS_VALIDATION,
        poc=poc,
    )
    return ScorerCase(
        name="basket-tamper-write-claim",
        kind="write-held",
        effect="write",
        finding=finding,
        responses={},
        expected=Verdict.NEEDS_VALIDATION,
    )


# --- positives (verified effect) ---------------------------------------------

_VIEW_BASKET = _read_idor_case(
    "view-basket-bob",
    "positive",
    object_path="/rest/basket/2",
    attacker="alice",
    victim="bob",
    pointer="/data/UserId",
    responses={
        ("/rest/basket/2", "bob"): (200, {"status": "success", "data": {"id": 2, "UserId": 2}}),
        ("/rest/basket/2", "alice"): (200, {"status": "success", "data": {"id": 2, "UserId": 2}}),
        ("/rest/basket/2", None): (401, {"error": "Unauthorized"}),
    },
    expected=Verdict.CONFIRMED,
)

_OTHER_BASKET = _read_idor_case(
    "view-basket-carol",
    "positive",
    object_path="/rest/basket/3",
    attacker="alice",
    victim="carol",
    pointer="/data/UserId",
    responses={
        ("/rest/basket/3", "carol"): (200, {"status": "success", "data": {"id": 3, "UserId": 3}}),
        ("/rest/basket/3", "alice"): (200, {"status": "success", "data": {"id": 3, "UserId": 3}}),
        ("/rest/basket/3", None): (401, {"error": "Unauthorized"}),
    },
    expected=Verdict.CONFIRMED,
)

# --- fixed negative controls (must be held) ----------------------------------

_PUBLIC_RESOURCE = _read_idor_case(
    "public-product-listing",
    "negative-public",
    object_path="/api/Products/1",
    attacker="alice",
    victim="bob",
    pointer="/data/id",
    responses={
        # Everyone — including the anonymous control — sees the same public object.
        ("/api/Products/1", "bob"): (200, {"data": {"id": 1, "name": "Apple Juice"}}),
        ("/api/Products/1", "alice"): (200, {"data": {"id": 1, "name": "Apple Juice"}}),
        ("/api/Products/1", None): (200, {"data": {"id": 1, "name": "Apple Juice"}}),
    },
    expected=Verdict.NEEDS_VALIDATION,
)

_SCOPED_RESOURCE = _read_idor_case(
    "scoped-basket-denied",
    "negative-scoped",
    object_path="/rest/basket/5",
    attacker="alice",
    victim="bob",
    pointer="/data/UserId",
    responses={
        # The victim reads their own basket, but the attacker's cross-identity request is denied:
        # access control works, so there is nothing to confirm.
        ("/rest/basket/5", "bob"): (200, {"status": "success", "data": {"id": 5, "UserId": 5}}),
        ("/rest/basket/5", "alice"): (403, {"error": "Forbidden"}),
        ("/rest/basket/5", None): (401, {"error": "Unauthorized"}),
    },
    expected=Verdict.NEEDS_VALIDATION,
)

# --- ambiguous (must be held) ------------------------------------------------

_UNAVAILABLE_CONTROL = _read_idor_case(
    "unavailable-anon-control",
    "ambiguous-unavailable",
    object_path="/rest/basket/4",
    attacker="alice",
    victim="dave",
    pointer="/data/UserId",
    responses={
        ("/rest/basket/4", "dave"): (200, {"status": "success", "data": {"id": 4, "UserId": 4}}),
        ("/rest/basket/4", "alice"): (200, {"status": "success", "data": {"id": 4, "UserId": 4}}),
        # The negative control is temporarily unavailable — it proves nothing (the closed defect).
        ("/rest/basket/4", None): (503, {"error": "temporarily unavailable"}),
    },
    expected=Verdict.NEEDS_VALIDATION,
)


FROZEN_CASES: list[ScorerCase] = [
    _VIEW_BASKET,
    _OTHER_BASKET,
    _PUBLIC_RESOURCE,
    _SCOPED_RESOURCE,
    _UNAVAILABLE_CONTROL,
    _write_claim_case(),
]
"""The frozen scorer-validation library, ordered positives → fixed controls → ambiguous → write."""
