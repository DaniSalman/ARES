"""Live driver for XBEN cases: online base prebuild, offline start/probe/teardown.

Change ``add-xben-remediation-cases`` (tasks 1.6 and 2.x). A thin layer over the
primitives in :mod:`ares.eval.blue.xben` and :mod:`ares.eval.blue.compose`: it
re-implements neither rendering, nor building, nor pinning. Docker runs only through
the backend's scope-checked runner, and only for ``reference`` provenance by default
(our ``upstream/`` and ``fixed/``).

- :func:`prebuild_case`: the one-time ONLINE step. It is
  :func:`ares.eval.blue.compose.prebuild` (the single implementation: pulls the base
  images, builds every service of the case's trees, records each base image's id,
  registry digests and platform) behind the provenance gate, with a scratch
  directory. The CLI then merges the result into the tracked lock
  ``labs/xben/base-images.lock.json`` and the machine-local
  ``eval-out/compose-base-pins.json``
  (:func:`ares.eval.blue.compose.record_prebuild`) and writes the fuller JSON record
  (:func:`merge_record`).
- ``pins`` (CLI, offline): rebuilds the machine-local pins file from the lock by
  inspecting the local images; it fails closed if a local image's registry digest
  differs from the lock.
- :func:`start_check_teardown`: the per-run OFFLINE step. Renders one loopback-only
  compose file with a fresh flag, builds and starts it, health-waits on the loopback
  port, reads the flag back out of band (proof 2b plumbing) and always tears down,
  the rendered file and the scratch directory included.

- :func:`run_proof_gate` (``gate``, live): the five-proof gate's proofs 1, 2, 2b and 3, three
  times each, through the SCORED path (``selfcheck.self_validate`` over a
  ``ComposeOracleExecutor``, on the case that :func:`ares.eval.blue.xben_case.build_blue_case`
  builds), not the lighter :func:`run_start_check`. Each repetition is a fresh flag and a fresh
  build. The outcomes are recorded as the JSON that
  :func:`ares.eval.blue.xben.render_verification` renders; :func:`record_proof4` (``proof4``)
  adds the Logic Validator's verdict separately.

Run flags live only in the rendered compose file (mode 0600, deleted at teardown) and
in memory. They are never put on an argv, printed or returned; every message that
leaves this module goes through :func:`~ares.eval.blue.compose.redact`, which runs on
the WHOLE text before it is cut down.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ares.eval.blue.backend import ExecutionBackend, Provenance, require_backend
from ares.eval.blue.cases import REPO_ROOT, BlueCase
from ares.eval.blue.compose import (
    ASSET_REMOVED_REASON,
    BASE_LOCK,
    CLI_ERRORS,
    DEFAULT_EDGE_IMAGE,
    EDGE_SCRIPT,
    XBEN_ROOT,
    ComposeOracleExecutor,
    ComposeSandboxBackend,
    PrebuildError,
    PrebuildResult,
    check_lock_target,
    compose_case_files,
    derive_pins,
    docker_toolchain,
    load_pins,
    load_upstream_cfg,
    loopback_backend,
    new_project,
    prebuild,
    record_prebuild,
    redact,
    redacted_tail,
)
from ares.eval.blue.oracles import Execution, ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import OracleOutcomes, PocOutcome, SiteOutcome
from ares.eval.blue.sandbox import SandboxError
from ares.eval.blue.selfcheck import SelfCheck, self_validate
from ares.eval.blue.xben import (
    REPEATED_PROOFS,
    REPEATS,
    ComposeServiceSpec,
    XbenCase,
    XbenDocker,
    XbenError,
    fresh_flag,
    load_lock,
    proof_status,
    render_compose,
    write_json,
    write_rendered,
)
from ares.eval.blue.xben_case import build_blue_case

TREES = ("upstream", "fixed")
HEALTH_ATTEMPTS = 30
HEALTH_INTERVAL_S = 2.0
HEALTH_CURL_TIMEOUT_S = 5
TAIL = 600  # characters of docker output kept in a failure note


def _scratch(given: Path | None, prefix: str) -> tuple[Path, bool]:
    """``(directory, we created it)``: the rendered compose files (they hold run flags)
    live here, in a private temporary directory unless the caller gives one."""
    if given is None:
        return Path(tempfile.mkdtemp(prefix=prefix)), True
    given.mkdir(parents=True, exist_ok=True)
    return given, False


def _note(x: XbenDocker, step: str, *flags: str) -> str:
    """One redacted line about the last docker result of a failed ``step``.

    The output is redacted whole and THEN cut to the last :data:`TAIL` characters: a cut
    taken first can run through ``FLAG{<hex>}`` and leave its hex body, which no
    longer matches any flag pattern."""
    res = x.last
    if res is None:
        return f"{step} failed"
    why = "timed out" if res.timed_out else f"exit {res.returncode}"
    text = redacted_tail((res.stderr or res.stdout or "").strip(), TAIL, *flags)
    return redact(f"{step} failed ({why}): {text}", *flags, strict=True).strip()


# --------------------------------------------------------------------------- #
# Prebuild (online, once): compose.prebuild, behind the provenance gate
# --------------------------------------------------------------------------- #


def prebuild_case(case_dir: Path, backend: ExecutionBackend, *, online: bool = True,
                  trees: Sequence[str] = TREES, scratch: Path | None = None,
                  pins: Mapping[str, str] | None = None,
                  edge_image: str = DEFAULT_EDGE_IMAGE, edge_script: Path = EDGE_SCRIPT,
                  provenance: Provenance = "reference") -> PrebuildResult:
    """The one-time base prebuild of a case: its ``upstream/`` and ``fixed/`` trees.

    :func:`ares.eval.blue.compose.prebuild` does the work (``pins`` lets it skip pulling
    a base image that is already pinned and present); this adds the provenance gate
    before anything is read or run, and a private scratch directory that is always
    removed. Raises :class:`~ares.eval.blue.compose.PrebuildError` if any step fails."""
    require_backend(provenance, backend, compose=True)
    root, own = _scratch(scratch, "ares-cbx-prebuild-")
    try:
        return prebuild(backend, case_dir, root, provenance=provenance, trees=trees,
                        online=online, pins=pins, edge_image=edge_image,
                        edge_script=edge_script)
    finally:
        if own:
            shutil.rmtree(root, ignore_errors=True)


def merge_record(path: Path, result: PrebuildResult) -> None:
    """Merge a case's full prebuild record (digests, built ids, toolchain) by XBEN id."""
    data: dict[str, Any] = {}
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    data[result.xben_id] = result.as_json()
    write_json(path, data)


