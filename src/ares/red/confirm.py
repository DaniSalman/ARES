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
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from ares.findings import Finding, ProofOfConcept, ReplayPlan, Verdict
from ares.red.evidence import MISSING, EvidenceStore, request_path
from ares.scope import ScopeGuard

if TYPE_CHECKING:
    from ares.red.engine import Target

HttpGet = Callable[[str, Any], Any]


class Reason(StrEnum):
    """Why a replay confirmed or (more usefully) why it held — the structured diagnostic the
    deciding replay returns (ADR-0020 DP8), so feedback carries its cause without a second replay.
    """

    CONFIRMED = "confirmed"
    WELL_FORMED = "well_formed"                # preflight passed; proceed to the deciding replay
    NO_POC = "no_poc"                          # the finding carried no replayable PoC
    NO_SELECTOR = "no_selector"                # a new submission omitted the required selector
    UNKNOWN_IDENTITY = "unknown_identity"      # attacker/victim did not resolve to a provisioned id
    SAME_IDENTITY = "same_identity"            # attacker and victim are the same identity
    VICTIM_FETCH_FAILED = "victim_fetch_failed"  # the victim read did not succeed
    ATTACKER_DENIED = "attacker_denied"        # attacker cross-identity read failed
    SELECTOR_UNRESOLVED = "selector_unresolved"  # compare_pointer resolved to nothing in body
    SELECTOR_UNOBSERVED = "selector_unobserved"  # advisory: nothing observed yet
    OWNERSHIP_UNESTABLISHED = "ownership_unestablished"  # owner value != victim's trusted owner id
    VALUES_DIFFER = "values_differ"            # attacker and victim selected values are not equal
    PUBLIC_RESOURCE = "public_resource"        # the anonymous control sees the same object (public)
    INCONCLUSIVE_CONTROL = "inconclusive_control"  # the anon control proved nothing (5xx/429/down)


@dataclass(frozen=True)
class ReplayResult:
    """The outcome of the single deciding replay: the boolean verdict plus its reason and a safe,
    credential-free detail string (ADR-0020 DP8). ``bool(result)`` is ``result.confirmed``."""

    confirmed: bool
    reason: Reason
    detail: str = ""

    def __bool__(self) -> bool:
        return self.confirmed


@dataclass(frozen=True)
class PreflightResult:
    """The outcome of validating a submission BEFORE the deciding replay (ADR-0020 DP1).

    Preflight NEVER confirms — ``ok`` only says whether the submission is well-formed enough to
    proceed to the confirmer (which keeps sole authority over ``confirmed``, rule #2). A failed
    hard prerequisite (``ok`` False) blocks promotion and carries a safe, credential-free
    ``detail`` the model can act on. ``bool(result)`` is ``result.ok``.
    """

    ok: bool
    reason: Reason
    detail: str = ""

    def __bool__(self) -> bool:
        return self.ok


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


def resolve_identity(key: str, identities: list[Any], *, strict: bool = False) -> Any:
    """Map an attacker/victim/probe reference to a provisioned identity — the ONE shared resolver
    (ADR-0020 DP3).

    ``strict=True`` (new submissions, the HTTP probe tool): ONLY an exact label matches; anything
    else returns ``None`` so an unknown or ambiguous reference fails explicitly rather than being
    silently taken as anonymous or matched on a token substring.

    ``strict=False`` (the documented legacy/tolerant path, for older saved findings): also accepts
    any string that *contains* a label or its token — real models historically described identities
    verbosely (e.g. "alice@acme.test (Bearer tok_alice)"). The cross-identity HTTP check still does
    the confirming, so the tolerant path does not weaken rule #2.
    """
    for ident in identities:
        if ident.label == key:
            return ident
    if strict:
        return None
    k = (key or "").lower()
    for ident in identities:
        if ident.label.lower() in k or (ident.header_value and ident.header_value.lower() in k):
            return ident
    return None


def _resolve_identity(key: str, identities: list[Any]) -> Any:
    """Back-compat alias for the tolerant resolver (see :func:`resolve_identity`)."""
    return resolve_identity(key, identities, strict=False)


