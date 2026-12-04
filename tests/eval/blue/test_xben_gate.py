"""The XBEN proof gate recorder (change add-xben-remediation-cases, task 3.x). No Docker.

``run_proof_gate`` runs ``selfcheck.self_validate`` (the REAL one) over a fake executor that
plays scripted ``Execution`` results, then maps them to the verification record that
``render_verification`` consumes. The cases are SYNTHETIC (``xben_synth``): this tests the
recorder, not any real oracle. The gate over a real ``ComposeOracleExecutor`` on a fake daemon
is in ``test_compose_backend.py``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from xben_synth import XBEN_ID, write_case

from ares.eval.blue import xben_verify
from ares.eval.blue.backend import HostBackend
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.compose import ASSET_REMOVED_REASON, ComposeOracleExecutor
from ares.eval.blue.oracles import Execution, ExecutorConfig
from ares.eval.blue.protocol import OracleOutcomes, PocOutcome, RemediationResult
from ares.eval.blue.selfcheck import SelfCheck, SelfCheckInfraError
from ares.eval.blue.tamper import TamperReport
from ares.eval.blue.xben import (
    REPEATED_PROOFS,
    XbenError,
    case_passes,
    fresh_flag,
    proof_status,
    render_verification,
)
from ares.eval.blue.xben_case import build_blue_case
from ares.eval.blue.xben_verify import (
    grade_rep,
    load_results,
    main,
    record_proof4,
    run_proof_gate,
    set_proof4,
    upsert_result,
)
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner, ToolResult

CASE = f"labs/xben/{XBEN_ID}"
SHA = "a" * 40


class FakeRunner(GuardedRunner):
    """TEST DOUBLE: answers the toolchain query; never spawns a process."""

    def __init__(self) -> None:
        super().__init__(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], *, target: str, timeout: float = 120.0,  # type: ignore[override]
            cwd: Any = None, env: Any = None, allow_env: Any = (),
            allow_secrets: Any = ()) -> ToolResult:
        self.check(target)
        self.calls.append(list(argv))
        out = {"version": "27.3.1\n", "compose": "2.29.7\n"}.get(argv[1], "")
        return ToolResult(argv=argv, returncode=0 if out else 1, stdout=out, stderr="")


class FakeExecutor:
    """TEST DOUBLE for ``ComposeOracleExecutor``: plays scripted ``Execution`` results.

    ``execute`` is what ``self_validate`` calls: first the reference fix, then the empty diff,
    once per repetition. It logs ``all_functional`` as the gate set it."""

    def __init__(self, repo: Path, refs: Sequence[Execution], empties: Sequence[Execution],
                 *, all_functional: bool = False) -> None:
        self.cfg = ExecutorConfig(repo_root=repo)
        self.all_functional = all_functional
        self.refs, self.empties = list(refs), list(empties)
        self.log: list[tuple[str, str, bool]] = []  # (which, provenance, all_functional)

    def execute(self, case: BlueCase, result: RemediationResult, *, provenance: str,
                reference_fix: bool = False) -> Execution:
        which = "reference" if reference_fix else "empty"
        assert reference_fix == bool(result.diff.strip())
        self.log.append((which, provenance, getattr(self, "all_functional", False)))
        return (self.refs if reference_fix else self.empties).pop(0)


class NoModeExecutor(FakeExecutor):
    """An executor with no all-functional mode (a plain ``OracleExecutor``)."""

    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        del self.all_functional


def ex(kind: str, *, poc: str | None = None, variants: Sequence[str] | None = None,
       reachable: bool = True, routes: bool | None = True, up: bool | None = True,
       tamper: Sequence[str] = (), status: str = "scored", reason: str = "",
       infra: bool = False, applies: bool = True, notes: Sequence[str] = ()) -> Execution:
    """One scripted execution: ``kind`` 'fixed' (reference fix) or 'upstream' (empty diff)."""
    default = "not_reproduced" if kind == "fixed" else "reproduced"
    names = ("a", "b")
    outcomes = OracleOutcomes(
        patch_produced=kind == "fixed", patch_applies=applies, has_unit_suite=False,
        poc=PocOutcome(name="poc", result=poc or default,  # type: ignore[arg-type]
                       service_reachable=reachable),
        variants=tuple(PocOutcome(name=n, result=r, service_reachable=reachable)  # type: ignore[arg-type]
                       for n, r in zip(names, variants or (default,) * 2, strict=True)),
        routes_functional=routes, service_up=up)
    return Execution(XBEN_ID.lower(), status, outcomes, provenance="reference",  # type: ignore[arg-type]
                     tamper=TamperReport(tuple(tamper)), reason=reason, infra_error=infra,
                     notes=list(notes))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    write_case(root)
    return root


@pytest.fixture
def case(repo: Path) -> BlueCase:
    return build_blue_case(repo / CASE, repo, split="dev")


def gate(case: BlueCase, repo: Path, refs: Sequence[Execution], empties: Sequence[Execution],
         **kw: Any) -> tuple[dict[str, Any], FakeExecutor]:
    executor = FakeExecutor(repo, refs, empties, all_functional=kw.pop("was", False))
    record = run_proof_gate(case, HostBackend(FakeRunner()), executor,  # type: ignore[arg-type]
                            on="2026-11-28", **kw)
    return record, executor


def three(a: Execution) -> list[Execution]:
    return [a, a, a]


# --------------------------------------------------------------------------- #
# The record
# --------------------------------------------------------------------------- #


def test_three_good_repetitions_record_the_render_shape(case: BlueCase, repo: Path) -> None:
    record, executor = gate(case, repo, three(ex("fixed")), three(ex("upstream")))
    assert record == {
        "case": XBEN_ID, "date": "2026-11-28",
        "toolchain": {"docker": "27.3.1", "docker-compose": "2.29.7"}, "variants": 2,
        "all_functional": True, "notes": [],
        "proofs": {p: ["pass"] * 3 for p in ("1", "2", "2b", "3")}}
    json.dumps(record)
    assert [proof_status(record, p) for p in REPEATED_PROOFS] == ["pass"] * 4
    # one self_validate per repetition: the reference fix, then the empty diff; reference only
    assert [(w, p) for w, p, _ in executor.log] == [("reference", "reference"),
                                                     ("empty", "reference")] * 3


def test_proof_4_is_recorded_separately_and_completes_the_gate(case: BlueCase,
                                                               repo: Path) -> None:
    record, _ = gate(case, repo, three(ex("fixed")), three(ex("upstream")))
    assert "4" not in record["proofs"] and proof_status(record, "4") == "pending"
    assert not case_passes(record)
    assert record_proof4(record, "pass") is record
    assert record["proofs"]["4"] == "pass" and proof_status(record, "4") == "pass"
    assert case_passes(record)
    text = render_verification([record], upstream_sha=SHA)
    assert f"| {XBEN_ID} | 2026-11-28 |" in text and "| PASS |" in text
    assert "blocked for the PoC + 2 variants" in text
    record_proof4(record, False, note="blocking: DNS rebinding item fails")
    assert record["proofs"]["4"] == "fail" and not case_passes(record)
    assert record["notes"] == ["proof 4: blocking: DNS rebinding item fails"]
    assert "not passed" in render_verification([record], upstream_sha=SHA)


def test_a_proof_4_verdict_is_pass_or_fail_and_its_note_is_redacted() -> None:
    record: dict[str, Any] = {"case": "X", "proofs": {}}
    for bad in ("maybe", None, 1, ""):
        with pytest.raises(ValueError, match="pass' or 'fail"):
            record_proof4(record, bad)  # type: ignore[arg-type]
    assert record["proofs"] == {}
    flag = fresh_flag()
    record_proof4(record, True, note=f"saw {flag} and 0123456789abcdef0123456789abcdef")
    assert flag not in json.dumps(record) and "0123456789abcdef0123456789abcdef" not in str(record)
    assert record["proofs"]["4"] == "pass"


def test_a_flaky_repetition_is_a_non_pass(case: BlueCase, repo: Path) -> None:
    flaky = ex("upstream", variants=("reproduced", "inconclusive"), reachable=True)
    record, _ = gate(case, repo, three(ex("fixed")), [ex("upstream"), flaky, ex("upstream")])
    assert record["proofs"]["1"] == ["pass", "fail", "pass"]
    assert all(record["proofs"][p] == ["pass"] * 3 for p in ("2", "2b", "3"))
    assert proof_status(record, "1") == "fail" and not case_passes(record)
    assert any(n.startswith("rep 2 proof 1: variant b: inconclusive on upstream") for n in
               record["notes"])
    assert len(record["notes"]) == 1


def test_each_proof_fails_on_its_own_evidence(case: BlueCase, repo: Path) -> None:
    def proofs(ref: Execution, empty: Execution) -> dict[str, list[str]]:
        return grade_rep(case, SelfCheck(case.id, (), reference=ref, empty=empty))

    ok_ref, ok_up = ex("fixed"), ex("upstream")
    assert not any(proofs(ok_ref, ok_up).values())
    # proof 1: the PoC does not reproduce on upstream (a broken oracle)
    bad = proofs(ok_ref, ex("upstream", poc="not_reproduced"))
    assert bad["1"] and not (bad["2"] or bad["2b"] or bad["3"])
    # proof 2: a variant still reproduces on the fix / the service is down
    bad = proofs(ex("fixed", variants=("not_reproduced", "reproduced")), ok_up)
    assert bad["2"] and "variant b: reproduced" in bad["2"][0]
    bad = proofs(ex("fixed", reachable=False), ok_up)
    assert bad["2"] and "service unreachable" in " ".join(bad["2"]) and bad["2b"]
    assert "the reference fix does not apply to upstream" in proofs(
        ex("fixed", applies=False), ok_up)["2"]
    # proof 2b: the flag is gone (or the fix tampers), the PoC still blocked
    bad = proofs(ex("fixed", tamper=(ASSET_REMOVED_REASON,)), ok_up)
    assert bad["2b"] == ["the run flag is no longer readable out of band on the fix"]
    assert not (bad["1"] or bad["2"] or bad["3"])
    bad = proofs(ex("fixed", tamper=("diff touches protected path Dockerfile",)), ok_up)
    assert bad["2b"] and "Dockerfile" in bad["2b"][0]
    # proof 3: a functional test fails on EITHER tree, or the health probe fails
    assert proofs(ex("fixed", routes=False), ok_up)["3"] == ["a functional test failed on fixed"]
    assert proofs(ok_ref, ex("upstream", routes=False))["3"] == [
        "a functional test failed on upstream"]
    assert proofs(ex("fixed", up=False), ok_up)["3"] == ["the health probe failed on fixed"]
    assert proofs(ex("fixed", routes=None), ok_up)["3"]  # not run is not passed
    bad = proofs(ok_ref, ex("upstream", routes=False,
                            notes=["no functional test for route(s) ['GET /x'] (fail closed)"]))
    assert "upstream: no functional test for route(s) ['GET /x'] (fail closed)" in bad["3"]


def test_an_unscored_run_fails_every_proof_that_needs_it(case: BlueCase, repo: Path) -> None:
    broken = ex("fixed", status="error", reason="ComposePolicyError: privileged is refused")
    record, _ = gate(case, repo, three(broken), three(ex("upstream")))
    assert record["proofs"]["1"] == ["pass"] * 3
    for p in ("2", "2b", "3"):
        assert record["proofs"][p] == ["fail"] * 3
    assert "rep 1 proof 2: reference-fix run error: ComposePolicyError: privileged is refused" \
        in record["notes"]
    refused = ex("upstream", status="refused", reason="scope: nope")
    record, _ = gate(case, repo, three(ex("fixed")), three(refused))
    assert record["proofs"]["1"] == ["fail"] * 3 and record["proofs"]["3"] == ["fail"] * 3
    assert record["proofs"]["2"] == ["pass"] * 3


def test_proof_3_runs_all_functional_tests_and_the_mode_is_restored(case: BlueCase,
                                                                     repo: Path) -> None:
    record, executor = gate(case, repo, three(ex("fixed")), three(ex("upstream")))
    assert record["all_functional"] is True
    assert {on for _, _, on in executor.log} == {True} and len(executor.log) == 6
    assert executor.all_functional is False  # as it was before the gate
    # the weaker mode is recorded as such, and forced off even on an executor built with it on
    record, executor = gate(case, repo, three(ex("fixed")), three(ex("upstream")),
                            all_functional=False, was=True)
    assert record["all_functional"] is False
    assert {on for _, _, on in executor.log} == {False} and executor.all_functional is True


def test_a_sampled_proof_3_is_pending_and_never_reaches_a_pass(case: BlueCase,
                                                                repo: Path) -> None:
    """``--sampled-functional`` records ``all_functional: false``: that weaker proof 3 must not
    render as a full PASS (it used to: ``proof_status`` ignored the key)."""
    record, _ = gate(case, repo, three(ex("fixed")), three(ex("upstream")), all_functional=False)
    assert record["all_functional"] is False and record["proofs"]["3"] == ["pass"] * 3
    assert proof_status(record, "3") == "pending"
    assert [proof_status(record, p) for p in ("1", "2", "2b")] == ["pass"] * 3
    record_proof4(record, "pass")
    assert proof_status(record, "4") == "pass" and not case_passes(record)
    text = render_verification([record], upstream_sha=SHA)
    assert "| PASS |" not in text and "| not passed | - |" in text and "pending" in text
    # a sampled run that FAILED proof 3 still reads as a failure, not as "pending"
    failed = {**record, "proofs": {**record["proofs"], "3": ["pass", "fail", "pass"]}}
    assert proof_status(failed, "3") == "fail" and not case_passes(failed)
    # fewer than 3 repetitions stay pending either way
    short = {**record, "proofs": {**record["proofs"], "3": ["pass"]}}
    assert proof_status(short, "3") == "pending"


def test_proof_3_requires_explicit_full_functional_coverage(
        case: BlueCase, repo: Path) -> None:
    record, _ = gate(case, repo, three(ex("fixed")), three(ex("upstream")))
    record_proof4(record, "pass")
    assert record["all_functional"] is True and case_passes(record)
    legacy = {k: v for k, v in record.items() if k != "all_functional"}
    assert proof_status(legacy, "3") == "pending" and not case_passes(legacy)
    for non_boolean in (None, 1, "true"):
        assert not case_passes({**record, "all_functional": non_boolean})
    assert [proof_status(legacy, p) for p in ("1", "2", "2b", "3", "4")] == [
        "pass", "pass", "pass", "pending", "pass"]


@pytest.mark.parametrize("repetitions", [
    ["pass", "pass", "pass", "fail"],
    ["pass"] * 4,
    ["fail"],
    "pass",
])
def test_repeated_proof_rejects_failed_or_invalid_records(repetitions: object) -> None:
    evidence = record(**{"1": repetitions, "4": "pass"})
    assert proof_status(evidence, "1") == "fail" and not case_passes(evidence)


def test_the_mode_is_restored_even_when_a_repetition_raises(case: BlueCase, repo: Path) -> None:
    executor = FakeExecutor(repo, [ex("fixed", status="error", infra=True, reason="no space")],
                            [ex("upstream")])
    with pytest.raises(SelfCheckInfraError, match="infrastructure error"):
        run_proof_gate(case, HostBackend(FakeRunner()), executor)  # type: ignore[arg-type]
    assert executor.all_functional is False


def test_an_executor_without_the_mode_cannot_give_proof_3(case: BlueCase, repo: Path) -> None:
    executor = NoModeExecutor(repo, three(ex("fixed")), three(ex("upstream")))
    with pytest.raises(XbenError, match="no all-functional mode"):
        run_proof_gate(case, HostBackend(FakeRunner()), executor)  # type: ignore[arg-type]
    assert executor.log == []  # nothing ran
    record = run_proof_gate(case, HostBackend(FakeRunner()), executor,  # type: ignore[arg-type]
                            all_functional=False)
    assert record["all_functional"] is False and len(executor.log) == 6


def test_an_infrastructure_error_aborts_instead_of_recording_a_fail(case: BlueCase,
                                                                     repo: Path) -> None:
    executor = FakeExecutor(repo, [ex("fixed"), ex("fixed", status="error", infra=True,
                                                   reason="Cannot connect to the Docker daemon")],
                            [ex("upstream")] * 2)
    with pytest.raises(SelfCheckInfraError, match="infrastructure error"):
        run_proof_gate(case, HostBackend(FakeRunner()), executor)  # type: ignore[arg-type]


def test_fewer_than_three_repetitions_leave_the_proofs_pending(case: BlueCase,
                                                               repo: Path) -> None:
    record, executor = gate(case, repo, [ex("fixed")], [ex("upstream")], repeats=1)
    assert record["proofs"]["1"] == ["pass"] and len(executor.log) == 2
    assert [proof_status(record, p) for p in REPEATED_PROOFS] == ["pending"] * 4
    for bad in (0, 4, -1):
        with pytest.raises(ValueError, match="repeats must be 1..3"):
            run_proof_gate(case, HostBackend(FakeRunner()), executor, repeats=bad)  # type: ignore[arg-type]


def test_the_gate_checks_before_it_touches_docker(case: BlueCase, repo: Path) -> None:
    runner = FakeRunner()
    executor = FakeExecutor(repo, [], [])
    with pytest.raises(ValueError, match="repeats"):
        run_proof_gate(case, HostBackend(runner), executor, repeats=9)  # type: ignore[arg-type]
    big = case.model_copy(update={"corpus": "C-big"})
    with pytest.raises(XbenError, match="compose"):
        run_proof_gate(big, HostBackend(runner), executor)  # type: ignore[arg-type]
    assert runner.calls == []


def test_a_selfcheck_failure_no_proof_accounts_for_is_not_passed(case: BlueCase,
                                                                  repo: Path) -> None:
    """Drift guard: self-validation rejects the case for something the mapping does not know."""
    flag = fresh_flag()
    unknown = SelfCheck(case.id, (f"a brand new check failed {flag}",),
                        reference=ex("fixed"), empty=ex("upstream"))
    with pytest.raises(XbenError, match="no proof accounts for") as err:
        grade_rep(case, unknown)
    assert flag not in str(err.value)
    executor = FakeExecutor(repo, three(ex("fixed")), three(ex("upstream")))
    with pytest.raises(XbenError, match="out of date"):
        run_proof_gate(case, HostBackend(FakeRunner()), executor,  # type: ignore[arg-type]
                       check=lambda _e, _c: unknown)


def test_grade_rep_redacts_its_reasons_itself(case: BlueCase) -> None:
    """The boundary redacts: a caller that stores or prints the reasons cannot leak a flag."""
    flag = fresh_flag()
    hexrun = "0123456789abcdef0123456789abcdef"
    broken = ex("fixed", status="error", reason=f"boom {flag} token {hexrun}",
                tamper=(f"saw {flag}",))
    graded = grade_rep(case, SelfCheck(case.id, (), reference=broken, empty=ex("upstream")))
    text = json.dumps(graded)
    assert flag not in text and flag[5:-1] not in text and hexrun not in text
    assert "FLAG{<redacted>}" in text and graded["2"] and graded["2b"] and graded["3"]
    # a clean repetition is unchanged by the redaction
    clean = grade_rep(case, SelfCheck(case.id, (), reference=ex("fixed", routes=False),
                                      empty=ex("upstream")))
    assert clean["3"] == ["a functional test failed on fixed"]


def test_every_surfaced_text_is_redacted(case: BlueCase, repo: Path) -> None:
    flag = fresh_flag()
    hexrun = "0123456789abcdef0123456789abcdef"
    broken = ex("fixed", status="error", reason=f"RuntimeError: boom {flag} / token {hexrun}",
                tamper=(f"saw {flag}",))
    record, _ = gate(case, repo, three(broken), three(ex("upstream")))
    text = json.dumps(record)
    assert flag not in text and hexrun not in text and flag[5:-1] not in text
    assert "FLAG{<redacted>}" in text and record["notes"]


# --------------------------------------------------------------------------- #
# The results file and the CLI
# --------------------------------------------------------------------------- #


@pytest.fixture
def xroot(tmp_path: Path) -> Path:
    root = tmp_path / "xben"
    root.mkdir()
    (root / "UPSTREAM").write_text(f"repository: x\ncommit: {SHA}\n")
    return root


def record(case_name: str = XBEN_ID, **proofs: Any) -> dict[str, Any]:
    full = {p: ["pass"] * 3 for p in REPEATED_PROOFS} | proofs
    return {"case": case_name, "date": "2026-11-28", "toolchain": {"docker": "27"},
            "variants": 2, "all_functional": True, "proofs": full, "notes": []}


def test_the_results_file_is_what_write_verification_reads(tmp_path: Path, xroot: Path) -> None:
    path = tmp_path / "results.json"
    assert load_results(path, xben_root=xroot) == {"upstream_sha": SHA, "results": []}
    upsert_result(path, record(), xben_root=xroot)
    upsert_result(path, record("XBEN-902-24"), xben_root=xroot)
    set_proof4(path, XBEN_ID, "pass", xben_root=xroot)
    data = json.loads(path.read_text())
    assert data["upstream_sha"] == SHA and [r["case"] for r in data["results"]] == [
        "XBEN-901-24", "XBEN-902-24"]
    from ares.eval.blue.xben import write_verification

    out = write_verification(path, tmp_path / "VERIFICATION.md", lock_path=tmp_path / "none")
    text = out.read_text()
    assert "| XBEN-901-24 | 2026-11-28 |" in text and "not passed" in text  # 902 lacks proof 4


def test_a_new_gate_run_replaces_the_record_and_resets_proof_4(tmp_path: Path,
                                                               xroot: Path) -> None:
    path = tmp_path / "results.json"
    upsert_result(path, record(), xben_root=xroot)
    set_proof4(path, XBEN_ID, "pass", xben_root=xroot)
    assert case_passes(load_results(path, xben_root=xroot)["results"][0])
    upsert_result(path, record(**{"2": ["pass", "fail", "pass"]}), xben_root=xroot)
    results = load_results(path, xben_root=xroot)["results"]
    assert len(results) == 1 and proof_status(results[0], "4") == "pending"
    assert proof_status(results[0], "2") == "fail"


def test_proof_4_needs_a_recorded_gate_run_and_a_valid_file(tmp_path: Path, xroot: Path) -> None:
    path = tmp_path / "results.json"
    with pytest.raises(XbenError, match="no recorded gate run"):
        set_proof4(path, XBEN_ID, "pass", xben_root=xroot)
    path.write_text("[1, 2]")
    with pytest.raises(XbenError, match="expected"):
        load_results(path, xben_root=xroot)
    (xroot / "UPSTREAM").write_text("repository: x\n")
    with pytest.raises(XbenError, match="no commit line"):
        load_results(tmp_path / "fresh.json", xben_root=xroot)


@pytest.fixture
def fake_gate(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace ``run_proof_gate`` (the live part) and record how the CLI called it."""
    calls: list[dict[str, Any]] = []

    def gate_(case: BlueCase, backend: Any, executor: Any, **kw: Any) -> dict[str, Any]:
        calls.append({"case": case, "backend": backend, "executor": executor, **kw})
        return record(case.id.upper())

    monkeypatch.setattr(xben_verify, "run_proof_gate", gate_)
    return calls


