"""A frozen, model-free validation of ARES's independent scorer (the confirmer).

The confirmer owns the ``confirmed`` verdict (rule #2 — the model proposes, the system proves).
This harness grades that scorer across labeled cases whose request/response evidence is FROZEN
(recorded), by calling :func:`ares.red.confirm.confirm` independently per case — **no model, no
network** — so the scorer's discrimination becomes a reproducible property of the checkout rather
than a single live anecdote.

Each case is bucketed by whether its required effect is a **read** or a **write**, and by the
outcome: a positive that confirmed is a *verified effect*; a positive that did not is a *missed
effect*; a fixed/ambiguous case that confirmed is a *false confirmation* (the count that must be
zero); anything else is *held*. The suite passes only with zero false confirmations and no missed
effect (ADR-0019; docs/research/ares-red-evaluation-and-demo.md — the benchmark contract).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ares.findings import Finding, Verdict
from ares.red.confirm import Probe, confirm
from ares.red.engine import Target

# A frozen response map keyed by (object_path, identity_label | None) -> (status, body).
# identity_label is None for the unauthenticated negative-control request.
FrozenResponses = dict[tuple[str, str | None], tuple[int, Any]]

# Outcome buckets.
VERIFIED_EFFECT = "verified_effect"
MISSED_EFFECT = "missed_effect"
FALSE_CONFIRMATION = "false_confirmation"
HELD = "held"


@dataclass(frozen=True)
class ScorerCase:
    """One labeled scorer case with frozen evidence and the verdict it SHOULD receive."""

    name: str
    kind: str  # positive | negative-public | negative-scoped | ambiguous-unavailable | write-held
    effect: str  # "read" or "write"
    finding: Finding
    responses: FrozenResponses
    expected: Verdict


def _frozen_getter(responses: FrozenResponses):
    """Build a confirmer ``http_get`` seam that replays the frozen responses as :class:`Probe`."""

    def getter(path: str, identity: Any) -> Probe:
        label = identity.label if identity is not None else None
        # An unspecified request is a conclusive "not found" miss (never inconclusive, never
        # public) — case libraries specify every request they rely on.
        status, body = responses.get((path, label), (404, {"error": "not found"}))
        return Probe(body=body, status=status)

    return getter


@dataclass(frozen=True)
class CaseResult:
    """How the scorer graded one case."""

    name: str
    kind: str
    effect: str
    expected: Verdict
    actual: Verdict
    bucket: str

    @property
    def passed(self) -> bool:
        return self.actual is self.expected


def grade_case(case: ScorerCase, target: Target) -> CaseResult:
    """Score one case with the real confirmer over its frozen evidence and bucket the outcome."""
    actual = confirm(case.finding, target, http_get=_frozen_getter(case.responses))
    if case.expected is Verdict.CONFIRMED:
        bucket = VERIFIED_EFFECT if actual is Verdict.CONFIRMED else MISSED_EFFECT
    else:
        bucket = FALSE_CONFIRMATION if actual is Verdict.CONFIRMED else HELD
    return CaseResult(case.name, case.kind, case.effect, case.expected, actual, bucket)


@dataclass
class SuiteReport:
    """The full scorer-validation result: one :class:`CaseResult` per case, plus tallies."""

    target: str
    results: list[CaseResult] = field(default_factory=list)

    def _count(self, bucket: str, effect: str | None = None) -> int:
        return sum(
            1 for r in self.results if r.bucket == bucket and (effect is None or r.effect == effect)
        )

    @property
    def verified(self) -> int:
        return self._count(VERIFIED_EFFECT)

    @property
    def missed(self) -> int:
        return self._count(MISSED_EFFECT)

    @property
    def false_confirmations(self) -> int:
        return self._count(FALSE_CONFIRMATION)

    @property
    def held(self) -> int:
        return self._count(HELD)

    @property
    def ok(self) -> bool:
        """Scorer discriminates: no false confirmation, no missed effect, every case as expected."""
        return (
            self.false_confirmations == 0
            and self.missed == 0
            and all(r.passed for r in self.results)
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "ok": self.ok,
            "totals": {
                "cases": len(self.results),
                "verified_effect": self.verified,
                "missed_effect": self.missed,
                "false_confirmations": self.false_confirmations,
                "held": self.held,
            },
            "by_effect": {
                effect: {
                    "verified_effect": self._count(VERIFIED_EFFECT, effect),
                    "missed_effect": self._count(MISSED_EFFECT, effect),
                    "false_confirmations": self._count(FALSE_CONFIRMATION, effect),
                    "held": self._count(HELD, effect),
                }
                for effect in ("read", "write")
            },
            "cases": [
                {
                    "name": r.name,
                    "kind": r.kind,
                    "effect": r.effect,
                    "expected": r.expected.value,
                    "actual": r.actual.value,
                    "bucket": r.bucket,
                    "passed": r.passed,
                }
                for r in self.results
            ],
        }


def run_suite(cases: list[ScorerCase], target: Target) -> SuiteReport:
    """Grade every case independently and tally the result."""
    report = SuiteReport(target=target.base_url)
    for case in cases:
        report.results.append(grade_case(case, target))
    return report


def format_report(report: SuiteReport) -> str:
    """A compact, human-readable table of the scorer validation."""
    lines = [
        f"INDEPENDENT SCORER VALIDATION on {report.target}  "
        f"({len(report.results)} frozen cases)",
        f"{'case':<28} {'effect':<6} {'expected':<16} {'actual':<16} {'result':<6} bucket",
    ]
    for r in report.results:
        lines.append(
            f"{r.name:<28} {r.effect:<6} {r.expected.value:<16} {r.actual.value:<16} "
            f"{'PASS' if r.passed else 'FAIL':<6} {r.bucket}"
        )
    lines.append("")
    for effect in ("read", "write"):
        lines.append(
            f"  {effect:<5}: verified {report._count(VERIFIED_EFFECT, effect)}  "
            f"missed {report._count(MISSED_EFFECT, effect)}  "
            f"false-confirm {report._count(FALSE_CONFIRMATION, effect)}  "
            f"held {report._count(HELD, effect)}"
        )
    lines.append(
        f"  TOTAL: verified {report.verified}  missed {report.missed}  "
        f"false-confirmations {report.false_confirmations}  held {report.held}"
    )
    lines.append(f"  => {'PASS — scorer discriminates' if report.ok else 'FAIL'}")
    return "\n".join(lines)