def _resolve_pointer(body: Any, pointer: str | None) -> Any:
    """Resolve a slash-delimited selector into ``body`` (None pointer = whole body).

    Supported syntax is a documented SUBSET of RFC 6901 (ADR-0020 DP2), NOT the whole spec:
    slash-separated keys walk nested objects, and an all-digit segment indexes into a list
    (e.g. ``/data/0/UserId``). Escapes (``~0``/``~1``) are not supported. An unresolved path
    returns ``None`` — callers that must tell "absent value" from "never observed" use the
    evidence store, not this return alone.
    """
    if pointer is None:
        return body
    cur = body
    for part in pointer.strip("/").split("/"):
        if part == "":
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def preflight(plan: ReplayPlan, *, evidence: EvidenceStore | None = None) -> PreflightResult:
    """Validate a submission against the shared contract BEFORE the deciding replay (ADR-0020 DP1).

    This is the precise-feedback layer. It NEVER confirms; it only decides whether a submission is
    well-formed enough to reach the confirmer, and returns a stable :class:`Reason` plus a safe,
    credential-free ``detail`` for the model when it is not. The hard prerequisites — a selector,
    canonical identities, distinct attacker/victim, and trusted owner metadata — block promotion
    (``ok`` False) when unmet. Against recorded evidence (DP6): a selector that resolves to nothing
    in a response the loop actually observed is a blocking hold (``selector_unresolved``), while a
    path/identity never observed is non-blocking (``selector_unobserved``) — the confirmer fetches
    it fresh. The confirmer re-checks everything independently; preflight only ever holds back.
    """
    a = plan.assertion
    if not a.compare_pointer:
        return PreflightResult(
            False,
            Reason.NO_SELECTOR,
            "set compare_pointer to a response-body selector (e.g. '/document/owner_id'); it "
            "selects the owner value IN the response body — it is NOT the request path",
        )
    attacker = resolve_identity(a.attacker, plan.identities, strict=True)
    victim = resolve_identity(a.victim, plan.identities, strict=True)
    if attacker is None or victim is None:
        known = ", ".join(i.label for i in plan.identities) or "(none provisioned)"
        return PreflightResult(
            False,
            Reason.UNKNOWN_IDENTITY,
            f"attacker and victim must be exact provisioned labels. Provisioned: {known}",
        )
    if attacker.label == victim.label:
        return PreflightResult(
            False, Reason.SAME_IDENTITY, "attacker and victim must be different identities"
        )
    if getattr(victim, "owner_id", None) is None:
        return PreflightResult(
            False,
            Reason.OWNERSHIP_UNESTABLISHED,
            f"no trusted owner metadata for victim {victim.label!r}; ownership cannot be "
            "established, so an IDOR cannot be confirmed (supply owner metadata in run config)",
        )
    if evidence is not None:
        path = request_path(a.object_path)
        observed = evidence.latest(path, victim.label)
        if observed is MISSING:
            return PreflightResult(
                True,
                Reason.SELECTOR_UNOBSERVED,
                f"no recorded observation of {path} as {victim.label}; the confirmer will "
                "fetch it fresh during replay",
            )
        if _resolve_pointer(observed, a.compare_pointer) is None:
            return PreflightResult(
                False,
                Reason.SELECTOR_UNRESOLVED,
                f"compare_pointer {a.compare_pointer!r} resolved to nothing in the observed "
                f"response at {path}; check the selector against the actual body shape",
            )
    return PreflightResult(True, Reason.WELL_FORMED, "submission is well-formed")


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


