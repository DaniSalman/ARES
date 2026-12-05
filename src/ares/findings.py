"""The ARES finding schema and verdict taxonomy.

Every reported vulnerability is a schema-validated :class:`Finding`. The schema
enforces the project's core rule: a finding may only carry the ``confirmed``
verdict if it has an executed proof-of-concept with an observable side effect.
This is a structural guard against LLM-asserted ("hallucinated") vulnerabilities.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class Verdict(StrEnum):
    """The only three verdicts a finding may carry."""

    CONFIRMED = "confirmed"          # executed PoC produced an observable side effect
    NEEDS_VALIDATION = "needs_validation"  # suggestive, but no reproducing PoC yet
    REJECTED = "rejected"            # investigated, not exploitable


class VulnClass(StrEnum):
    SSRF = "ssrf"
    IDOR = "idor"
    OTHER = "other"


class ReplayIdentity(BaseModel):
    """An identity the confirmer can act as during replay (attacker or victim).

    ``owner_id`` is OPTIONAL trusted owner metadata (ADR-0020 DP7): the account's own
    resource-owner id (e.g. a user id), supplied through trusted run configuration. It is
    SAFE metadata, never a credential. When set on the victim, the confirmer enforces that the
    resource's own owner value (what ``compare_pointer`` selects) equals it — so two accounts
    merely receiving the same body (a shared catalogue) is not mistaken for an IDOR. Left
    ``None`` on legacy/direct callers, the ownership check is skipped (back-compat).
    """

    label: str
    header_name: str = "Authorization"
    header_value: str = Field(..., description="e.g. 'Bearer tok_alice'.")
    owner_id: str | None = Field(
        default=None,
        description="Trusted owner metadata (safe, NOT a credential): this account's own "
        "resource-owner id, used by the confirmer to tie a resource to its owner (ADR-0020).",
    )


class CrossIdentityAssertion(BaseModel):
    """Broken-access-control proof: the object fetched at ``object_path`` as ``attacker``
    returns ``victim``'s authoritative content (ADR-0020 one-contract field definitions)."""

    object_path: str = Field(
        ...,
        description="The target-relative REQUEST PATH of the resource (e.g. '/rest/basket/7' "
        "or '/api/documents/2') — NOT a selector into the response body.",
    )
    attacker: str = Field(
        ..., description="Exact provisioned identity label that must NOT own the object."
    )
    victim: str = Field(
        ..., description="Exact provisioned identity label that authoritatively owns it."
    )
    compare_pointer: str | None = Field(
        default=None,
        description="A SELECTOR into the parsed response body (e.g. '/data/UserId' or "
        "'/document/owner_id'); supports nested keys and all-digit list indices. This is NOT a "
        "request path. None compares the whole response body (legacy/compat).",
    )


class ReplayPlan(BaseModel):
    """A machine-replayable PoC: re-run independently to reproduce the side effect."""

    base_url: str | None = Field(
        default=None, description="Target base URL; falls back to the run's target."
    )
    identities: list[ReplayIdentity]
    assertion: CrossIdentityAssertion


class ProofOfConcept(BaseModel):
    """Evidence that an exploit actually fired, not that a model claimed it did."""

    reproduction_vector: str = Field(
        ..., description="Exact request/command sequence that reproduces the issue."
    )
    observed_side_effect: str = Field(
        ..., description="The concrete, observable effect (e.g. out-of-band callback "
        "received, unauthorized record returned). This is what makes it 'confirmed'."
    )
    tool: str | None = Field(default=None, description="Tool that executed the PoC.")
    raw_evidence: str | None = Field(
        default=None, description="Trimmed log/trace excerpt, not the whole log."
    )
    replay: ReplayPlan | None = Field(
        default=None,
        description="Optional machine-replayable PoC: re-run independently to "
        "reproduce the side effect (the Red->Blue re-test contract, #57).",
    )


class Finding(BaseModel):
    """A single schema-validated vulnerability finding."""

    id: str
    title: str
    vuln_class: VulnClass
    target: str = Field(..., description="In-scope target host/URL this concerns.")
    component: str | None = Field(
        default=None, description="File/endpoint/component, and suspect function if known."
    )
    severity: str = Field(default="medium", pattern="^(critical|high|medium|low)$")
    verdict: Verdict
    poc: ProofOfConcept | None = None
    judge_reasoning: str | None = Field(
        default=None,
        description="Chain-of-thought the judge produced BEFORE the verdict (see "
        "docs/EVALUATION.md). Required-in-practice for confirmed/rejected verdicts.",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def _confirmed_requires_poc(self) -> Finding:
        if self.verdict is Verdict.CONFIRMED and self.poc is None:
            raise ValueError(
                "a 'confirmed' finding MUST include a proof-of-concept with an "
                "observable side effect (ARES rule: no PoC, no confirmation)."
            )
        return self