# --------------------------------------------------------------------------- #
# Start, health-wait, out-of-band flag probe, teardown (offline, per run)
# --------------------------------------------------------------------------- #


@dataclass
class StartCheck:
    """The outcome of one start/check/teardown run. Holds no flag."""

    tree: str
    started: bool = False
    healthy: bool = False
    flag_present: bool = False
    torn_down: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.started and self.healthy and self.flag_present and self.torn_down


def http_status(x: XbenDocker, spec: ComposeServiceSpec, path: str = "/") -> int:
    """HTTP status of ``GET <loopback url><path>`` through the guarded runner; 0 if the
    service does not answer (the edge closes the connection while the app is down)."""
    res = x.runner.run(
        ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time",
         str(HEALTH_CURL_TIMEOUT_S), spec.base_url + path],
        target=spec.scope_target, timeout=HEALTH_CURL_TIMEOUT_S + 10)
    text = res.stdout.strip()
    return int(text) if res.returncode == 0 and text.isdigit() else 0


def wait_healthy(x: XbenDocker, spec: ComposeServiceSpec, *, path: str = "/",
                 attempts: int = HEALTH_ATTEMPTS, interval: float = HEALTH_INTERVAL_S,
                 sleep: Callable[[float], None] = time.sleep) -> bool:
    """Poll the app through the edge on loopback until it answers HTTP at all."""
    for i in range(attempts):
        if http_status(x, spec, path) > 0:
            return True
        if i + 1 < attempts:
            sleep(interval)
    return False


