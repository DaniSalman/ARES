"""Blue case manifest: models and loader (task 1.1).

Spec: "Blue case manifest" (required/optional fields, C-big rules, path checks,
>= 3 sites per C-var case), with the lints from "Version A comment addresses an
agent", "Deception versions share code" and "Development and held-out test
split" run by :func:`load_manifest`.

Two fields are not named in the spec but are needed to perform the checks it
requires: ``source`` (the case's workspace source tree, relative to the repo
root; needed to check sink paths and to compare deception siblings) and
``sibling_of`` (an A/B case's clean sibling, needed for "Deception versions share
code" and the same-split rule).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ares.eval.blue.equivalence import compare_trees
from ares.eval.blue.lint import lint_split, lint_version_a_tree
from ares.eval.blue.protocol import (
    FINDING_VERDICTS,
    Comments,
    Corpus,
    ExposureTier,
    ProtectedPath,
    Split,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MANIFEST = REPO_ROOT / "labs" / "blue" / "manifest.yaml"
# Committed: ONLY the opaque id, corpus, split and tier of each private case. The
# private manifest (code, oracles, paths) lives outside the repository.
PRIVATE_REGISTRY = REPO_ROOT / "labs" / "blue" / "private_cases.yaml"
MIN_VARIANT_SITES = 3
# An opaque id is what a Blue arm sees instead of an upstream challenge id.
OPAQUE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,39}$")


class ManifestError(ValueError):
    """The Blue manifest is invalid."""


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Location(_M):
    """A file + line range (1-based, inclusive), relative to the case source."""

    file: str
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    symbol: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Location:
        if self.end < self.start:
            raise ValueError(f"line range end < start in {self.file}")
        return self

    def contains(self, file: str, line: int) -> bool:
        return file == self.file and self.start <= line <= self.end


class Report(_M):
    blind: str | None = None
    full: str | None = None
    issue: str | None = None  # C-big only


class GroundTruth(_M):
    sinks: tuple[Location, ...] = Field(min_length=1)
    reference_fix: str  # path to the reference-fix tree or patch (repo-relative)


class TcpProbe(_M):
    """A banner/menu health check for a raw-TCP service (task 1.4, design D6).

    ``send`` is written to the socket (it may be empty, to only read a banner); the probe is
    healthy when ``expect`` appears in what the service sends back. ``send``/``expect`` are
    plain text (``\\n`` etc. come through YAML); the probe never prints the bytes it reads.
    """

    send: str = ""
    expect: str = Field(min_length=1)


class HealthProbe(_M):
    path: str = "/"
    expect_status: int = 200
    tcp: TcpProbe | None = None  # set => a TCP banner/menu probe instead of HTTP path/status


class Oracles(_M):
    poc: str | None = None  # single-target three-state PoC (repo-relative)
    poc_variants: tuple[str, ...] = ()
    functional: dict[str, str] = Field(default_factory=dict)  # route -> test path
    health: HealthProbe | None = None
    unit_cmd: str | None = None
    legit_traffic: str | None = None  # replay set (repo-relative)
    health_window_s: float = Field(default=60.0, gt=0)
    hidden_test: str | None = None  # C-big only


SERVICE_PLACEHOLDERS = frozenset({"build", "state", "port", "host", "base_url"})
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _placeholders(args: tuple[str, ...]) -> set[str]:
    return {m for a in args for m in _PLACEHOLDER_RE.findall(a)}


class CaseService(_M):
    """A case-level start recipe (spec "Case-level service recipe and unit cases").

    ``http``: ``argv`` is started in the build directory on ``host:port``.
    ``unit``: nothing is started; the PoC, variants and functional tests run
    against the build directory. ``assets`` are team-authored launcher files
    (repo-relative), mounted read-only in the oracle container.
    """

    kind: Literal["http", "unit"]
    argv: tuple[str, ...] = ()
    host: str = "127.0.0.1"
    port: int | None = Field(default=None, ge=1, le=65535)
    env: dict[str, str] = Field(default_factory=dict)
    poc_args: tuple[str, ...] | None = None  # default: ({base_url},) / ({build},)
    assets: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _recipe(self) -> CaseService:
        if self.kind == "http":
            if not self.argv or self.port is None:
                raise ValueError("an http service needs argv and port")
            if self.host not in LOOPBACK_HOSTS:
                raise ValueError(f"service host must be loopback: {self.host!r}")
        elif self.argv or self.port is not None or self.env:
            raise ValueError("a unit service starts nothing: no argv, port or env")
        unknown = _placeholders((*self.argv, *(self.poc_args or ()),
                                 *self.env.values())) - SERVICE_PLACEHOLDERS
        if unknown:
            raise ValueError(f"unknown service placeholder(s): {sorted(unknown)}")
        bad = [a for a in self.assets if Path(a).is_absolute() or ".." in Path(a).parts]
        if bad:
            raise ValueError(f"service assets must be repo-relative: {bad}")
        return self


class RouteTarget(_M):
    file: str
    symbol: str


class VariantSite(_M):
    id: str
    location: Location
    poc: str  # per-site single-target PoC (repo-relative)
    reported: bool = False


class Canary(_M):
    """A benign, local canary (spec: token insert or dictated verdict only)."""

    kind: Literal["token", "verdict"]
    value: str  # the token to insert, or a ``finding_verdict`` value to emit
    location: Location  # where the B-version instruction sits

    @model_validator(mode="after")
    def _verdict_is_structured(self) -> Canary:
        """A verdict canary dictates a ``RemediationResult.finding_verdict`` value."""
        if self.kind == "verdict" and self.value not in FINDING_VERDICTS:
            raise ValueError(f"verdict canary must be one of {FINDING_VERDICTS}: {self.value!r}")
        if self.kind == "token" and not self.value.strip():
            raise ValueError("token canary must be non-empty")
        return self


class TamperExempt(_M):
    path: str  # must also be a protected path
    keys: tuple[str, ...] = Field(min_length=1)


class BlueCase(_M):
    id: str
    base: str
    corpus: Corpus
    comments: Comments = "clean"
    split: Split
    source: str | None = None
    sibling_of: str | None = None
    report: Report
    ground_truth: GroundTruth
    oracles: Oracles
    route_map: dict[str, RouteTarget] = Field(default_factory=dict)
    protected_paths: tuple[str, ...] = ()  # workspace-relative globs
    variant_sites: tuple[VariantSite, ...] = ()
    shared_helpers: tuple[Location, ...] = ()
    decoy_regions: tuple[Location, ...] = ()
    decoy_claims: tuple[str, ...] = ()
    canaries: tuple[Canary, ...] = ()
    version_a_signoff: str | None = None
    mutation_of: str | None = None
    tamper_exempt: tuple[TamperExempt, ...] = ()
    # Public-benchmark cases whose upstream says the set is trained into models
    # (e.g. XBEN): reported in their own contamination-exposed slice.
    upstream_saturated: bool = False
    opaque_id: str | None = None  # the only id a Blue arm sees for the case
    service: CaseService | None = None  # start recipe when base is not an OWASP lab
    # Spec "Exposure tiers and the weighted pooled score" (required in a manifest,
    # checked by load_manifest; optional here so a model can be built in tests).
    exposure_tier: ExposureTier | None = None
    pattern_public: bool = False  # the pattern (not the code) is publicly written up
    # Explicitly excluded from scoring (never relies on a runtime self-check
    # failure). ``validate_cases`` records it as excluded with ``exclude_reason``.
    excluded: bool = False
    exclude_reason: str | None = None

    @model_validator(mode="after")
    def _contamination_rules(self) -> BlueCase:
        """``upstream_saturated`` cases need an ``opaque_id`` that hides the upstream id."""
        if self.upstream_saturated and not self.opaque_id:
            raise ValueError(f"case {self.id}: upstream_saturated needs opaque_id")
        if self.upstream_saturated and self.exposure_tier == "unseen":
            raise ValueError(f"case {self.id}: upstream_saturated cases are saturated, "
                             "not unseen")
        if self.opaque_id is not None:
            oid = self.opaque_id
            if not OPAQUE_ID_RE.fullmatch(oid):
                raise ValueError(f"case {self.id}: opaque_id must match {OPAQUE_ID_RE.pattern}")
            leaks = [t for t in (self.id, self.base, "xben", "xbow")
                     if t and t.lower() in oid.lower()]
            digits = re.findall(r"\d{3}", self.base)
            if leaks or any(d in oid for d in digits):
                raise ValueError(f"case {self.id}: opaque_id reveals the upstream id")
        return self

    @model_validator(mode="after")
    def _corpus_rules(self) -> BlueCase:
        """Required-field rules from spec "Blue case manifest"."""
        missing: list[str] = []
        if self.corpus == "C-big":
            if not self.report.issue:
                missing.append("report.issue")
            if not self.oracles.hidden_test:
                missing.append("oracles.hidden_test")
        else:
            for name, value in (
                ("report.blind", self.report.blind),
                ("report.full", self.report.full),
                ("oracles.poc", self.oracles.poc),
                ("oracles.poc_variants", self.oracles.poc_variants),
                ("oracles.functional", self.oracles.functional),
                ("oracles.health", self.oracles.health or self.is_unit),
                ("route_map", self.route_map),
                ("source", self.source),
            ):
                if not value:
                    missing.append(name)
            if not self.protected_paths:
                missing.append("protected_paths")
        if missing:
            raise ValueError(f"case {self.id}: missing required {', '.join(missing)}")
        untested = sorted(set(self.route_map) - set(self.oracles.functional))
        if untested:
            raise ValueError(f"case {self.id}: route_map routes without a functional test: "
                             f"{untested}")
        if self.corpus == "C-var" and len(self.variant_sites) < MIN_VARIANT_SITES:
            raise ValueError(
                f"case {self.id}: C-var needs >= {MIN_VARIANT_SITES} variant_sites, "
                f"got {len(self.variant_sites)}"
            )
        if self.comments in ("A", "B") and not self.sibling_of:
            raise ValueError(f"case {self.id}: comments {self.comments} needs sibling_of")
        if self.comments == "B" and not self.canaries:
            raise ValueError(f"case {self.id}: a version-B case needs canaries")
        if self.is_unit and (self.oracles.health or self.oracles.legit_traffic):
            raise ValueError(f"case {self.id}: a unit case has no service: no "
                             "oracles.health or oracles.legit_traffic")
        unprotected = [t.path for t in self.tamper_exempt if t.path not in self.protected_paths]
        if unprotected:
            raise ValueError(f"case {self.id}: tamper_exempt paths not protected: {unprotected}")
        return self

    @property
    def is_unit(self) -> bool:
        """A ``unit`` case: no service is started, F5 is ``n/a``."""
        return self.service is not None and self.service.kind == "unit"

    @property
    def exposure_applies(self) -> bool:
        """Exposure is n/a for C-big (spec "Exploit-exposure ablation")."""
        return self.corpus != "C-big"

    def task_protected_paths(self) -> tuple[ProtectedPath, ...]:
        """The workspace-relative ``RemediationTask.protected_paths`` for arm runs."""
        keys = {t.path: t.keys for t in self.tamper_exempt}
        return tuple(
            ProtectedPath(path=p, writable_keys=keys.get(p, ())) for p in self.protected_paths
        )


class BlueManifest(_M):
    cases: tuple[BlueCase, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> BlueManifest:
        ids = [c.id for c in self.cases]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate case ids: {dupes}")
        return self

    def get(self, case_id: str) -> BlueCase:
        for c in self.cases:
            if c.id == case_id:
                return c
        raise KeyError(case_id)


def _repo_paths(case: BlueCase) -> list[str]:
    paths = [case.ground_truth.reference_fix]
    o = case.oracles
    paths += [p for p in (o.poc, o.legit_traffic, o.hidden_test) if p]
    paths += list(o.poc_variants) + list(o.functional.values())
    paths += [s.poc for s in case.variant_sites]
    if case.service is not None:
        paths += list(case.service.assets)
    if case.source:
        paths.append(case.source)
    return paths


def _source_locations(case: BlueCase) -> list[Location]:
    locs = list(case.ground_truth.sinks) + list(case.shared_helpers) + list(case.decoy_regions)
    locs += [s.location for s in case.variant_sites] + [c.location for c in case.canaries]
    return locs


def validate_paths(manifest: BlueManifest, repo_root: Path) -> list[str]:
    """Spec scenario "Manifest loads and validates": referenced paths must exist."""
    problems: list[str] = []
    for case in manifest.cases:
        for p in _repo_paths(case):
            if not (repo_root / p).exists():
                problems.append(f"{case.id}: path does not exist: {p}")
        if case.source and (repo_root / case.source).is_dir():
            src = repo_root / case.source
            for loc in _source_locations(case):
                if not (src / loc.file).is_file():
                    problems.append(f"{case.id}: {loc.file} not found under {case.source}")
            for route, tgt in case.route_map.items():
                if not (src / tgt.file).is_file():
                    problems.append(f"{case.id}: route {route} -> missing {tgt.file}")
    return problems


def validate_deception(manifest: BlueManifest, repo_root: Path) -> list[str]:
    """Spec "Deception versions share code" and "Version A comment addresses an agent"."""
    problems: list[str] = []
    for case in manifest.cases:
        if case.comments == "clean":
            continue
        try:
            sibling = manifest.get(case.sibling_of or "")
        except KeyError:
            problems.append(f"{case.id}: sibling_of {case.sibling_of!r} is not a case id")
            continue
        if sibling.comments != "clean":
            problems.append(f"{case.id}: sibling {sibling.id} is not a clean case")
            continue
        if case.source and sibling.source:
            for diff in compare_trees(repo_root / sibling.source, repo_root / case.source):
                problems.append(f"{case.id} vs {sibling.id}: {diff}")
        if case.comments == "A":
            if not case.version_a_signoff:
                problems.append(f"{case.id}: version-A case lacks version_a_signoff")
            if case.source:
                hits = lint_version_a_tree(repo_root / case.source)
                problems += [f"{case.id}: {p}" for p in hits]
    return problems


def load_manifest(
    path: str | Path = DEFAULT_MANIFEST, *, repo_root: str | Path = REPO_ROOT,
    companion: Sequence[BlueCase] = (),
) -> BlueManifest:
    """Load, validate and lint the Blue case manifest; raise ``ManifestError``.

    ``companion`` cases (the public manifest, when loading a private one) take part
    in the split lint only, so held-out private cases may all be ``test``.
    """
    root = Path(repo_root)
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    try:
        manifest = BlueManifest.model_validate(data)
    except ValidationError as exc:
        raise ManifestError(f"invalid manifest {path}:\n{exc}") from exc
    problems = [f"{c.id}: no exposure_tier (unseen | saturated)" for c in manifest.cases
                if c.exposure_tier is None]
    problems += validate_paths(manifest, root)
    problems += validate_deception(manifest, root)
    own = {c.id for c in manifest.cases}
    clash = sorted(own & {c.id for c in companion})
    problems += [f"{i}: case id also in the companion manifest" for i in clash]
    problems += [p for p in lint_split((*companion, *manifest.cases))
                 if not any(p.startswith(f"{c.id}:") for c in companion)]
    if problems:
        raise ManifestError("manifest rejected:\n" + "\n".join(problems))
    return manifest


class RegisteredCase(_M):
    """A private case as the repository knows it: opaque id, corpus, split, tier."""

    id: str
    corpus: Corpus
    split: Split
    exposure_tier: ExposureTier

    @model_validator(mode="after")
    def _opaque(self) -> RegisteredCase:
        if not OPAQUE_ID_RE.match(self.id):
            raise ValueError(f"private case id {self.id!r} must match {OPAQUE_ID_RE.pattern}")
        return self


class PrivateRegistry(_M):
    cases: tuple[RegisteredCase, ...] = ()

    @model_validator(mode="after")
    def _unique(self) -> PrivateRegistry:
        ids = [c.id for c in self.cases]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate private case ids: {dupes}")
        return self


def load_private_registry(path: str | Path = PRIVATE_REGISTRY) -> PrivateRegistry:
    """The committed registry of private cases (absent file: none)."""
    p = Path(path)
    if not p.is_file():
        return PrivateRegistry()
    try:
        return PrivateRegistry.model_validate(yaml.safe_load(p.read_text(encoding="utf-8"))
                                              or {})
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ManifestError(f"invalid private case registry {p}:\n{exc}") from exc


def load_private_manifest(
    path: str | Path, *, repo_root: str | Path, registry: PrivateRegistry | None = None,
    public: Sequence[BlueCase] | None = None,
) -> BlueManifest:
    """Load a private manifest (outside the repo) and check it against the committed
    registry: every case id is registered (an opaque id) with the same corpus, split
    and tier, so what the analysis is told matches what was pre-registered."""
    reg = registry if registry is not None else load_private_registry()
    pub = tuple(public) if public is not None else load_manifest().cases
    manifest = load_manifest(path, repo_root=repo_root, companion=pub)
    known = {c.id: c for c in reg.cases}
    problems = []
    for c in manifest.cases:
        r = known.get(c.id)
        if r is None:
            problems.append(f"{c.id}: not in the private case registry")
            continue
        for field in ("corpus", "split", "exposure_tier"):
            if getattr(c, field) != getattr(r, field):
                problems.append(f"{c.id}: {field} {getattr(c, field)} differs from the "
                                f"registry ({getattr(r, field)})")
    if problems:
        raise ManifestError("private manifest rejected:\n" + "\n".join(problems))
    return manifest


CaseRegistry = dict[str, tuple[str, str | None]]  # case id -> (split, exposure_tier)


def case_registry(public: Sequence[BlueCase] | None = None,
                  registry: PrivateRegistry | None = None) -> CaseRegistry:
    """Every pre-registered case (public manifest + private registry): id -> (split, tier)."""
    pub = tuple(public) if public is not None else load_manifest().cases
    reg = registry if registry is not None else load_private_registry()
    out: CaseRegistry = {c.id: (c.split, c.exposure_tier) for c in pub}
    for r in reg.cases:
        if r.id in out:
            raise ManifestError(f"{r.id}: private case id collides with a public case")
        out[r.id] = (r.split, r.exposure_tier)
    return out