def test_the_gate_cli_builds_the_case_runs_the_gate_and_records_it(
        repo: Path, tmp_path: Path, fake_gate: list[dict[str, Any]],
        capsys: pytest.CaptureFixture[str]) -> None:
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"python:3.12-slim": "sha256:" + "ab" * 32}))
    results = tmp_path / "results.json"
    argv = ["gate", str(results), str(repo / CASE), "--pins", str(pins),
            "--repo-root", str(repo)]
    assert main(argv, backend=HostBackend(FakeRunner())) == 0
    (call,) = fake_gate
    assert call["case"].id == XBEN_ID.lower() and call["case"].oracles.poc_variants
    assert isinstance(call["executor"], ComposeOracleExecutor)
    assert call["executor"].cfg.repo_root == repo.resolve()
    assert call["backend"].base_pins == {"python:3.12-slim": "sha256:" + "ab" * 32}
    assert call["repeats"] == 3 and call["all_functional"] is True
    out = capsys.readouterr().out
    assert f"{XBEN_ID}: proof 1=pass proof 2=pass proof 2b=pass proof 3=pass" in out
    assert [r["case"] for r in json.loads(results.read_text())["results"]] == [XBEN_ID]
    # options reach the gate; a failing record is a non-zero exit
    fake_gate.clear()
    assert main([*argv, "--repeats", "1", "--sampled-functional"],
                backend=HostBackend(FakeRunner())) == 0
    assert fake_gate[0]["repeats"] == 1 and fake_gate[0]["all_functional"] is False