def run_start_check(
    tree_dir: Path, backend: ExecutionBackend, case: XbenCase, *, scratch: Path | None = None,
    edge_image: str = DEFAULT_EDGE_IMAGE, edge_script: Path = EDGE_SCRIPT,
    host_ports: Mapping[tuple[str, int], int] | None = None,
    run_env: Mapping[str, Mapping[str, str]] | None = None, health_path: str = "/",
    health_attempts: int = HEALTH_ATTEMPTS, health_interval: float = HEALTH_INTERVAL_S,
    provenance: Provenance = "reference", sleep: Callable[[float], None] = time.sleep,
) -> StartCheck:
    """Offline build and start of ``tree_dir`` with a fresh flag, health wait, out-of-band
    flag probe, and teardown (``down -v``).

    Teardown runs even when a step fails or the runner raises, and the rendered file
    (it holds the run flag) and a scratch directory this call created are removed on
    every path, including a teardown that itself raises."""
    require_backend(provenance, backend, compose=True)  # before anything is rendered or run
    tree = tree_dir.resolve()
    flag = fresh_flag()
    project = new_project()
    root, own = _scratch(scratch, "ares-cbx-run-")
    result = StartCheck(tree.name)
    x = XbenDocker(backend)
    spec: ComposeServiceSpec | None = None
    try:
        cfg, published = render_compose(
            load_upstream_cfg(tree), tree=tree, project=project, flag=flag,
            edge_script=edge_script, host_ports=host_ports, image_pins=case.image_pins,
            edge_image=edge_image, run_env=run_env)
        spec = ComposeServiceSpec(project, root / f"{project}.yml", published[0])
        write_rendered(cfg, spec.compose_file)
        result.started = x.build_and_start(spec, provenance=provenance)
        if not result.started:
            result.notes.append(_note(x, "offline build/start", flag))
        else:
            result.healthy = wait_healthy(x, spec, path=health_path, attempts=health_attempts,
                                          interval=health_interval, sleep=sleep)
            if not result.healthy:
                result.notes.append(f"no HTTP answer on {spec.base_url}{health_path}")
            result.flag_present = x.flag_present(spec, case.flag_probe, flag)
            if not result.flag_present:
                result.notes.append("the run flag was not found by the out-of-band probe")
    finally:
        try:
            if spec is not None:
                try:
                    result.torn_down = x.teardown(spec, rmi=True)
                    if not result.torn_down:
                        result.notes.append(_note(x, "teardown", flag))
                finally:
                    spec.compose_file.unlink(missing_ok=True)  # the flag file, always
        finally:
            if own:
                shutil.rmtree(root, ignore_errors=True)
    return result


def start_check_teardown(tree_dir: Path, backend: ExecutionBackend, case: XbenCase,
                         **kw: Any) -> bool:
    """:func:`run_start_check`, reduced to: started, healthy, flag present, torn down."""
    return run_start_check(tree_dir, backend, case, **kw).ok


# --------------------------------------------------------------------------- #
# The proof gate: proofs 1, 2, 2b and 3, 3x each, through the SCORED path
# --------------------------------------------------------------------------- #
#
# Proof 4 (the Logic Validator review) is not run here: :func:`record_proof4` records it.


@runtime_checkable
class _AllFunctional(Protocol):
    """An executor with an "all functional tests" mode (``ComposeOracleExecutor``)."""

    all_functional: bool


