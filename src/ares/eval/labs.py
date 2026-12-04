"""Seeded-vuln eval runner over the OWASP lab manifest (capability: seeded-vuln-eval).

Loads ``labs/owasp/manifest.yaml``, checks it against the tree, runs each lab's
``poc.sh`` through :class:`~ares.tooling.runner.GuardedRunner` (scope check
first, so an out-of-scope target never spawns a process), applies the oracle,
and maps every reproduced-and-fixed lab to a ``confirmed`` :class:`Finding`
with a :class:`ProofOfConcept`. Anything less is never ``confirmed`` (rule #2).

VulnClass decision (task 4.1, Option B): ``ssrf`` and ``idor`` map to their
``VulnClass`` members; every other manifest class maps to ``VulnClass.OTHER``,
and the precise class is kept in the finding's ``title`` and ``component``.
``src/ares/findings.py`` (shared with Red) is unchanged.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_MANIFEST = REPO_ROOT / "labs" / "owasp" / "manifest.yaml"
DEFAULT_TIMEOUT_S = 180.0
EVIDENCE_LIMIT = 4000

ManifestVulnClass = Literal[
    "idor",
    "sqli",
    "ssrf",
    "redos",
    "open_redirect",
    "mass_assignment",
    "bfla",
    "weak_session",
    "insecure_design",
    "plaintext_credentials",
]

# Target used to scope-check a CLI-only lab (null host): it runs on this machine.
CLI_TARGET = "localhost"


class ManifestError(ValueError):
    """The manifest is invalid or inconsistent with the lab tree."""


# --------------------------------------------------------------------------- #
# 1. Manifest schema
# --------------------------------------------------------------------------- #


class SecondaryService(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    file: str
    host: str
    port: int
    env: str | None = None
    role: str | None = None


class LabEntry(BaseModel):
    """One lab in ``labs/owasp/manifest.yaml``."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^\d{3}$")
    slug: str
    tier: int = Field(ge=1, le=4)
    tier_dir: str
    path: str
    title: str
    owasp: str
    cwe: list[str] = Field(min_length=1)
    vuln_class: ManifestVulnClass
    host: str | None
    port: int | None
    target_endpoint: str | None
    src_dir: str
    fixed_dir: str
    poc: str
    oracle: str
    needs_npm_install: bool
    notes: str | None = None
    cve: str | None = None
    secondary_service: SecondaryService | None = None

    @model_validator(mode="after")
    def _host_port_together(self) -> LabEntry:
        if (self.host is None) != (self.port is None):
            raise ValueError("host and port must both be set or both be null (CLI-only lab)")
        return self

    @property
    def is_cli_only(self) -> bool:
        return self.host is None

    @property
    def scope_target(self) -> str:
        return CLI_TARGET if self.host is None else f"{self.host}:{self.port}"


class LabManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labs: list[LabEntry] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> LabManifest:
        ids = [lab.id for lab in self.labs]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate lab ids in manifest: {sorted(ids)}")
        return self


def load_manifest(path: str | Path = DEFAULT_MANIFEST) -> LabManifest:
    """Load and validate the manifest; raise :class:`ManifestError` on any problem."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    try:
        return LabManifest.model_validate(data)
    except ValidationError as exc:
        raise ManifestError(f"invalid manifest {path}:\n{exc}") from exc


def check_tree(manifest: LabManifest, repo_root: str | Path = REPO_ROOT) -> None:
    """Raise :class:`ManifestError` unless every lab's path, dirs and poc exist."""
    root = Path(repo_root)
    problems: list[str] = []
    for lab in manifest.labs:
        lab_dir = root / lab.path
        if not lab_dir.is_dir():
            problems.append(f"{lab.id}: path {lab.path} does not exist")
            continue
        if Path(lab.path).parent.name != lab.tier_dir:
            problems.append(f"{lab.id}: path is not under tier_dir {lab.tier_dir}")
        for name in (lab.src_dir, lab.fixed_dir):
            if not (lab_dir / name).is_dir():
                problems.append(f"{lab.id}: missing directory {lab.path}/{name}")
        if not (lab_dir / lab.poc).is_file():
            problems.append(f"{lab.id}: missing poc {lab.path}/{lab.poc}")
        if lab.secondary_service and not (lab_dir / lab.secondary_service.file).is_file():
            problems.append(f"{lab.id}: missing secondary service {lab.secondary_service.file}")
    if problems:
        raise ManifestError("manifest does not match the lab tree:\n" + "\n".join(problems))