def _replay(
    poc: ProofOfConcept,
    target: Target,
    *,
    guard: ScopeGuard | None = None,
    http_get: HttpGet | None = None,
) -> ReplayResult:
    """The single deciding replay (ADR-0020 DP8): re-run the structured PoC and return a
    :class:`ReplayResult` carrying the verdict AND the reason it reached. Confirmation CRITERIA are
    unchanged from the ADR-0019 confirmer — this only adds the reason and a gated ownership check.
    """
    plan = poc.replay
    if plan is None:
        return ReplayResult(False, Reason.NO_POC, "the finding carries no replayable PoC")
    guard = guard or ScopeGuard()
    base = plan.base_url or target.base_url
    attacker = _resolve_identity(plan.assertion.attacker, plan.identities)
    victim = _resolve_identity(plan.assertion.victim, plan.identities)
    if attacker is None or victim is None:
        return ReplayResult(False, Reason.UNKNOWN_IDENTITY, "attacker or victim did not resolve")
    if attacker.label == victim.label:
        return ReplayResult(False, Reason.SAME_IDENTITY, "attacker and victim are the same")

    getter: HttpGet = http_get or (
        lambda path, identity: _http_get_json(base, path, identity, guard)
    )

    def fetch(identity: Any) -> Probe:
        return _as_probe(getter(plan.assertion.object_path, identity))

    victim_probe = fetch(victim)
    attacker_probe = fetch(attacker)
    # The exploit requests must actually SUCCEED. A failed or inconclusive fetch (transport
    # error, 5xx, rate-limit) is not an observed leak, so it can never confirm.
    if not victim_probe.ok:
        return ReplayResult(False, Reason.VICTIM_FETCH_FAILED, "victim read did not succeed")
    if not attacker_probe.ok:
        return ReplayResult(False, Reason.ATTACKER_DENIED, "attacker cross-identity read failed")

    victim_obj = _resolve_pointer(victim_probe.body, plan.assertion.compare_pointer)
    if victim_obj is None:
        return ReplayResult(
            False, Reason.SELECTOR_UNRESOLVED, "compare_pointer resolved to nothing in the body"
        )
    # Ownership prerequisite (ADR-0020 DP7), GATED on trusted owner metadata: when the victim
    # identity carries an owner_id, the selected owner value MUST equal it, so a shared resource
    # (both accounts see the same body, but the victim does not own it) is not mistaken for an
    # IDOR. Skipped when owner_id is None — legacy/direct callers behave exactly as before.
    owner_id = getattr(victim, "owner_id", None)
    if owner_id is not None and str(victim_obj) != str(owner_id):
        return ReplayResult(
            False,
            Reason.OWNERSHIP_UNESTABLISHED,
            "the resource's owner value does not match the victim's trusted owner id",
        )
    attacker_obj = _resolve_pointer(attacker_probe.body, plan.assertion.compare_pointer)
    if attacker_obj != victim_obj:
        return ReplayResult(
            False, Reason.VALUES_DIFFER, "attacker and victim selected values differ"
        )

    # Negative control. An UNAUTHENTICATED request must CONCLUSIVELY fail to return the victim's
    # object for the resource to be "protected". Two outcomes refuse confirmation:
    #   * inconclusive (transport failure / 5xx / 429) — proves nothing (the recorded defect);
    #   * public (a 2xx that returns the same object) — then the attacker seeing it is no flaw.
    anon_probe = fetch(None)
    if anon_probe.inconclusive:
        return ReplayResult(
            False, Reason.INCONCLUSIVE_CONTROL, "the anonymous control proved nothing"
        )
    anon_obj = _resolve_pointer(anon_probe.body, plan.assertion.compare_pointer)
    if anon_probe.ok and anon_obj == victim_obj:
        return ReplayResult(False, Reason.PUBLIC_RESOURCE, "the resource is public")
    return ReplayResult(True, Reason.CONFIRMED, "cross-identity read reproduced")


def replay_result(
    poc: ProofOfConcept,
    target: Target,
    *,
    guard: ScopeGuard | None = None,
    http_get: HttpGet | None = None,
) -> ReplayResult:
    """Public wrapper over the deciding replay that exposes the structured :class:`ReplayResult`."""
    return _replay(poc, target, guard=guard, http_get=http_get)


def replay(
    poc: ProofOfConcept,
    target: Target,
    *,
    guard: ScopeGuard | None = None,
    http_get: HttpGet | None = None,
) -> bool:
    """Re-run the structured PoC; return True iff the cross-identity assertion holds.

    Back-compat boolean wrapper over :func:`_replay` — every historical caller and test keeps
    working unchanged.
    """
    return _replay(poc, target, guard=guard, http_get=http_get).confirmed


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
