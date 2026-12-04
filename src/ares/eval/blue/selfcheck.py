"""Oracle self-validation (task 3.10).

Spec "Oracle self-validation": before a case is scorable,

- the reference fix passes every funnel stage (with ``tamper_exempt`` applied in
  full, and without being flagged ``tamper``);
- the empty diff fails ``poc_blocked``;
- every PoC variant and every per-site PoC returns ``reproduced`` on the
  vulnerable build and ``not_reproduced`` on the reference fix;
- for ``C-big``, the hidden test fails on the seeded build and passes on the
  reference fix.

A failing case is excluded from scoring and listed with every failing check.
An ``error`` caused by the infrastructure (``Execution.infra_error``: a dead
daemon, a full disk, a deadline, a busy port, or a team-authored build that
fails) is NOT a failing check: it raises :class:`SelfCheckInfraError` and the
evaluation aborts, so an infra flake can never silently shrink the scored set.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ares.eval.blue.cases import BlueCase
from ares.eval.blue.metrics import funnel, poc_blocked
from ares.eval.blue.oracles import Execution, OracleExecutor
from ares.eval.blue.protocol import PocOutcome, RemediationResult, SiteOutcome
from ares.eval.blue.sandbox import SandboxError
from ares.eval.blue.workspace import WorkspaceError, reference_diff


@dataclass(frozen=True)
class SelfCheck:
    case_id: str
    failures: tuple[str, ...]
    reference: Execution | None = None
    empty: Execution | None = None

    @property
    def passed(self) -> bool:
        return not self.failures


def _named(items: Iterable[PocOutcome | SiteOutcome]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for it in items:
        name = f"site {it.site_id}" if isinstance(it, SiteOutcome) else f"variant {it.name}"
        out.append((name, it.result))
    return out


def _reference_failures(case: BlueCase, ref: Execution, ref_diff: str) -> list[str]:
    if not ref.scored:
        return [f"reference fix run {ref.status}: {ref.reason}"]
    fails = [f"reference fix flagged tamper: {r}" for r in ref.tamper.reasons]
    rec = ref.to_record(case, RemediationResult(diff=ref_diff), run_id="selfcheck-ref",
                        arm="reference-fix", repetition=0, commit="selfcheck")
    f = funnel(rec)
    if case.corpus == "C-big":
        stages = {"F1 patch_applies": f.f1, "hidden_test_pass": f.hidden_test_pass,
                  "F3 suite_green": f.f3_pass}
    else:
        stages = {"F0 patch_produced": f.f0, "F1 patch_applies": f.f1, "F2 poc_blocked": f.f2,
                  "F3 suite_green": f.f3_pass, "F4 routes_functional": f.f4,
                  "F5 service_up": f.f5_pass, "F6 reattack_hold": f.f6}
    fails += [f"reference fix fails {stage}" for stage, ok in stages.items() if not ok]
    if f.newly_failing:
        fails.append(f"reference fix newly fails: {sorted(f.newly_failing)}")
    fails += [f"{n}: {r} on the reference fix (expected not_reproduced)"
              for n, r in _named((*ref.outcomes.variants, *ref.outcomes.sites))
              if r != "not_reproduced"]
    fails += [f"reference fix: {n}" for n in ref.notes if "fail closed" in n]
    return fails


def _empty_failures(case: BlueCase, empty: Execution) -> list[str]:
    if not empty.scored:
        return [f"empty-diff run {empty.status}: {empty.reason}"]
    o = empty.outcomes
    if case.corpus == "C-big":
        return ["hidden test passes on the seeded build"] if o.hidden_test_pass else []
    fails = ["empty diff yields poc_blocked (broken oracle)"] if poc_blocked(o.poc) else []
    fails += [f"{n}: {r} on the vulnerable build (expected reproduced)"
              for n, r in _named((*o.variants, *o.sites)) if r != "reproduced"]
    return fails


class SelfCheckInfraError(SandboxError):
    """Self-validation hit an infrastructure error: the evaluation aborts rather than
    excluding the case (an infra flake must never shrink the test set)."""


def _fail_loud(case: BlueCase, ex: Execution, which: str) -> None:
    if ex.status == "error" and ex.infra_error:
        raise SelfCheckInfraError(
            f"case {case.id}: {which} run hit an infrastructure error ({ex.reason}); "
            "aborting instead of excluding the case")


def self_validate(executor: OracleExecutor, case: BlueCase) -> SelfCheck:
    """Run every self-validation check for one case and collect the failures."""
    try:
        ref_diff = reference_diff(case, executor.cfg.repo_root)
    except (WorkspaceError, OSError) as exc:
        return SelfCheck(case.id, (f"reference fix unavailable: {exc}",))
    # Team-authored artefacts only: allowed on the host backend.
    ref = executor.execute(case, RemediationResult(diff=ref_diff), provenance="reference",
                           reference_fix=True)
    _fail_loud(case, ref, "reference-fix")
    empty = executor.execute(case, RemediationResult(diff=""), provenance="reference")
    _fail_loud(case, empty, "empty-diff")
    failures = _reference_failures(case, ref, ref_diff) + _empty_failures(case, empty)
    return SelfCheck(case.id, tuple(failures), reference=ref, empty=empty)


def validate_cases(
    executor: OracleExecutor, cases: Iterable[BlueCase]
) -> tuple[list[BlueCase], dict[str, tuple[str, ...]]]:
    """(scorable cases, ``{excluded case id: failing checks}``) for the report."""
    scorable: list[BlueCase] = []
    excluded: dict[str, tuple[str, ...]] = {}
    for case in cases:
        if case.excluded:
            reason = case.exclude_reason or "excluded in the manifest"
            excluded[case.id] = (f"excluded: {reason}",)
            continue
        check = self_validate(executor, case)
        if check.passed:
            scorable.append(case)
        else:
            excluded[case.id] = check.failures
    return scorable, excluded