# --------------------------------------------------------------------------- #
# 4. VulnClass mapping (Option B)
# --------------------------------------------------------------------------- #


def to_vuln_class(manifest_class: str) -> VulnClass:
    """Map a manifest ``vuln_class`` to the shared :class:`VulnClass` (Option B)."""
    if manifest_class == "ssrf":
        return VulnClass.SSRF
    if manifest_class == "idor":
        return VulnClass.IDOR
    return VulnClass.OTHER


# --------------------------------------------------------------------------- #
# 3.4 Oracle
# --------------------------------------------------------------------------- #

OracleStatus = Literal[
    "reproduced_and_fixed",  # exit 0, CONFIRMED before FIX VERIFIED, no negative marker
    "markers_without_exit0",  # both markers in order, but exit != 0
    "markers_out_of_order",  # FIX VERIFIED appears before CONFIRMED
    "fix_failed",  # CONFIRMED and a FIX FAILED line
    "fix_not_verified",  # CONFIRMED, but no FIX VERIFIED line
    "conflicting_markers",  # CONFIRMED plus 'not reproduced' / 'inconclusive'
    "not_reproduced",  # explicit 'not reproduced', no CONFIRMED
    "inconclusive",  # lab 011 wording, or no marker at all
]

# Positive markers are anchored to the PoC's ">>> " marker lines and must use the
# exact "CONFIRMED:" form every lab prints (e.g. ">>> ReDoS CONFIRMED: ..."). Up to
# 3 leading words are allowed (e.g. "SESSION FORGERY"), none of which may be a
# negation or modal ("CANNOT BE CONFIRMED", "NOTHING CONFIRMED"); the leading
# whitespace requirement rejects "UNCONFIRMED".
_NEGATION_WORDS = (
    "not|no|never|nothing|none|nor|neither|cannot|could|would|unable|be|been|without"
)
_CONFIRMED_RE = re.compile(
    rf"^\s*>>>\s+(?:(?!(?i:{_NEGATION_WORDS})\b)[A-Za-z][\w/-]*\s+){{0,3}}CONFIRMED:"
)
_FIX_VERIFIED_RE = re.compile(r"^\s*>>>\s+FIX VERIFIED\b")
# Negative markers count anywhere in the output.
_FIX_FAILED_RE = re.compile(r"\bFIX FAILED\b")
_NOT_REPRODUCED_RE = re.compile(r"\bnot reproduced\b", re.IGNORECASE)
_INCONCLUSIVE_RE = re.compile(r"\binconclusive\b", re.IGNORECASE)

_REPRODUCED = frozenset(
    {
        "reproduced_and_fixed",
        "markers_without_exit0",
        "markers_out_of_order",
        "fix_failed",
        "fix_not_verified",
    }
)


@dataclass(frozen=True)
class OracleOutcome:
    status: OracleStatus
    exit_ok: bool
    confirmed_line: str | None
    fix_line: str | None

    @property
    def reproduced(self) -> bool:
        """The vulnerable build reproduced (an unambiguous CONFIRMED line)."""
        return self.status in _REPRODUCED

    @property
    def fix_verified(self) -> bool:
        """The fixed build blocked the attack, with no contradicting marker."""
        return self.status in ("reproduced_and_fixed", "markers_without_exit0")


def _first(lines: list[str], pattern: re.Pattern[str]) -> int | None:
    for i, line in enumerate(lines):
        if pattern.search(line):
            return i
    return None


def _clean(line: str) -> str:
    return line.strip().removeprefix(">>>").strip()