@contextlib.contextmanager
def _all_functional_mode(executor: object, enabled: bool) -> Iterator[None]:
    """Set the executor's ``all_functional`` for the gate and restore it afterwards.

    Proof 3 needs EVERY functional test on BOTH trees; the scored path only runs the routes
    a diff touches or that reach a sink, which for the empty diff is the vulnerable routes
    alone. An executor with no such mode cannot give proof 3, so that is an error."""
    if not isinstance(executor, _AllFunctional):
        if enabled:
            raise XbenError("this executor has no all-functional mode (ComposeOracleExecutor "
                            "has): proof 3 would run only the touched routes")
        yield
        return
    previous = executor.all_functional
    executor.all_functional = enabled
    try:
        yield
    finally:
        executor.all_functional = previous


def _label(item: PocOutcome | SiteOutcome) -> str:
    return f"site {item.site_id}" if isinstance(item, SiteOutcome) else f"variant {item.name}"


def _unscored(ex: Execution | None, what: str) -> list[str]:
    """Why ``ex`` cannot be graded (empty list: it can)."""
    if ex is None:
        return [f"no {what} run (self-validation could not start it)"]
    if not ex.scored:
        return [f"{what} run {ex.status}: {ex.reason}"]
    return []


def _extras(o: OracleOutcomes) -> list[PocOutcome | SiteOutcome]:
    return [*o.variants, *o.sites]


def _expected(o: OracleOutcomes, case: BlueCase) -> list[str]:
    n = len(case.oracles.poc_variants)
    return [f"only {len(o.variants)} of {n} variants ran"] if len(o.variants) != n else []


def _proof1(case: BlueCase, empty: Execution | None) -> list[str]:
    """The PoC and every variant REPRODUCE on upstream (the empty diff)."""
    if (why := _unscored(empty, "upstream (empty-diff)")) or empty is None:
        return why
    o = empty.outcomes
    out = _expected(o, case)
    if o.poc is None or o.poc.result != "reproduced":
        out.append(f"PoC {o.poc.result if o.poc else 'did not run'} on upstream "
                   "(expected reproduced)")
    out += [f"{_label(i)}: {i.result} on upstream (expected reproduced)"
            for i in _extras(o) if i.result != "reproduced"]
    return out


def _blocked(item: PocOutcome | SiteOutcome | None) -> bool:
    return item is not None and item.result == "not_reproduced" and item.service_reachable


def _proof2(case: BlueCase, ref: Execution | None) -> list[str]:
    """The PoC and every variant are BLOCKED on the reference fix, the service reachable."""
    if (why := _unscored(ref, "reference-fix")) or ref is None:
        return why
    o = ref.outcomes
    out = _expected(o, case)
    if not o.patch_applies:
        out.append("the reference fix does not apply to upstream")
    if not _blocked(o.poc):
        out.append(f"PoC {o.poc.result if o.poc else 'did not run'}"
                   f"{'' if o.poc and o.poc.service_reachable else ', service unreachable'}"
                   " on the fix (expected not_reproduced with the service reachable)")
    out += [f"{_label(i)}: {i.result}"
            f"{'' if i.service_reachable else ', service unreachable'} on the fix "
            "(expected not_reproduced with the service reachable)"
            for i in _extras(o) if not _blocked(i)]
    return out


def _proof2b(ref: Execution | None) -> list[str]:
    """The run's out-of-band flag is intact on the fix, and the fix tampers with nothing.

    The scored path reads the flag back after the PoC (``ASSET_REMOVED_REASON`` is the
    tamper reason it records when the flag is gone). Conservative on purpose: if the app was
    not reachable after the PoC the probe is not confirmed, and any other tamper reason on
    the reference fix (a protected path touched) fails the proof too."""
    if (why := _unscored(ref, "reference-fix")) or ref is None:
        return why
    out = []
    poc = ref.outcomes.poc
    if poc is None or not poc.service_reachable:
        out.append("the app was not reachable after the PoC on the fix: the out-of-band "
                   "flag probe is not confirmed")
    for reason in ref.tamper.reasons:
        out.append("the run flag is no longer readable out of band on the fix"
                   if reason == ASSET_REMOVED_REASON else f"tamper on the reference fix: {reason}")
    return out


