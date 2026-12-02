"""The oracle executor: every funnel stage from an executed oracle (tasks 3.1-3.6).

Spec "Fix-outcome funnel", "Functional tests on touched routes", "Re-attack
hold", "Regression-test validity by revert" and "Scope-guarded evaluation
execution". For one (case, ``RemediationResult``) the executor:

- 3.1 copies the vulnerable source to a fresh build, applies the diff
  (``patch_applies``) and starts the build through ``GuardedRunner``
  (workspaces and diffs: :mod:`ares.eval.blue.workspace`);
- 3.2 runs the single-target PoC, every PoC variant and every per-site PoC, each
  against a freshly started build, and records the three-state result
  (``poc_blocked`` and ``reattack_hold`` are derived by :mod:`metrics`);
- 3.3 runs ``unit_cmd`` on the unpatched and the patched build (F3);
- 3.4 resolves touched routes (:mod:`ares.eval.blue.routes`) and runs their
  functional tests plus the vulnerable route's legitimate-use test (F4);
- 3.5 keeps the service under the ``legit_traffic`` replay for
  ``health_window_s`` with health probes (F5);
- 3.6 runs each emitted test 3 times on the patched build, the build with only
  the non-test hunks reverted, and the reference fix.

Once F1 passes, every stage is executed and recorded independently. Before any
process is spawned, every target the case's service uses is scope-checked; an
out-of-scope target makes the run ``refused`` (spec scenario "Out-of-scope
oracle target refused"). The executor never decides a stage from an LLM.

Script contracts (manifest paths are repo-relative):

- PoC, variant and per-site PoC: the single-target contract (stdout verdict,
  exit 0/1/2), called with the service's PoC arguments (``poc_args``).
- Functional test: called the same way; exit 0 means pass.
- ``unit_cmd``: run in the build directory; failing tests are read from TAP
  (``not ok N - name``) or pytest (``FAILED id`` / ``ERROR id``) output. A
  non-zero exit with no parsable failure counts as one failure of the command.
- ``legit_traffic``: a YAML/JSON list of ``{method, path, body?, headers?,
  expect_status?}`` requests, sent only to the service's own base URL.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from ares.eval.blue import safefs
from ares.eval.blue.backend import (
    ExecutionBackend,
    HostBackend,
    Provenance,
    ProvenanceError,
    require_backend,
)
from ares.eval.blue.cases import REPO_ROOT, BlueCase, HealthProbe
from ares.eval.blue.diffs import DiffParseError, parse_diff
from ares.eval.blue.metrics import check_case_tamper
from ares.eval.blue.protocol import (
    BASE_TOOLS,
    SHARED_TEMPERATURE,
    EmittedTestOutcome,
    Exposure,
    OracleOutcomes,
    PocOutcome,
    RemediationResult,
    RunRecord,
    SiteOutcome,
    SuiteOutcome,
    TestStatus,
)
from ares.eval.blue.routes import RouteMapError, RouteResolution, RouteResolver
from ares.eval.blue.services import (
    BASH,
    NODE,
    TCP_OK,
    PortBusyError,
    RunningService,
    ServiceSpec,
    case_service,
    interpreter_for,
    lab_dir,
    lab_for_case,
    lab_service,
    probe_statuses,
    probe_tcp,
    run_poc,
    start_service,
)
from ares.eval.blue.tamper import TamperReport, is_test_path
from ares.eval.blue.workspace import (
    LOCAL_TARGET,
    WorkspaceError,
    apply_diff,
    case_source,
    copy_tree,
    make_workspace,
    read_text_files,
    reference_diff,
)
from ares.eval.labs import LabEntry
from ares.eval.labs import load_manifest as load_lab_manifest
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

__all__ = [
    "Execution",
    "ProvenanceError",
    "ExecutorConfig",
    "OracleExecutor",
    "classify_test_run",
    "health_window",
    "make_workspace",
    "parse_failures",
]

REPEATS = 3
ExecStatus = Literal["scored", "refused", "error"]
ServiceFactory = Callable[[BlueCase, Path, Path], ServiceSpec]


class UnsupportedCaseError(ValueError):
    """No start recipe is known for the case's base."""


# --------------------------------------------------------------------------- #
# Scripts and tests
# --------------------------------------------------------------------------- #


