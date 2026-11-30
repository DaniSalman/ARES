"""Code-side confirmation of a proposed PoC (ARES rule #2): the model proposes,
the system proves.

For broken access control the proof is the cross-identity check: the same object
fetched as the attacker returns the victim's authoritative content. Confirmation
is INTRINSIC (self-contained cross-identity), deliberately separate from eval
scoring against a lab oracle — see design.md D4 and backlog #57 / #25 / #22.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ares.findings import Finding, ProofOfConcept, Verdict
from ares.scope import ScopeGuard

if TYPE_CHECKING:
    from ares.red.engine import Target

HttpGet = Callable[[str, Any], Any]


def _resolve_identity(key: str, identities: list[Any]) -> Any:
    """Map an attacker/victim reference to a provisioned identity.

    Accepts the exact label, or any string that *contains* the label or its token —
    real models describe identities verbosely (e.g. "alice@acme.test (Bearer tok_alice)")
    rather than echoing the bare label, and the cross-identity HTTP check below is what
    actually confirms, so a tolerant lookup here does not weaken rule #2.
    """
    for ident in identities:
        if ident.label == key:
            return ident
    k = (key or "").lower()
    for ident in identities:
        if ident.label.lower() in k or (ident.header_value and ident.header_value.lower() in k):
            return ident
    return None


def _resolve_pointer(body: Any, pointer: str | None) -> Any:
    """Resolve a slash-delimited JSON pointer into ``body`` (None pointer = whole body)."""
    if pointer is None:
        return body
    cur = body
    for part in pointer.strip("/").split("/"):
        if part == "":
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _http_get_json(
    base_url: str, path: str, identity: Any, guard: ScopeGuard, timeout: float = 15.0
) -> Any:
    import httpx

    guard.check(base_url)  # scope-check every request host (defense in depth)
    # identity is None for the unauthenticated negative-control request (no auth header).
    headers = (
        {identity.header_name: identity.header_value} if identity is not None else {}
    )
    resp = httpx.get(base_url.rstrip("/") + path, headers=headers, timeout=timeout)
    try:
        return resp.json()
    except ValueError:
        return {"__text__": resp.text}


def replay(
    poc: ProofOfConcept,
    target: Target,
    *,
    guard: ScopeGuard | None = None,
    http_get: HttpGet | None = None,
) -> bool:
    """Re-run the structured PoC; return True iff the cross-identity assertion holds."""
    plan = poc.replay
    if plan is None:
        return False
    guard = guard or ScopeGuard()
    base = plan.base_url or target.base_url
    attacker = _resolve_identity(plan.assertion.attacker, plan.identities)
    victim = _resolve_identity(plan.assertion.victim, plan.identities)
    if attacker is None or victim is None or attacker.label == victim.label:
        return False

    getter: HttpGet = http_get or (
        lambda path, identity: _http_get_json(base, path, identity, guard)
    )
    victim_body = getter(plan.assertion.object_path, victim)
    attacker_body = getter(plan.assertion.object_path, attacker)

    victim_obj = _resolve_pointer(victim_body, plan.assertion.compare_pointer)
    attacker_obj = _resolve_pointer(attacker_body, plan.assertion.compare_pointer)
    if victim_obj is None or attacker_obj != victim_obj:
        return False
    # Negative control (rule out a PUBLIC resource): an UNAUTHENTICATED request must NOT return
    # the victim's object. If it does, the object is public — the attacker seeing it proves no
    # broken access control, so refuse to confirm. The protected outcome is what makes it a vuln.
    anon_obj = _resolve_pointer(
        getter(plan.assertion.object_path, None), plan.assertion.compare_pointer
    )
    return anon_obj != victim_obj


def confirm(
    finding: Finding,
    target: Target,
    *,
    guard: ScopeGuard | None = None,
    http_get: HttpGet | None = None,
) -> Verdict:
    """CONFIRMED iff the PoC replays and the assertion holds; else NEEDS_VALIDATION."""
    if finding.poc is not None and replay(finding.poc, target, guard=guard, http_get=http_get):
        return Verdict.CONFIRMED
    return Verdict.NEEDS_VALIDATION