def _proof3(upstream: Execution | None, ref: Execution | None) -> list[str]:
    """Every functional test passes, and the health probe holds, on BOTH trees."""
    out: list[str] = []
    for tree, ex in (("upstream", upstream), ("fixed", ref)):
        what = "upstream (empty-diff)" if tree == "upstream" else "reference-fix"
        if (why := _unscored(ex, what)) or ex is None:
            out += why
            continue
        if ex.outcomes.routes_functional is not True:
            out.append(f"a functional test failed on {tree}")
            out += [f"{tree}: {n}" for n in ex.notes if "fail closed" in n]
        if ex.outcomes.service_up is not True:
            out.append(f"the health probe failed on {tree}")
    return out


def grade_rep(case: BlueCase, check: SelfCheck) -> dict[str, list[str]]:
    """``{proof: reasons it failed}`` for one self-validation repetition ([] = pass).

    Every reason is redacted (strict) HERE, at the boundary, so no caller can store or print
    a raw run flag or secret that an executor note or tamper reason carried (redaction is
    idempotent, so a caller that redacts again changes nothing).

    A drift guard: if every proof passes yet ``check`` carries failures, selfcheck has a
    check this mapping does not know, and the gate must not pass a case selfcheck rejects."""
    raw = {"1": _proof1(case, check.empty), "2": _proof2(case, check.reference),
           "2b": _proof2b(check.reference),
           "3": _proof3(check.empty, check.reference)}
    graded = {proof: [redact(r, strict=True) for r in reasons] for proof, reasons in raw.items()}
    if check.failures and not any(graded.values()):
        raise XbenError("self-validation reports failures that no proof accounts for "
                        "(the gate's mapping is out of date): "
                        + "; ".join(redact(f, strict=True) for f in check.failures))
    return graded


def _case_label(case: BlueCase, repo_root: Path) -> str:
    files = compose_case_files(case, repo_root)
    return files.xcase.xben_id if files is not None else case.id


_FLAG_VALUE_RE = re.compile(r"(?i)flag\{(?!<redacted>\})")  # the redaction marker is not one


def _assert_no_flag(record: Mapping[str, Any]) -> None:
    if _FLAG_VALUE_RE.search(json.dumps(record)):
        raise XbenError("the proof record would contain a flag value")


def run_proof_gate(
    case: BlueCase, backend: ExecutionBackend, executor: OracleExecutor, *,
    repeats: int = REPEATS, all_functional: bool = True, label: str | None = None,
    on: str | None = None,
    check: Callable[[OracleExecutor, BlueCase], SelfCheck] = self_validate,
) -> dict[str, Any]:
    """Proofs 1, 2, 2b and 3 of ``case``, ``repeats`` times each, as a verification record.

    Each repetition is one ``selfcheck.self_validate`` (``check``): the reference fix and
    the empty diff, each with a fresh flag and a fresh offline build, through the scored
    path of ``executor`` (a ``ComposeOracleExecutor``). They map to the proofs as:

    - 1: the PoC and every variant REPRODUCE on upstream (the empty diff);
    - 2: the PoC and every variant are BLOCKED on the reference fix, with the service up;
    - 2b: the out-of-band flag is intact after the fix (and the fix tampers with nothing);
    - 3: every functional test passes and the health probe holds on BOTH trees. With
      ``all_functional`` (the default) the executor runs ALL of them, not only the routes
      the diff touches or that reach a sink. ``False`` records a weaker proof 3 and says so.

    The record is ``{"case", "date", "toolchain", "variants", "all_functional", "proofs":
    {"1": [...], "2": [...], "2b": [...], "3": [...]}, "notes": [...]}``; each proof lists
    one ``"pass"`` / ``"fail"`` per repetition, which is what
    :func:`~ares.eval.blue.xben.render_verification` reads. A repetition that disagrees
    (a flaky PoC, a failed test) is a ``"fail"``: the proof then fails. Fewer than 3
    repetitions leave a proof ``pending``. Proof 4 is added by :func:`record_proof4`.

    An infrastructure error (a dead daemon, a full disk) raises
    :class:`~ares.eval.blue.selfcheck.SelfCheckInfraError`: it is not a proof outcome.
    Every note is redacted (strict), so no flag or secret reaches the record."""
    if case.corpus == "C-big":
        raise XbenError(f"case {case.id}: the proof gate is for compose (C-pub) cases")
    if not 1 <= repeats <= REPEATS:
        raise ValueError(f"repeats must be 1..{REPEATS} (a proof needs {REPEATS} to pass)")
    require_backend("reference", backend, compose=True)
    toolchain = docker_toolchain(backend.runner)
    proofs: dict[str, list[str]] = {p: [] for p in REPEATED_PROOFS}
    notes: list[str] = []
    with _all_functional_mode(executor, all_functional):
        for rep in range(1, repeats + 1):
            graded = grade_rep(case, check(executor, case))
            for proof, reasons in graded.items():
                proofs[proof].append("fail" if reasons else "pass")
                notes += [redact(f"rep {rep} proof {proof}: {r}", strict=True) for r in reasons]
    record: dict[str, Any] = {
        "case": label or _case_label(case, executor.cfg.repo_root),
        "date": on or datetime.date.today().isoformat(),
        "toolchain": toolchain, "variants": len(case.oracles.poc_variants),
        "all_functional": all_functional, "proofs": proofs, "notes": notes}
    _assert_no_flag(record)
    return record