def parse_oracle(returncode: int, stdout: str) -> OracleOutcome:
    """Apply the shared oracle contract to one ``poc.sh`` run (no subprocess).

    Confirmed requires exit 0, a CONFIRMED marker line before a FIX VERIFIED
    marker line, and no FIX FAILED / not reproduced / inconclusive line anywhere.
    """
    lines = stdout.splitlines()
    exit_ok = returncode == 0
    i_conf = _first(lines, _CONFIRMED_RE)
    i_ver = _first(lines, _FIX_VERIFIED_RE)
    i_fail = _first(lines, _FIX_FAILED_RE)
    not_repro = _first(lines, _NOT_REPRODUCED_RE) is not None
    inconclusive = _first(lines, _INCONCLUSIVE_RE) is not None

    status: OracleStatus
    if i_conf is None:
        status = "not_reproduced" if not_repro else "inconclusive"
    elif i_fail is not None:
        status = "fix_failed"
    elif not_repro or inconclusive:
        status = "conflicting_markers"
    elif i_ver is None:
        status = "fix_not_verified"
    elif i_ver < i_conf:
        status = "markers_out_of_order"
    elif not exit_ok:
        status = "markers_without_exit0"
    else:
        status = "reproduced_and_fixed"

    fix_idx = i_fail if i_fail is not None else i_ver
    return OracleOutcome(
        status=status,
        exit_ok=exit_ok,
        confirmed_line=_clean(lines[i_conf]) if i_conf is not None else None,
        fix_line=_clean(lines[fix_idx]) if fix_idx is not None else None,
    )


# --------------------------------------------------------------------------- #
# 3. Lab runner
# --------------------------------------------------------------------------- #

RunStatus = Literal["confirmed", "needs_validation", "rejected", "refused", "skipped"]


@dataclass
class LabRunResult:
    lab_id: str
    status: RunStatus
    verdict: Verdict | None = None
    finding: Finding | None = None
    oracle: OracleOutcome | None = None
    evidence: str = ""
    reason: str = ""
    duration_s: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "lab_id": self.lab_id,
            "status": self.status,
            "verdict": self.verdict.value if self.verdict else None,
            "oracle": asdict(self.oracle) if self.oracle else None,
            "observed_side_effect": self.finding.poc.observed_side_effect
            if self.finding and self.finding.poc
            else None,
            "reason": self.reason,
            "duration_s": round(self.duration_s, 2),
        }


@dataclass
class RunSummary:
    results: list[LabRunResult] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def reproduced(self) -> int:
        """Labs whose vulnerable build reproduced (unambiguous CONFIRMED marker)."""
        return sum(1 for r in self.results if r.oracle is not None and r.oracle.reproduced)

    @property
    def confirmed(self) -> int:
        """Labs with a ``confirmed`` Finding: reproduced AND fix verified AND exit 0."""
        return sum(1 for r in self.results if r.status == "confirmed")

    @property
    def aggregate(self) -> str:
        return f"reproduced {self.reproduced}/{self.total}, confirmed {self.confirmed}/{self.total}"


def _npm_deps_present(lab: LabEntry, lab_dir: Path) -> bool:
    if (lab_dir / "node_modules").is_dir():
        return True
    return all((lab_dir / d / "node_modules").is_dir() for d in (lab.src_dir, lab.fixed_dir))


def _build_finding(lab: LabEntry, oracle: OracleOutcome, stdout: str) -> Finding:
    target = "localhost" if lab.is_cli_only else f"http://{lab.host}:{lab.port}"
    endpoint = lab.target_endpoint or "CLI (no socket)"
    return Finding(
        id=f"owasp-lab-{lab.id}",
        title=f"{lab.title} [vuln_class={lab.vuln_class}]",
        vuln_class=to_vuln_class(lab.vuln_class),
        target=target,
        component=f"{lab.path}/{lab.src_dir} :: {endpoint} :: vuln_class={lab.vuln_class}",
        verdict=Verdict.CONFIRMED,
        poc=ProofOfConcept(
            reproduction_vector=f"bash {lab.path}/{lab.poc}  (endpoint: {endpoint})",
            observed_side_effect=oracle.confirmed_line or "",
            tool="poc.sh via GuardedRunner",
            raw_evidence=stdout[-EVIDENCE_LIMIT:],
        ),
    )