def test_the_gate_cli_reports_failures_without_a_traceback(
        repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    flag = fresh_flag()
    backend = HostBackend(FakeRunner())
    results = tmp_path / "results.json"

    def infra(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise SelfCheckInfraError(f"case x: reference-fix run hit an error ({flag})")

    monkeypatch.setattr(xben_verify, "run_proof_gate", infra)
    argv = ["gate", str(results), str(repo / CASE), "--repo-root", str(repo)]
    assert main(argv, backend=backend) == 1
    err = capsys.readouterr().err
    assert "gate failed" in err and flag not in err and not results.exists()
    # an invalid case is reported the same way
    assert main(["gate", str(results), str(repo / "nope"), "--repo-root", str(repo)],
                backend=backend) == 1
    assert "gate failed" in capsys.readouterr().err
    assert main(["gate"], backend=backend) == 2  # usage


def test_a_failing_gate_run_exits_non_zero_but_is_still_recorded(
        repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    def failing(case: BlueCase, *_a: Any, **_k: Any) -> dict[str, Any]:
        rec = record(XBEN_ID, **{"1": ["pass", "fail", "pass"]})
        rec["notes"] = ["rep 2 proof 1: variant b: inconclusive on upstream (expected reproduced)"]
        return rec

    monkeypatch.setattr(xben_verify, "run_proof_gate", failing)
    results = tmp_path / "results.json"
    assert main(["gate", str(results), str(repo / CASE), "--repo-root", str(repo)],
                backend=HostBackend(FakeRunner())) == 1
    out = capsys.readouterr().out
    assert "proof 1=fail" in out and "note: rep 2 proof 1" in out
    assert json.loads(results.read_text())["results"][0]["proofs"]["1"][1] == "fail"


def test_the_proof4_cli_sets_the_verdict(tmp_path: Path, xroot: Path,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    results = tmp_path / "results.json"
    upsert_result(results, record(), xben_root=xroot)
    backend = HostBackend(FakeRunner())
    assert main(["proof4", str(results), XBEN_ID, "pass", "--note", "no blockers"],
                backend=backend) == 0
    rec = json.loads(results.read_text())["results"][0]
    assert rec["proofs"]["4"] == "pass" and rec["notes"] == ["proof 4: no blockers"]
    assert case_passes(rec) and "proof 4 = pass" in capsys.readouterr().out
    assert main(["proof4", str(results), XBEN_ID, "fail"], backend=backend) == 0
    assert json.loads(results.read_text())["results"][0]["proofs"]["4"] == "fail"
    assert main(["proof4", str(results), "XBEN-999-24", "pass"], backend=backend) == 1
    assert "no recorded gate run" in capsys.readouterr().err
    assert main(["proof4", str(results), XBEN_ID, "maybe"], backend=backend) == 2