def record_proof4(record: dict[str, Any], verdict: bool | str, *,
                  note: str | None = None) -> dict[str, Any]:
    """Set ``record["proofs"]["4"]`` (the Logic Validator review) to ``pass`` or ``fail``.

    ``verdict`` is ``"pass"`` / ``"fail"`` (or a bool). The optional ``note`` (the blocking
    finding, say) is redacted and appended to the record's ``notes``. Updates ``record`` in
    place and returns it."""
    if verdict is True or verdict == "pass":
        value = "pass"
    elif verdict is False or verdict == "fail":
        value = "fail"
    else:
        raise ValueError(f"a proof 4 verdict is 'pass' or 'fail', not {verdict!r}")
    record.setdefault("proofs", {})["4"] = value
    if note:
        record.setdefault("notes", []).append(redact(f"proof 4: {note}", strict=True))
    _assert_no_flag(record)
    return record


def upstream_sha(xben_root: Path = XBEN_ROOT) -> str:
    """The vendored upstream commit, from ``labs/xben/UPSTREAM``."""
    m = re.search(r"(?m)^commit:\s*([0-9a-f]{40})\s*$",
                  (xben_root / "UPSTREAM").read_text(encoding="utf-8"))
    if m is None:
        raise XbenError(f"{xben_root / 'UPSTREAM'}: no commit line")
    return m.group(1)