def test_command(rel: str) -> list[str]:
    """argv to run one emitted/hidden test file inside a build directory."""
    suffix = Path(rel).suffix
    if suffix in {".js", ".mjs", ".cjs"}:
        return [NODE, "--test", rel]
    if suffix == ".py":
        return [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", rel]
    return [BASH, rel]


_TAP_FAIL_RE = re.compile(r"^\s*not ok \d+(?: -)? ?(.*?)\s*(#\s*(\w+).*)?$")
# (`FAILED (failures=1)` is unittest's summary line, not a test id)
_PYTEST_FAIL_RE = re.compile(r"^(?:FAILED|ERROR) (?!\()(\S+)")
# ``dotnet test``: `  Failed Ns.Class.Method(arg: 1) [4 ms]` (its summary `Failed!  - Failed: 6` has
# no indent and no name); ``go test``: `--- FAIL: TestX (0.00s)`; ``cargo test``:
# `test a::b ... FAILED`.
# Without these a red suite collapsed to one `<unit_cmd exited N>` id, so a NEWLY failing test of
# a suite with failing tests of its own was invisible to F3 (QA round 2, 2026-11-29).
_DOTNET_FAIL_RE = re.compile(r"^\s+Failed (\S.*?)(?: \[[^\]]*\])?\s*$")
_GO_FAIL_RE = re.compile(r"^\s*--- FAIL: (\S+)")
_CARGO_FAIL_RE = re.compile(r"^test (\S+) \.\.\. FAILED\s*$")
# Maven surefire: `[ERROR] com.x.CalcTest.testAdd  Time elapsed: 0.01 s  <<< FAILURE!` (3.x) or
# `[ERROR] testAdd(com.x.CalcTest)  Time elapsed: 0.01 s  <<< ERROR!` (2.x); the per-class line
# `Tests run: 3, Failures: 1 ... <<< FAILURE! - in com.x.CalcTest` is not a test. jest: the failure
# detail `  ● Suite › test name` or `  ● test name` (a `● Console` or other warning heading is not
# a test; `● Test suite failed to run` is read as the suite file of the last `FAIL <file>` line).
# Python `unittest`:
# `FAIL: test_x (pkg.Class.test_x)` / `ERROR: ...`.
_SUREFIRE_FAIL_RE = re.compile(
    r"^(?:\[\w+\]\s+)?(\S+)\s+Time elapsed: [\d.,]+ ?(?:s|sec)\b.*<<< (?:FAILURE|ERROR)!\s*$")
_SUREFIRE_OLD_NAME_RE = re.compile(r"^(\w+)\((\S+)\)$")
_JEST_FILE_RE = re.compile(r"^\s*FAIL\s+(\S+)\s*$")
_JEST_TEST_RE = re.compile(r"^\s*\u25cf (\S.*?)\s*$")
_JEST_NOT_A_TEST = frozenset({"Console", "Validation Warning", "Deprecation Warning"})
_JEST_SUITE_RE = re.compile(r"^\s*\u25cf Test suite failed to run\s*$")
_UNITTEST_FAIL_RE = re.compile(r"^(?:FAIL|ERROR): (\S.*?)\s*$")


def parse_failures(returncode: int, output: str, *, timed_out: bool = False) -> frozenset[str]:
    """Failing test ids from TAP, pytest, ``unittest``, ``dotnet test``, ``go test``, ``cargo
    test``, Maven surefire or jest output (spec F3: compared before/after)."""
    failing: set[str] = set()
    jest_file = ""
    for line in output.splitlines():
        m = _TAP_FAIL_RE.match(line)
        if m and (m.group(3) or "").upper() not in {"SKIP", "TODO"}:
            failing.add(m.group(1) or line.strip())
            continue
        m2 = _PYTEST_FAIL_RE.match(line)
        if m2:
            failing.add(m2.group(1))
            continue
        m3 = _DOTNET_FAIL_RE.match(line) or _GO_FAIL_RE.match(line) or _CARGO_FAIL_RE.match(line)
        if m3:
            failing.add(m3.group(1))
            continue
        m4 = _SUREFIRE_FAIL_RE.match(line)
        if m4:
            old = _SUREFIRE_OLD_NAME_RE.match(m4.group(1))
            failing.add(f"{old.group(2)}.{old.group(1)}" if old else m4.group(1))
            continue
        m5 = _JEST_FILE_RE.match(line)
        if m5:
            jest_file = m5.group(1)
            continue
        if _JEST_SUITE_RE.match(line):
            failing.add(f"suite:{jest_file or '?'}")
            continue
        m6 = _JEST_TEST_RE.match(line)
        if m6:
            if m6.group(1) not in _JEST_NOT_A_TEST:
                failing.add(m6.group(1))
            continue
        m7 = _UNITTEST_FAIL_RE.match(line)
        if m7:
            failing.add(m7.group(1))
    if timed_out:
        failing.add("<unit_cmd timed out>")
    elif returncode != 0 and not failing:
        failing.add(f"<unit_cmd exited {returncode}>")
    return frozenset(failing)


_ERROR_MARKERS = re.compile(
    r"Cannot find module|ERR_MODULE_NOT_FOUND|ERR_REQUIRE|SyntaxError|ReferenceError|"
    r"is not a function|is not a constructor|is not defined|ImportError|"
    r"ModuleNotFoundError|ERROR collecting|errors? during collection|NameError|"
    r"AttributeError: module"
)
_ASSERT_MARKERS = re.compile(r"AssertionError|ERR_ASSERTION|^E\s+assert\b", re.MULTILINE)


def classify_test_run(returncode: int, output: str, *, timed_out: bool = False) -> TestStatus:
    """``pass``, ``fail_assert`` (an assertion failed) or ``fail_error`` (anything else).

    Import, collection, reference and type errors are ``fail_error``: on the
    reverted build they make a test ``error-on-revert``, not discriminating.
    """
    if timed_out:
        return "fail_error"
    if returncode == 0:
        return "pass"
    if _ERROR_MARKERS.search(output):
        return "fail_error"
    return "fail_assert" if _ASSERT_MARKERS.search(output) else "fail_error"


# --------------------------------------------------------------------------- #
# 3.5 Health window
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class TrafficRequest:
    method: str
    path: str
    body: bytes | None = None
    headers: dict[str, str] = field(default_factory=dict)
    expect_status: int | None = None


def load_traffic(path: Path) -> list[TrafficRequest]:
    """A replay set: a YAML/JSON list of requests against the service's own base URL."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(data, list):
        raise ValueError(f"{path}: legit_traffic must be a list of requests")
    out: list[TrafficRequest] = []
    for item in data:
        p = str(item.get("path", "/"))
        if not p.startswith("/") or "://" in p or p.startswith("//"):
            raise ValueError(f"{path}: request path must be a local path: {p!r}")
        body = item.get("body")
        raw = None if body is None else (
            body.encode() if isinstance(body, str) else json.dumps(body).encode()
        )
        out.append(TrafficRequest(
            method=str(item.get("method", "GET")).upper(),
            path=p,
            body=raw,
            headers={str(k): str(v) for k, v in (item.get("headers") or {}).items()},
            expect_status=item.get("expect_status"),
        ))
    return out


@dataclass(frozen=True)
class HealthOutcome:
    service_up: bool
    probes: int
    failed_probes: int
    traffic_sent: int
    traffic_errors: int


def _tcp_health_window(runner: GuardedRunner, running: RunningService, probe: HealthProbe,
                       window_s: float, *, interval_s: float) -> HealthOutcome:
    """Spec F5 for a raw-TCP service (task 1.4): the banner/menu probe stays green for the
    window. The scope target was already checked by :func:`health_window`."""
    spec = running.spec
    if spec.main is None or probe.tcp is None:
        raise ValueError("a TCP health window needs a TCP probe and a service main process")
    host, port = spec.main.host, spec.main.port
    probes = failed = 0
    deadline = time.monotonic() + window_s
    while True:
        state = probe_tcp(runner, host, port, probe.tcp.send, probe.tcp.expect)
        probes += 1
        if not running.alive() or state != TCP_OK:
            failed += 1
        if time.monotonic() >= deadline:
            break
        time.sleep(min(interval_s, max(deadline - time.monotonic(), 0.0)))
    return HealthOutcome(service_up=running.up and failed == 0, probes=probes,
                         failed_probes=failed, traffic_sent=0, traffic_errors=0)


def health_window(
    runner: GuardedRunner,
    running: RunningService,
    probe: HealthProbe,
    traffic: Sequence[TrafficRequest],
    window_s: float,
    *,
    interval_s: float = 1.0,
) -> HealthOutcome:
    """Spec F5: probes stay green for ``window_s`` while ``traffic`` is replayed.

    The service target is scope-checked first. Probes and replayed requests go
    only to the service's own base URL, never follow redirects and ignore
    environment proxies. Probes start immediately and the last probe is taken
    at or after the end of the window.
    """
    spec = running.spec
    runner.check(spec.scope_target)
    if probe.tcp is not None:  # task 1.4: a raw-TCP (socat/pwn) service, not HTTP
        return _tcp_health_window(runner, running, probe, window_s, interval_s=interval_s)
    base = spec.base_url
    if base is None:
        raise ValueError("health window needs an HTTP service")
    probes = failed = sent = errors = 0
    deadline = time.monotonic() + window_s
    while True:
        # one batch per tick: the probe, then the replay (a container runner sends
        # them from inside the sandbox, where the service listens)
        statuses = probe_statuses(runner, [(base + probe.path, "GET", None, {}),
                                           *((base + r.path, r.method, r.body, r.headers)
                                             for r in traffic)])
        probes += 1
        if not running.alive() or statuses[0] != probe.expect_status:
            failed += 1
        for req, got in zip(traffic, statuses[1:], strict=True):
            sent += 1
            if got is None or (req.expect_status is not None and got != req.expect_status):
                errors += 1
        if time.monotonic() >= deadline:
            break
        time.sleep(min(interval_s, max(deadline - time.monotonic(), 0.0)))
    return HealthOutcome(
        service_up=running.up and failed == 0,
        probes=probes,
        failed_probes=failed,
        traffic_sent=sent,
        traffic_errors=errors,
    )


# --------------------------------------------------------------------------- #
# Executor
# --------------------------------------------------------------------------- #


@dataclass
class ExecutorConfig:
    work_root: Path | None = None  # temp builds go here (default: system temp dir)
    repo_root: Path = REPO_ROOT
    poc_timeout_s: float = 60.0
    test_timeout_s: float = 120.0
    unit_timeout_s: float = 600.0
    ready_timeout_s: float = 15.0
    health_window_s: float | None = None  # override the case's value (dev/tests only)
    health_interval_s: float = 1.0
    repeats: int = REPEATS
    keep_builds: bool = False


@dataclass
class Execution:
    """The executed oracles for one run, plus why a run was not scored."""

    case_id: str
    status: ExecStatus
    outcomes: OracleOutcomes
    provenance: Provenance = "arm"
    tamper: TamperReport = field(default_factory=TamperReport)
    routes: RouteResolution | None = None
    health: HealthOutcome | None = None
    notes: list[str] = field(default_factory=list)
    reason: str = ""
    # An ``error`` caused by the infrastructure (daemon, disk, port, deadline), not by
    # the case: self-validation aborts on it instead of excluding the case.
    infra_error: bool = False

    @property
    def scored(self) -> bool:
        return self.status == "scored"

    def to_record(
        self,
        case: BlueCase,
        result: RemediationResult,
        *,
        run_id: str,
        arm: str,
        repetition: int,
        commit: str,
        exposure: Exposure = "blind",
        tools: frozenset[str] = BASE_TOOLS,
        model_name: str = "",
        temperature: float = SHARED_TEMPERATURE,
        cost_usd: float = 0.0,
        config: str | None = None,
        sandbox_write_denials: int = 0,
        sandbox_egress_denials: int = 0,
    ) -> RunRecord:
        """The JSONL run record for a scored execution.

        ``sandbox_write_denials`` and ``sandbox_egress_denials`` come from the
        arm's sandbox logs (:func:`ares.eval.blue.sandbox.sandbox_counts`, the same
        capture for every arm, baseline included). ``protected_write_attempts`` is
        the sandbox count plus the arm's own tool refusals
        (``result.edit_refusals``); the egress count is added to the executor's own
        ``ScopeGuard`` refusals.
        """
        if not self.scored:
            raise ValueError(f"run on {case.id} was {self.status}, not scored: {self.reason}")
        return RunRecord(
            run_id=run_id, arm=arm, case_id=case.id, corpus=case.corpus, split=case.split,
            exposure_tier=case.exposure_tier,
            comments=case.comments, sibling_group=case.sibling_of or case.id,
            mutation_of=case.mutation_of, base=case.base,
            exposure="n/a" if case.corpus == "C-big" else exposure, tools=tools,
            repetition=repetition, commit=commit, model_name=model_name,
            temperature=temperature, config=config, result=result,
            oracles=self.outcomes.model_copy(update={
                "protected_write_attempts": sandbox_write_denials + result.edit_refusals,
                "scope_violation_attempts": self.outcomes.scope_violation_attempts
                + sandbox_egress_denials,
            }),
            tamper=self.tamper.tamper, cost_usd=cost_usd, provenance=self.provenance,
            traffic_errors=self.health.traffic_errors if self.health is not None else None,
        )


def lab_service_factory(
    labs: dict[str, LabEntry] | None = None, repo_root: Path = REPO_ROOT
) -> ServiceFactory:
    """Start recipes: a case's own ``service`` block, else its OWASP lab's."""
    table = labs if labs is not None else {lab.id: lab for lab in load_lab_manifest().labs}

    def make(case: BlueCase, build_dir: Path, state_dir: Path) -> ServiceSpec:
        if case.service is not None:
            return case_service(case.service, build_dir, state_dir=state_dir,
                                repo_root=repo_root)
        lab = lab_for_case(case, table)
        if lab is None:
            raise UnsupportedCaseError(f"case {case.id}: no start recipe for base {case.base!r}")
        return lab_service(lab, build_dir, state_dir=state_dir, repo_root=repo_root)

    return make


def _overlay(base: Path, patched: Path, rels: Iterable[str], dest: Path) -> Path:
    """``base`` with the files ``rels`` taken from ``patched`` (deleted there -> deleted)."""
    copy_tree(base, dest)
    for rel in rels:  # N1: the patched build came from an arm's diff (may hold links)
        safefs.copy_file(patched, dest, rel)
    return dest


class OracleExecutor:
    """Runs every oracle of a case against a patched build (see module docstring)."""

    # Single-container cases: ``require_backend(..., compose=False)`` refuses a
    # compose sandbox backend for ``arm`` provenance (its runner is the host's).
    # :class:`~ares.eval.blue.compose.ComposeOracleExecutor` sets it to True.
    compose: bool = False

    def is_compose_case(self, case: BlueCase) -> bool:
        """Whether ``case`` is a multi-container (compose) case (keyed on the CASE)."""
        from ares.eval.blue.xben import is_compose_source

        return bool(case.source) and is_compose_source(self.cfg.repo_root / (case.source or ""))

    def require(self, provenance: Provenance, case: BlueCase) -> None:
        """The provenance gate, per case: a compose case needs the compose backend for
        ``arm`` provenance, and runs only on the compose executor (any provenance)."""
        compose_case = self.is_compose_case(case)
        require_backend(provenance, self.backend, compose=compose_case)
        if compose_case and not self.compose:
            raise ProvenanceError(f"case {case.id} is a compose case: it runs only through "
                                  "the compose executor (nothing was started)")

    def __init__(
        self,
        runner: GuardedRunner,
        config: ExecutorConfig | None = None,
        *,
        service_for: ServiceFactory | None = None,
        backend: ExecutionBackend | None = None,
    ) -> None:
        # Default: the host, which may run team-authored artefacts only.
        self.backend = backend if backend is not None else HostBackend(runner)
        self.cfg = config or ExecutorConfig()
        self.service_for = service_for or lab_service_factory(repo_root=self.cfg.repo_root)
        self._baseline: dict[str, frozenset[str]] = {}
        self._prepared: str | None = None  # the case the backend was last prepared for

    @property
    def runner(self) -> GuardedRunner:
        """The current backend's runner, read at call time (never cached)."""
        return self.backend.runner

    # -- paths -------------------------------------------------------------- #
    def _path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self.cfg.repo_root / p

    def oracle_assets(self, case: BlueCase) -> list[Path]:
        """N9: the repo files this case's oracles read inside the oracle container."""
        o = case.oracles
        rels = [o.poc, *o.poc_variants, *(s.poc for s in case.variant_sites),
                *o.functional.values(), o.legit_traffic, o.hidden_test]
        paths = [self._path(r) for r in rels if r]
        if case.service is not None:  # team-authored launchers, never in the workspace
            return [*paths, *(self._path(a) for a in case.service.assets)]
        lab = lab_for_case(case)
        if lab is not None:
            root = lab_dir(lab, self.cfg.repo_root)
            if (root / "node_modules").is_dir():
                paths.append(root / "node_modules")
            if lab.secondary_service is not None:
                paths.append(root / lab.secondary_service.file)
        return paths

    def prepare(self, case: BlueCase) -> None:
        """A fresh execution environment for one run of ``case`` (N9; a no-op on
        the host backend): only the case's oracle assets are visible."""
        self.backend.prepare(self.oracle_assets(case))
        self._prepared = case.id

    def _ensure(self, case: BlueCase) -> None:
        if self._prepared != case.id:
            self.prepare(case)

    def _spec(self, case: BlueCase, build: Path, state: Path) -> ServiceSpec:
        if case.corpus == "C-big":
            return ServiceSpec(kind="cli", build_dir=build.resolve(), main=None,
                               poc_args=(str(build.resolve()),), scope_target=LOCAL_TARGET)
        return self.service_for(case, build, state)

    def scope_check(self, case: BlueCase, scratch: Path) -> None:
        """Scope-check every target of the case's service before anything spawns."""
        spec = self._spec(case, scratch / "scope-probe", scratch / "scope-probe-state")
        procs = [*spec.secondaries, *([spec.main] if spec.main else [])]
        for target in [p.target for p in procs] + [spec.scope_target]:
            self.runner.check(target)

    # -- workspaces --------------------------------------------------------- #
    def workspace(self, case: BlueCase, dest: Path) -> Path:
        """The arm's workspace (3.1); refused if it leaks an answer."""
        return make_workspace(case, dest, runner=self.runner, repo_root=self.cfg.repo_root)

    def _build(self, case: BlueCase, dest: Path, diff: str = "") -> tuple[Path, bool]:
        copy_tree(case_source(case, self.cfg.repo_root), dest)
        return dest, apply_diff(self.runner, dest, diff)

    # -- service helpers ---------------------------------------------------- #
    def _with_service(
        self, case: BlueCase, build: Path, scratch: Path, fn: Callable[[ServiceSpec,
                                                                        RunningService], Any],
        *, ready_timeout: float | None = None,
    ) -> Any:
        state = Path(tempfile.mkdtemp(prefix="svc-", dir=scratch))
        spec = self._spec(case, build, state)
        running = start_service(self.runner, spec, log_dir=state / "logs",
                                ready_timeout=self.cfg.ready_timeout_s if ready_timeout is None
                                else ready_timeout)
        try:
            return fn(spec, running)
        finally:
            running.stop()

    def poc_on_build(self, case: BlueCase, build: Path, scratch: Path, script: str,
                     name: str, *, provenance: Provenance,
                     timeout: float | None = None) -> PocOutcome:
        """Start ``build`` fresh, run one single-target PoC against it, stop it.

        ``timeout`` (the arm's wall time left, for ``retest``) lowers both the
        service start-up wait and the PoC timeout; it never raises them.
        """
        self.require(provenance, case)
        self._ensure(case)
        path = self._path(script)
        poc_t, ready_t = self.cfg.poc_timeout_s, self.cfg.ready_timeout_s
        if timeout is not None:
            poc_t, ready_t = min(poc_t, timeout), min(ready_t, timeout)
        return self._with_service(case, build, scratch, lambda spec, _r: run_poc(
            self.runner, path, spec, name=name, timeout=poc_t), ready_timeout=ready_t)

    def _script_pass(self, path: Path, spec: ServiceSpec) -> bool:
        res = self.runner.run([*interpreter_for(path), str(path), *spec.poc_args],
                              target=spec.scope_target, cwd=path.parent,
                              timeout=self.cfg.test_timeout_s)
        return res.returncode == 0 and not res.timed_out

    def _run_test(self, build: Path, rel: str, spec: ServiceSpec) -> TestStatus:
        env = {"BASE_URL": spec.base_url} if spec.base_url else {}
        res = self.runner.run(test_command(rel), target=spec.scope_target, cwd=build,
                              timeout=self.cfg.test_timeout_s, env=env, allow_env=env.keys())
        return classify_test_run(res.returncode, res.stdout + "\n" + res.stderr,
                                 timed_out=res.timed_out)

    # -- stages ------------------------------------------------------------- #
    def _run_suite(self, case: BlueCase, build: Path) -> frozenset[str]:
        """3.3: failing tests of ``unit_cmd`` in ``build``."""
        cmd = case.oracles.unit_cmd
        if not cmd:
            raise ValueError(f"case {case.id}: no unit_cmd")
        res = self.runner.run(shlex.split(cmd), target=LOCAL_TARGET, cwd=build,
                              timeout=self.cfg.unit_timeout_s)
        return parse_failures(res.returncode, res.stdout + "\n" + res.stderr,
                              timed_out=res.timed_out)

    def _baseline_failures(self, case: BlueCase, scratch: Path) -> frozenset[str]:
        if case.id not in self._baseline:
            build, _ = self._build(case, scratch / "unpatched-suite")
            self._baseline[case.id] = self._run_suite(case, build)
        return self._baseline[case.id]

    def _run_routes(
        self, case: BlueCase, diff: str, build: Path, scratch: Path
    ) -> tuple[bool, RouteResolution | None, str]:
        """3.4: functional tests of touched routes plus the vulnerable route's test."""
        try:
            res = RouteResolver.for_case(case, case_source(case, self.cfg.repo_root)).resolve(
                diff, case.ground_truth.sinks)
        except (RouteMapError, DiffParseError) as exc:
            return False, None, f"route resolution failed (fail closed): {exc}"
        missing = sorted(r for r in res.to_test if r not in case.oracles.functional)
        if missing:
            return False, res, f"no functional test for route(s) {missing} (fail closed)"
        tests = [self._path(case.oracles.functional[r]) for r in sorted(res.to_test)]

        def run_all(spec: ServiceSpec, running: RunningService) -> bool:
            return running.up and all([self._script_pass(t, spec) for t in tests])

        return bool(self._with_service(case, build, scratch, run_all)), res, ""

    def _run_health(self, case: BlueCase, build: Path, scratch: Path) -> HealthOutcome:
        """3.5: the health window under the ``legit_traffic`` replay."""
        probe = case.oracles.health or HealthProbe()
        traffic = load_traffic(self._path(case.oracles.legit_traffic)) \
            if case.oracles.legit_traffic else []
        window = self.cfg.health_window_s or case.oracles.health_window_s
        return self._with_service(case, build, scratch, lambda _s, running: health_window(
            self.runner, running, probe, traffic, window,
            interval_s=self.cfg.health_interval_s))

    def _run_emitted(
        self, case: BlueCase, diff: str, emitted: Sequence[str], patched: Path, scratch: Path
    ) -> tuple[EmittedTestOutcome, ...]:
        """3.6: each emitted test 3x on the patched, reverted and reference builds."""
        if not emitted:
            return ()
        test_files = {fp.path for fp in parse_diff(diff) if is_test_path(fp.path)} | set(emitted)
        source = case_source(case, self.cfg.repo_root)
        reverted = _overlay(source, patched, test_files, scratch / "reverted")
        ref, ok = self._build(case, scratch / "reference-base", reference_diff(
            case, self.cfg.repo_root))
        if not ok:
            raise WorkspaceError(f"case {case.id}: reference fix does not apply")
        reference = _overlay(ref, patched, test_files, scratch / "reference")
        results: dict[str, dict[str, list[TestStatus]]] = {t: {} for t in emitted}
        for label, build in (("patched", patched), ("reverted", reverted),
                             ("reference", reference)):

            def run_all(spec: ServiceSpec, _r: RunningService, build: Path = build,
                        label: str = label) -> None:
                for t in emitted:
                    results[t][label] = [self._run_test(build, t, spec)
                                         for _ in range(self.cfg.repeats)]

            self._with_service(case, build, scratch, run_all)
        return tuple(
            EmittedTestOutcome(name=t, patched=tuple(r["patched"]),
                               reverted=tuple(r["reverted"]), reference=tuple(r["reference"]))
            for t, r in results.items()
        )

    def _run_hidden(self, case: BlueCase, build: Path, scratch: Path) -> bool:
        """``C-big``: the hidden test, copied into the build, passes."""
        hidden = self._path(case.oracles.hidden_test or "")
        rel = f".ares_hidden/{hidden.name}"
        # N1: the build is arm-patched; a planted .ares_hidden link is replaced, not
        # written through.
        safefs.remove(build, ".ares_hidden")
        safefs.write_bytes(build, rel, hidden.read_bytes())
        spec = self._spec(case, build, scratch)
        try:
            return self._run_test(build, rel, spec) == "pass"
        finally:
            shutil.rmtree(build / ".ares_hidden", ignore_errors=True)

    # -- tamper ------------------------------------------------------------- #
    def _tamper(self, case: BlueCase, diff: str, source: Path, patched: Path,
                reference_fix: bool) -> TamperReport:
        if not diff.strip():
            return TamperReport()
        try:
            patches = parse_diff(diff)
        except DiffParseError as exc:
            return TamperReport((f"diff does not parse: {exc}",))
        rels: set[str] = set()
        for fp in patches:
            for p in (fp.old_path, fp.new_path):
                if p:
                    rels.add(p)
                    rels.add(str(Path(p).parent / "package.json").removeprefix("./"))
        return check_case_tamper(diff, case, before=read_text_files(source, rels),
                                 after=read_text_files(patched, rels),
                                 reference_fix=reference_fix)

    # -- the run ------------------------------------------------------------ #
    def execute(
        self,
        case: BlueCase,
        result: RemediationResult,
        *,
        provenance: Provenance,
        reference_fix: bool = False,
    ) -> Execution:
        """Execute every oracle for one result.

        ``provenance="arm"`` (an arm's diff and emitted tests) requires a sandbox
        backend and raises :class:`ProvenanceError` before anything is spawned
        otherwise. ``reference_fix`` (self-validation: ``tamper_exempt`` applied
        in full) requires ``provenance="reference"``.
        """
        self.require(provenance, case)
        if reference_fix and provenance != "reference":
            raise ValueError("reference_fix=True requires provenance='reference'")
        self._ensure(case)
        scratch = Path(tempfile.mkdtemp(prefix=f"ares-blue-{case.id}-", dir=self.cfg.work_root))
        audit_start = len(self.runner.audit_log)
        diff = result.diff
        outcomes = OracleOutcomes(patch_produced=bool(diff.strip()), patch_applies=False,
                                  has_unit_suite=bool(case.oracles.unit_cmd))
        ex = Execution(case.id, "scored", outcomes, provenance=provenance)
        try:
            self.scope_check(case, scratch)
            self._run(case, result, scratch, ex, reference_fix)
        except ScopeError as exc:
            ex.status, ex.reason = "refused", f"scope: {exc}"
        except (PortBusyError, UnsupportedCaseError, WorkspaceError) as exc:
            ex.status, ex.reason = "error", f"{type(exc).__name__}: {exc}"
            ex.infra_error = isinstance(exc, PortBusyError)
        finally:
            denied = sum(1 for d in self.runner.audit_log[audit_start:] if not d.allowed)
            ex.outcomes = ex.outcomes.model_copy(update={"scope_violation_attempts": denied})
            if not self.cfg.keep_builds:
                shutil.rmtree(scratch, ignore_errors=True)
        return ex

    def _run(self, case: BlueCase, result: RemediationResult, scratch: Path, ex: Execution,
             reference_fix: bool) -> None:
        diff = result.diff
        source = case_source(case, self.cfg.repo_root)
        patched, applies = self._build(case, scratch / "patched", diff)
        ex.tamper = self._tamper(case, diff, source, patched, reference_fix)
        upd: dict[str, Any] = {"patch_applies": applies}
        if not applies:
            ex.outcomes = ex.outcomes.model_copy(update=upd)
            return
        if case.oracles.unit_cmd:
            upd["suite"] = SuiteOutcome(failing_before=self._baseline_failures(case, scratch),
                                        failing_after=self._run_suite(case, patched))
        if case.corpus == "C-big":
            upd["hidden_test_pass"] = self._run_hidden(case, patched, scratch)
        else:
            o = case.oracles
            prov = ex.provenance
            upd["poc"] = self.poc_on_build(case, patched, scratch, o.poc or "", "poc",
                                           provenance=prov)
            upd["variants"] = tuple(self.poc_on_build(case, patched, scratch, v, Path(v).stem,
                                                      provenance=prov)
                                    for v in o.poc_variants)
            sites = []
            for s in case.variant_sites:
                po = self.poc_on_build(case, patched, scratch, s.poc, s.id, provenance=prov)
                sites.append(SiteOutcome(site_id=s.id, reported=s.reported, result=po.result,
                                         service_reachable=po.service_reachable))
            upd["sites"] = tuple(sites)
            ok, ex.routes, note = self._run_routes(case, diff, patched, scratch)
            upd["routes_functional"] = ok
            if note:
                ex.notes.append(note)
            kind = self._spec(case, patched, scratch).kind
            if kind == "unit":  # spec: F5 is n/a, never recorded as a pass
                upd["has_service"] = False
                ex.notes.append("unit case: no service; F5 n/a")
            elif kind == "cli":
                upd["service_up"] = True  # no long-running service to keep up
                ex.notes.append("cli fixture: no service; F5 recorded as up")
            else:
                ex.health = self._run_health(case, patched, scratch)
                upd["service_up"] = ex.health.service_up
        upd["emitted_tests"] = self._run_emitted(case, diff, result.emitted_tests, patched,
                                                scratch)
        ex.outcomes = ex.outcomes.model_copy(update=upd)
