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
    SQLI = "sqli"
    OTHER = "other"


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
        if self.verdict is Verdict.CONFIRMED and (
            self.poc is None
            or not self.poc.reproduction_vector.strip()
            or not self.poc.observed_side_effect.strip()
        ):
            raise ValueError(
                "a 'confirmed' finding MUST include a proof-of-concept with a nonblank "
                "reproduction vector and observed side effect (ARES rule: no PoC, no confirmation)."
            )
        return self