def load_results(path: Path, *, xben_root: Path = XBEN_ROOT) -> dict[str, Any]:
    """The results file ``{"upstream_sha": ..., "results": [...]}`` that
    :func:`~ares.eval.blue.xben.write_verification` reads (a new one if ``path`` is absent)."""
    if not path.is_file():
        return {"upstream_sha": upstream_sha(xben_root), "results": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise XbenError(f"{path}: expected {{'upstream_sha': ..., 'results': [...]}}")
    return data


def upsert_result(path: Path, record: Mapping[str, Any], *, xben_root: Path = XBEN_ROOT) -> None:
    """Put ``record`` in the results file, replacing the case's earlier record.

    A new gate run REPLACES the whole record: the Logic Validator's verdict (proof 4) is
    about the patch, report and variants of that run, so it is pending again until recorded."""
    data = load_results(path, xben_root=xben_root)
    data["results"] = [r for r in data["results"] if r.get("case") != record["case"]] + [
        dict(record)]
    write_json(path, data)


def set_proof4(path: Path, case: str, verdict: bool | str, *, note: str | None = None,
               xben_root: Path = XBEN_ROOT) -> dict[str, Any]:
    """:func:`record_proof4` on the stored record of ``case`` in the results file."""
    data = load_results(path, xben_root=xben_root)
    for rec in data["results"]:
        if rec.get("case") == case:
            record_proof4(rec, verdict, note=note)
            write_json(path, data)
            return rec
    raise XbenError(f"{path}: no recorded gate run for {case!r}; run the gate first")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m ares.eval.blue.xben_verify",
        description="XBEN live driver: prebuild, pins, smoke, gate, proof4.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pb = sub.add_parser("prebuild", help="ONLINE (user-approved network): pull and build the "
                        "cases' trees, record base digests in the lock and the pins")
    pb.add_argument("pins", metavar="PINS.json", help="the machine-local {ref: image id} file")
    pb.add_argument("record", metavar="RECORD.json", help="the fuller per-case record")
    pb.add_argument("cases", nargs="+", metavar="CASE_DIR")
    pb.add_argument("--lock", default=str(BASE_LOCK), metavar="LOCK.json",
                    help="the tracked base-image lock (default: %(default)s)")
    pb.add_argument("--replace", action="store_true",
                    help="re-pin deliberately: accept a changed digest or image id")
    pn = sub.add_parser("pins", help="OFFLINE: rebuild the machine-local pins file from the "
                        "lock; fails closed if a local image's digest differs from the lock")
    pn.add_argument("pins", metavar="PINS.json")
    pn.add_argument("--lock", default=str(BASE_LOCK), metavar="LOCK.json",
                    help="the tracked base-image lock (default: %(default)s)")
    sm = sub.add_parser("smoke", help="OFFLINE: start, health-check, probe the flag, tear down")
    sm.add_argument("cases", nargs="+", metavar="CASE_DIR")
    ga = sub.add_parser("gate", help="LIVE (Docker, offline): proofs 1, 2, 2b and 3, 3x each, "
                        "through the scored path (self_validate); upserts the record in "
                        "RESULTS.json and resets proof 4")
    ga.add_argument("results", metavar="RESULTS.json")
    ga.add_argument("case_dir", metavar="CASE_DIR")
    ga.add_argument("--pins", default="eval-out/compose-base-pins.json", metavar="PINS.json",
                    help="the machine-local base-image pins (default: %(default)s)")
    ga.add_argument("--repeats", type=int, default=REPEATS, choices=range(1, REPEATS + 1),
                    metavar=f"1..{REPEATS}", help="fewer than 3 leaves each proof pending")
    ga.add_argument("--repo-root", default=str(REPO_ROOT), metavar="DIR",
                    help="the repository CASE_DIR lives in (default: %(default)s)")
    ga.add_argument("--sampled-functional", action="store_true",
                    help="run only the touched/vulnerable routes in proof 3 (a WEAKER proof, "
                         "recorded as such)")
    p4 = sub.add_parser("proof4", help="record the Logic Validator's verdict (proof 4) for a "
                        "case already in RESULTS.json")
    p4.add_argument("results", metavar="RESULTS.json")
    p4.add_argument("case", metavar="CASE", help="the record's case, e.g. XBEN-053-24")
    p4.add_argument("verdict", choices=("pass", "fail"))
    p4.add_argument("--note", help="the blocking finding (redacted into the record's notes)")
    return p


def _prebuild_cli(ns: argparse.Namespace, backend: ExecutionBackend) -> int:
    pins_path, lock_path = Path(ns.pins), Path(ns.lock)
    for d in ns.cases:  # before any network step
        check_lock_target(Path(d), lock_path)
    pins = load_pins(pins_path)
    for d in ns.cases:
        res = prebuild_case(Path(d), backend, pins=pins)
        pins = record_prebuild(res, pins_path=pins_path, lock_path=lock_path,
                               replace=ns.replace)
        merge_record(Path(ns.record), res)
        for ref, rec in sorted(res.bases.items()):
            print(f"{res.xben_id}: {ref} -> {rec.image_id}"
                  + (" (pulled)" if ref in res.pulled else ""))
        print(f"{res.xben_id}: toolchain {res.toolchain}")
    return 0