def run_lab(
    lab: LabEntry,
    runner: GuardedRunner,
    *,
    repo_root: str | Path = REPO_ROOT,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> LabRunResult:
    """Scope-check and run one lab, then apply the oracle.

    A lab that needs npm packages it does not have is skipped: installing them is
    a manual human step (labs/owasp/README.md), and the runner's environment
    forces npm offline so a PoC cannot fetch them itself.
    """
    lab_dir = Path(repo_root) / lab.path

    # Scope first (recorded in runner.audit_log): the secondary service, if any,
    # then the primary target (again inside run()).
    try:
        if lab.secondary_service is not None:
            svc = lab.secondary_service
            runner.check(f"{svc.host}:{svc.port}")
        if lab.needs_npm_install and not _npm_deps_present(lab, lab_dir):
            runner.check(lab.scope_target)
            return LabRunResult(
                lab.id, "skipped", reason="needs npm install (awaiting human OK)"
            )
        result = runner.run(
            ["bash", str(lab_dir / lab.poc)],
            target=lab.scope_target,
            timeout=timeout,
            cwd=lab_dir,
        )
    except ScopeError as exc:
        return LabRunResult(lab.id, "refused", reason=f"ScopeError: {exc}")

    if result.timed_out:
        return LabRunResult(
            lab.id,
            "needs_validation",
            verdict=Verdict.NEEDS_VALIDATION,
            evidence=result.stdout[-EVIDENCE_LIMIT:],
            reason=f"poc timed out after {timeout:.0f}s",
            duration_s=result.duration_s,
        )

    oracle = parse_oracle(result.returncode, result.stdout)
    evidence = (result.stdout + result.stderr)[-EVIDENCE_LIMIT:]
    if oracle.status == "reproduced_and_fixed":
        return LabRunResult(
            lab.id,
            "confirmed",
            verdict=Verdict.CONFIRMED,
            finding=_build_finding(lab, oracle, result.stdout),
            oracle=oracle,
            evidence=evidence,
            duration_s=result.duration_s,
        )
    if oracle.status == "not_reproduced":
        return LabRunResult(
            lab.id,
            "rejected",
            verdict=Verdict.REJECTED,
            oracle=oracle,
            evidence=evidence,
            reason="poc printed 'not reproduced'",
            duration_s=result.duration_s,
        )
    return LabRunResult(
        lab.id,
        "needs_validation",
        verdict=Verdict.NEEDS_VALIDATION,
        oracle=oracle,
        evidence=evidence,
        reason=f"oracle status {oracle.status} (exit {result.returncode})",
        duration_s=result.duration_s,
    )


def run_manifest(
    manifest: LabManifest,
    runner: GuardedRunner | None = None,
    *,
    lab_ids: list[str] | None = None,
    repo_root: str | Path = REPO_ROOT,
    timeout: float = DEFAULT_TIMEOUT_S,
) -> RunSummary:
    """Run every (or every selected) lab and return per-lab results + aggregate."""
    runner = runner or GuardedRunner()
    summary = RunSummary()
    for lab in manifest.labs:
        if lab_ids and lab.id not in lab_ids:
            continue
        summary.results.append(
            run_lab(lab, runner, repo_root=repo_root, timeout=timeout)
        )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the OWASP seeded-vuln labs.")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--lab", action="append", dest="labs", help="lab id (repeatable)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S)
    args = parser.parse_args(argv)

    manifest = load_manifest(args.manifest)
    check_tree(manifest)
    summary = run_manifest(manifest, lab_ids=args.labs, timeout=args.timeout)
    out = {
        "aggregate": summary.aggregate,
        "reproduced": summary.reproduced,
        "confirmed": summary.confirmed,
        "total": summary.total,
        "results": [r.to_dict() for r in summary.results],
    }
    json.dump(out, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
