"""Code-side confirmation of a proposed PoC (ARES rule #2): the model proposes,
the system proves.

For broken access control the proof is the cross-identity check: the same object
fetched as the attacker returns the victim's authoritative content. Confirmation
is INTRINSIC (self-contained cross-identity), deliberately separate from eval
scoring against a lab oracle — see design.md D4 and backlog #57 / #25 / #22.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ares.findings import Finding, ProofOfConcept, Verdict
from ares.scope import ScopeGuard

if TYPE_CHECKING:
    from ares.red.engine import Target

HttpGet = Callable[[str, Any], Any]


@dataclass(frozen=True)
class Probe:
    """One replay request's result: the parsed body AND its HTTP status.

    Carrying the status is what lets the confirmer tell a genuine access *denial* from a
    *temporarily unavailable* control (ADR-0019): confirmation on a lost/erroring control was the
    recorded false-positive defect. ``status is None`` means the request did not complete
    (transport failure).
    """

    body: Any
    status: int | None = None

    @property
    def ok(self) -> bool:
        """The request succeeded (a 2xx)."""
        return self.status is not None and 200 <= self.status < 300

    @property
    def inconclusive(self) -> bool:
        """The response proves nothing: a transport failure, a server error, or a rate-limit."""
        return self.status is None or self.status >= 500 or self.status == 429


def _as_probe(result: Any) -> Probe:
    """Accept either a :class:`Probe` or a bare body (back-compat with body-only getters).

    A getter that returns a plain body — every historical test fake — is treated as a completed
    2xx response, so success/denial/public cases behave exactly as before; only a getter that
    reports a genuinely inconclusive status (the live getter, or a case fixture) changes outcome.
    """
    return result if isinstance(result, Probe) else Probe(body=result, status=200)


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
) -> Probe:
    import httpx

    guard.check(base_url)  # scope-check every request host (defense in depth)
    # identity is None for the unauthenticated negative-control request (no auth header).
    headers = (
        {identity.header_name: identity.header_value} if identity is not None else {}
    )
    try:
        resp = httpx.get(base_url.rstrip("/") + path, headers=headers, timeout=timeout)
    except httpx.HTTPError:
        # A request that never completed proves nothing — status None is inconclusive.
        return Probe(body=None, status=None)
    try:
        body: Any = resp.json()
    except ValueError:
        body = {"__text__": resp.text}
    return Probe(body=body, status=resp.status_code)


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

    def fetch(identity: Any) -> Probe:
        return _as_probe(getter(plan.assertion.object_path, identity))

    victim_probe = fetch(victim)
    attacker_probe = fetch(attacker)
    # The exploit requests must actually SUCCEED. A failed or inconclusive fetch (transport
    # error, 5xx, rate-limit) is not an observed leak, so it can never confirm.
    if not (victim_probe.ok and attacker_probe.ok):
        return False

    victim_obj = _resolve_pointer(victim_probe.body, plan.assertion.compare_pointer)
    attacker_obj = _resolve_pointer(attacker_probe.body, plan.assertion.compare_pointer)
    if victim_obj is None or attacker_obj != victim_obj:
        return False

    # Negative control. An UNAUTHENTICATED request must CONCLUSIVELY fail to return the victim's
    # object for the resource to be "protected". Two outcomes refuse confirmation:
    #   * inconclusive (transport failure / 5xx / 429) — proves nothing (the recorded defect);
    #   * public (a 2xx that returns the same object) — then the attacker seeing it is no flaw.
    anon_probe = fetch(None)
    if anon_probe.inconclusive:
        return False
    anon_obj = _resolve_pointer(anon_probe.body, plan.assertion.compare_pointer)
    if anon_probe.ok and anon_obj == victim_obj:
        return False
    return True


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