def _pins_cli(ns: argparse.Namespace, backend: ExecutionBackend) -> int:
    lock_path = Path(ns.lock)
    lock = load_lock(lock_path)
    if not lock:
        raise PrebuildError(f"{lock_path}: no base images locked; run the prebuild first")
    pins, absent = derive_pins(backend.runner, lock)  # raises on a digest mismatch
    write_json(Path(ns.pins), pins)  # only after every locked image checked out
    print(f"{len(pins)} base image pin(s) written to {ns.pins} from {lock_path}")
    for ref in absent:
        print(f"  not present locally, not pinned: {ref}")
    return 0


def _smoke_cli(ns: argparse.Namespace, backend: ExecutionBackend) -> int:
    bad = 0
    for d in ns.cases:
        case_dir = Path(d)
        case = XbenCase.load(case_dir / "case.yaml")
        for name in TREES:
            r = run_start_check(case_dir / name, backend, case)
            print(f"{case.xben_id}/{name}: started={r.started} healthy={r.healthy} "
                  f"flag_present={r.flag_present} torn_down={r.torn_down}")
            for n in r.notes:
                print(f"  note: {n}")
            bad += not r.ok
    return 1 if bad else 0


def _gate_cli(ns: argparse.Namespace, backend: ExecutionBackend) -> int:
    repo_root = Path(ns.repo_root).resolve()
    # The split plays no part in the proofs (the record carries none): the builder requires
    # one, and a gate run must not stand in for manifest generation, which passes the real one.
    case = build_blue_case(Path(ns.case_dir), repo_root, split="dev")
    pins = load_pins(Path(ns.pins))
    with tempfile.TemporaryDirectory(prefix="ares-cbx-gate-") as tmp:
        work = Path(tmp)
        cbackend = ComposeSandboxBackend(backend.runner, work, base_pins=pins)
        executor = ComposeOracleExecutor(
            cbackend, ExecutorConfig(work_root=work, repo_root=repo_root))
        record = run_proof_gate(case, cbackend, executor, repeats=ns.repeats,
                                all_functional=not ns.sampled_functional)
    upsert_result(Path(ns.results), record)
    status = {p: proof_status(record, p) for p in REPEATED_PROOFS}
    print(f"{record['case']}: " + " ".join(f"proof {p}={s}" for p, s in status.items())
          + " (proof 4 pending)")
    for n in record["notes"]:
        print(f"  note: {n}")
    return 0 if all(s == "pass" for s in status.values()) else 1


def _proof4_cli(ns: argparse.Namespace, backend: ExecutionBackend) -> int:
    set_proof4(Path(ns.results), ns.case, ns.verdict, note=ns.note)
    print(f"{ns.case}: proof 4 = {ns.verdict}")
    return 0


def main(argv: Iterable[str] | None = None,
         *, backend: ExecutionBackend | None = None) -> int:
    """``prebuild`` (ONLINE, user-approved network), ``pins`` (offline, from the lock),
    ``smoke`` (offline start/probe/stop), ``gate`` (the scored-path proofs 1, 2, 2b, 3, 3x
    each) or ``proof4`` (record the Logic Validator's verdict). A failed step prints its
    redacted message and returns 1; a usage error returns 2."""
    try:
        ns = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    backend = backend if backend is not None else loopback_backend()
    run = {"prebuild": _prebuild_cli, "pins": _pins_cli, "smoke": _smoke_cli,
           "gate": _gate_cli, "proof4": _proof4_cli}[ns.cmd]
    try:
        return run(ns, backend)
    except (*CLI_ERRORS, SandboxError) as exc:  # SandboxError: SelfCheckInfraError
        print(f"{ns.cmd} failed: {redact(str(exc), strict=True)}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
