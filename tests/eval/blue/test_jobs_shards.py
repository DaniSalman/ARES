"""``ares eval blue --jobs N``: process shards over one shared spend ledger.

The shard arithmetic, the merge of the shard outputs, the run loop's ``shard`` setting and the
CLI's ``--jobs`` / ``--shard`` rules, with fakes only: no container, no model, no network. (The
spend ledger's concurrency is in ``test_spend_concurrency.py``.)"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from miniapp import mini_case  # noqa: E402
from test_run_wiring import OK, FakeExecutor  # noqa: E402

from ares import cli  # noqa: E402
from ares.eval.blue import arms  # noqa: E402
from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue import shards as sh  # noqa: E402
from ares.eval.blue.protocol import (  # noqa: E402
    Budget,
    RemediationResult,
    RemediationTask,
    Usage,
    read_jsonl,
)
from ares.eval.blue.run import RunConfig, run_eval  # noqa: E402
from ares.eval.blue.v2_order import flat_runs, run_order  # noqa: E402

STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)
NAMES = ("rec-a", "rec-b", "rec-c")


# --- the shard arithmetic -------------------------------------------------------------------


@pytest.mark.parametrize("spec", ["0/1", "0/2", "1/2", "3/4"])
def test_a_valid_shard_parses(spec: str) -> None:
    k, n = spec.split("/")
    assert sh.parse_shard(spec) == (int(k), int(n))


@pytest.mark.parametrize("spec", ["", "2", "a/b", "2/2", "-1/2", "0/0", "0/5", "1/", "/2", "0/-2"])
def test_a_bad_shard_is_refused(spec: str) -> None:
    with pytest.raises(sh.ShardError):
        sh.parse_shard(spec)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_every_cell_belongs_to_exactly_one_shard(n: int) -> None:
    for cell in range(37):
        owners = [k for k in range(n) if sh.in_shard(cell, (k, n))]
        assert owners == [cell % n]
        assert sh.in_shard(cell, None)  # no shard: every cell


def test_the_sequential_run_is_one_shard_of_one() -> None:
    assert all(sh.in_shard(c, (0, 1)) for c in range(10))
    assert sh.validate_shard(None) is None
    for bad in [(0, 0), (2, 2), (0, sh.MAX_JOBS + 1), (-1, 2)]:
        with pytest.raises(sh.ShardError):
            sh.validate_shard(bad)


def test_the_shard_directories_are_distinct_and_inside_out(tmp_path: Path) -> None:
    dirs = sh.shard_dirs(tmp_path / "o", 3)
    assert len({d for d in dirs}) == 3
    assert all(d.is_relative_to(tmp_path / "o" / sh.SHARDS_DIR) for d in dirs)
    assert sh.shard_dir(tmp_path / "o", 1, 3) == dirs[1]


def test_a_sequential_out_and_shards_of_another_n_are_refused(tmp_path: Path) -> None:
    out = tmp_path / "o"
    assert sh.layout_problems(out, 2) == []
    out.mkdir()
    (out / "runs.jsonl").write_text("{}\n")
    assert "sequential run" in sh.layout_problems(out, 2)[0]
    (out / sh.SHARDS_DIR / "shard-0of2").mkdir(parents=True)  # a parallel run's out: resumable
    assert sh.layout_problems(out, 2) == []
    assert "another --jobs" in sh.layout_problems(out, 3)[0]


# --- the merge --------------------------------------------------------------------------------


def _shard(tmp: Path, name: str, runs: list[str], *, stats: list[str] = (),  # type: ignore[assignment]
           excluded: dict[str, list[str]] | None = None,
           traces: dict[str, str] | None = None) -> Path:
    d = tmp / name
    d.mkdir(parents=True)
    (d / "runs.jsonl").write_text("".join(json.dumps({"run_id": r}) + "\n" for r in runs))
    if stats:
        (d / "v2_runstats.jsonl").write_text("".join(s + "\n" for s in stats))
    if excluded is not None:
        (d / "excluded.json").write_text(json.dumps(excluded))
    for fname, body in (traces or {}).items():
        (d / "traces").mkdir(exist_ok=True)
        (d / "traces" / fname).write_text(body)
    return d


def test_the_merge_combines_runs_stats_exclusions_and_traces(tmp_path: Path) -> None:
    a = _shard(tmp_path, "a", ["r1", "r2"], stats=['{"run_id": "r1"}'], excluded={"c1": ["x"]},
               traces={"t1.jsonl": "one"})
    b = _shard(tmp_path, "b", ["r3"], stats=['{"run_id": "r3"}'],
               excluded={"c1": ["x", "y"], "c2": ["z"]}, traces={"t2.jsonl": "two"})
    out = tmp_path / "out"
    merged = sh.merge_shards(out, [a, b])
    assert merged == out / "runs.jsonl"
    assert [json.loads(x)["run_id"] for x in merged.read_text().splitlines()] == ["r1", "r2", "r3"]
    assert [json.loads(x)["run_id"] for x in (out / "v2_runstats.jsonl").read_text().splitlines()
            ] == ["r1", "r3"]
    assert json.loads((out / "excluded.json").read_text()) == {"c1": ["x", "y"], "c2": ["z"]}
    assert (out / "traces" / "t1.jsonl").read_text() == "one"
    assert (out / "traces" / "t2.jsonl").read_text() == "two"
    assert (a / "runs.jsonl").is_file() and (b / "traces" / "t2.jsonl").is_file()  # shards stay
    assert not (out / "spend.jsonl").exists()  # a per-shard ledger is never copied (double count)


def test_the_merge_refuses_a_run_that_two_shards_hold(tmp_path: Path) -> None:
    a = _shard(tmp_path, "a", ["r1", "r2"])
    b = _shard(tmp_path, "b", ["r2"])
    with pytest.raises(sh.ShardError, match="r2 is in both"):
        sh.merge_shards(tmp_path / "out", [a, b])
    assert not (tmp_path / "out" / "runs.jsonl").exists()  # nothing half-written


def test_the_merge_refuses_a_trace_with_other_content_and_a_line_that_is_not_a_run(
        tmp_path: Path) -> None:
    a = _shard(tmp_path, "a", ["r1"], traces={"t.jsonl": "one"})
    b = _shard(tmp_path, "b", ["r2"], traces={"t.jsonl": "other"})
    with pytest.raises(sh.ShardError, match="other content"):
        sh.merge_shards(tmp_path / "out", [a, b])
    c = _shard(tmp_path, "c", [])
    (c / "runs.jsonl").write_text("not json\n")
    with pytest.raises(sh.ShardError, match="not a run record"):
        sh.merge_shards(tmp_path / "out2", [c])


def test_an_empty_shard_merges_to_an_empty_run_file(tmp_path: Path) -> None:
    a = _shard(tmp_path, "a", [])
    (tmp_path / "e").mkdir()  # a shard that never started: no files at all
    merged = sh.merge_shards(tmp_path / "out", [a, tmp_path / "e"])
    assert merged.read_text() == ""


# --- the run loop owns only its cells ---------------------------------------------------------


class _Arm:
    def __init__(self, name: str, log: list[tuple[str, str]]) -> None:
        self.name, self.log = name, log

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.log.append((self.name, task.case_id))
        return RemediationResult(diff="", usage=Usage(tool_calls=1))


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, str]]]:
    log: list[tuple[str, str]] = []
    for name in NAMES:
        arms.register(name, lambda _ctx, n=name: _Arm(n, log), replace=True)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), {}))
    yield log
    for name in NAMES:
        arms._REGISTRY.pop(name, None)


def _launch(tmp: Path, out: str, cases: list[Any], **kw: Any) -> list[Any]:
    base: dict[str, Any] = {"arms": NAMES, "budget": STUDY, "commit": "c0ffee", "repetitions": 3,
                            "rotate_arms": True}
    run_eval(cases, RunConfig(**{**base, **kw}), executor=FakeExecutor(tmp),  # type: ignore[arg-type]
             egress_check=lambda: OK, out_dir=tmp / out)
    return list(read_jsonl(tmp / out / "runs.jsonl"))


def _key(r: Any) -> tuple[str, str, int, str]:
    return (r.case_id, r.exposure, r.repetition, r.arm)


def test_shards_run_disjoint_complete_cells_that_add_up_to_the_sequential_run(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]]) -> None:
    cases = [make_case("case-a"), make_case("case-b")]
    whole = {_key(r) for r in _launch(tmp_path, "whole", cases)}
    assert len(whole) == 18
    for n in (2, 3):
        got: list[tuple[str, str, int, str]] = []
        for k in range(n):
            rows = _launch(tmp_path, f"s{n}-{k}", cases, shard=(k, n))
            cells = {(r.case_id, r.repetition) for r in rows}
            assert all(sum(1 for r in rows if (r.case_id, r.repetition) == c) == 3
                       for c in cells)  # every arm of an owned cell is here
            got += [_key(r) for r in rows]
        assert len(got) == len(set(got)) and set(got) == whole  # no cell twice, none lost


def test_a_shard_keeps_the_global_rotation_and_the_cell_numbering(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]]) -> None:
    cases = [make_case("case-a"), make_case("case-b")]
    want = flat_runs(run_order(["case-a", "case-b"], list(NAMES), repetitions=3))
    rig.clear()
    _launch(tmp_path, "s1", cases, shard=(1, 2))
    cells = run_order(["case-a", "case-b"], list(NAMES), repetitions=3)
    expect = [(arm, c.case_id) for c in cells if c.index % 2 == 1 for arm in c.arms]
    assert rig == expect and len(want) == 18
    assert len({arm for arm, _ in rig[::3]}) > 1  # the rotation is the global one, not a restart


def test_a_resumed_shard_skips_what_it_already_ran(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]]) -> None:
    cases = [make_case("case-a")]
    first = _launch(tmp_path, "s0", cases, shard=(0, 2))
    rig.clear()
    again = _launch(tmp_path, "s0", cases, shard=(0, 2))
    assert rig == [] and len(again) == len(first) == 6  # cells 0 and 2 of 3: two cells


def test_the_run_loop_refuses_an_invalid_shard(tmp_path: Path, make_case: Any) -> None:
    with pytest.raises(sh.ShardError):
        _launch(tmp_path, "x", [make_case("c")], shard=(2, 2))


# --- the CLI ----------------------------------------------------------------------------------


def _argv(tmp: Path, *extra: str) -> list[str]:
    return ["eval", "blue", "--split", "dev", "--manifest", str(tmp / "absent.yaml"), "--out",
            str(tmp / "out"), "--arms", ",".join(NAMES), "--spend-ledger",
            str(tmp / "ledger" / "spend.jsonl"), "--repetitions", "3", "--rotate-arms", *extra]


def _args(tmp: Path, *extra: str) -> Any:
    return cli.build_parser().parse_args(_argv(tmp, *extra))


def test_the_flags_default_to_the_sequential_run(tmp_path: Path) -> None:
    a = _args(tmp_path)
    assert a.jobs == 1 and a.shard is None
    b = _args(tmp_path, "--jobs", "3")
    assert b.jobs == 3


@pytest.mark.parametrize("extra", [["--jobs", "0"], ["--jobs", "5"], ["--jobs", "-2"],
                                   ["--shard", "2/2"], ["--shard", "x"],
                                   ["--jobs", "2", "--shard", "0/2"]])
def test_a_bad_jobs_or_shard_is_refused_before_anything_starts(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]) -> None:
    assert cli.main(_argv(tmp_path, *extra)) == 2
    assert "ABORTED" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_jobs_needs_a_split_and_a_fresh_or_same_n_out(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = [a for a in _argv(tmp_path, "--jobs", "2") if a not in ("--split", "dev")]
    assert cli.main(argv) == 2 and "--split" in capsys.readouterr().err
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "runs.jsonl").write_text("{}\n")
    assert cli.main(_argv(tmp_path, "--jobs", "2")) == 2
    assert "sequential run" in capsys.readouterr().err


def test_jobs_refuses_a_ledger_inside_a_shard_work_root(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "out" / "shards" / "shard-0of2" / "work" / "spend.jsonl"
    argv = _argv(tmp_path, "--jobs", "2")
    argv[argv.index("--spend-ledger") + 1] = str(ledger)
    assert cli.main(argv) == 2 and "inside the run's work root" in capsys.readouterr().err


def test_a_shard_child_runs_a_sequential_run_of_its_cells(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run_blue(args: Any, manifest: Path, out: Path, runner: Any, freeze: Any) -> int:
        seen["shard_spec"] = args.shard_spec
        seen["out"] = out
        return 0

    monkeypatch.setattr(cli, "_run_blue", fake_run_blue)
    assert cli.main(_argv(tmp_path, "--shard", "1/3")) == 0
    assert seen == {"shard_spec": (1, 3), "out": tmp_path / "out"}


def test_compose_cases_refuse_a_shard(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest",
                        lambda _p: type("M", (), {"cases": (mini_case(),)})())
    monkeypatch.setattr("ares.eval.blue.sandbox.available_runtime", lambda: "docker")
    monkeypatch.setattr("ares.eval.blue.compose.is_compose_case", lambda _c, _r: True)
    argv = _argv(tmp_path, "--shard", "0/2")
    argv[argv.index("--manifest") + 1] = str(manifest)
    assert cli.main(argv) == 2
    assert "compose cases do not run with --jobs" in capsys.readouterr().err


def _fake_spawn(tmp: Path, cases: list[Any], *, threads: bool = False, fail: int | None = None,
                spawned: list[list[dict[str, Any]]] | None = None) -> Any:
    """A stand-in for the process spawner that runs each shard's ``run_eval`` in this process
    (its own ``--out``, work root and executor, as a real shard has)."""
    def one(i: int, ns: dict[str, Any], log: Path) -> int:
        k, n = sh.parse_shard(ns["shard"])
        cfg = RunConfig(arms=NAMES, budget=STUDY, commit="c0ffee", repetitions=ns["repetitions"],
                        rotate_arms=ns["rotate_arms"], shard=(k, n))
        work = Path(ns["out"]) / "work"
        work.mkdir(parents=True, exist_ok=True)
        run_eval(cases, cfg, executor=FakeExecutor(work),  # type: ignore[arg-type]
                 egress_check=lambda: OK, out_dir=Path(ns["out"]))
        log.write_text("done\n")
        return 7 if fail == i else 0

    def spawn(namespaces: list[dict[str, Any]], logs: list[Path]) -> list[int]:
        if spawned is not None:
            spawned.append(namespaces)
        codes = [0] * len(namespaces)

        def go(i: int) -> None:
            codes[i] = one(i, namespaces[i], logs[i])

        if threads:
            ts = [threading.Thread(target=go, args=(i,)) for i in range(len(namespaces))]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        else:
            for i in range(len(namespaces)):
                go(i)
        return codes

    return spawn


@pytest.mark.parametrize("threads", [False, True])
def test_jobs_runs_the_shards_and_merges_one_complete_out(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]],
        capsys: pytest.CaptureFixture[str], threads: bool) -> None:
    cases = [make_case("case-a"), make_case("case-b")]
    args = _args(tmp_path, "--jobs", "2")
    spawned: list[list[dict[str, Any]]] = []
    out = tmp_path / "out"
    rc = cli._run_jobs(args, tmp_path / "absent.yaml", out, None,
                       spawn=_fake_spawn(tmp_path, cases, threads=threads, spawned=spawned))
    assert rc == 0, capsys.readouterr().err
    (namespaces,) = spawned
    assert [(ns["jobs"], ns["shard"]) for ns in namespaces] == [(1, "0/2"), (1, "1/2")]
    outs = [ns["out"] for ns in namespaces]
    assert len(set(outs)) == 2 and all(Path(o).is_relative_to(out / "shards") for o in outs)
    assert all(ns["spend_ledger"] == str(tmp_path / "ledger" / "spend.jsonl")
               for ns in namespaces)  # one ledger for every shard
    runs = list(read_jsonl(out / "runs.jsonl"))
    want = flat_runs(run_order(["case-a", "case-b"], list(NAMES), repetitions=3))
    assert sorted(_key(r) for r in runs) == sorted(want)  # every cell exactly once
    assert (out / "summary.json").is_file() and (out / "summary.md").is_file()
    info = json.loads((out / "jobs.json").read_text())
    assert info["jobs"] == 2 and [s["exit_code"] for s in info["shards"]] == [0, 0]
    assert all(Path(s["log"]).is_file() for s in info["shards"])


def test_a_failed_shard_does_not_lose_the_runs_of_the_others(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]],
        capsys: pytest.CaptureFixture[str]) -> None:
    cases = [make_case("case-a")]
    out = tmp_path / "out"
    rc = cli._run_jobs(_args(tmp_path, "--jobs", "2"), tmp_path / "absent.yaml", out, None,
                       spawn=_fake_spawn(tmp_path, cases, fail=1))
    assert rc == 7  # the failing shard's exit code is the run's
    assert "1 of 2 shard(s) did not finish cleanly" in capsys.readouterr().err
    assert len(list(read_jsonl(out / "runs.jsonl"))) == 9  # three cells x three arms, all merged
    assert json.loads((out / "jobs.json").read_text())["shards"][1]["exit_code"] == 7


def test_a_second_jobs_run_over_the_same_out_resumes_and_runs_nothing_twice(
        tmp_path: Path, make_case: Any, rig: list[tuple[str, str]]) -> None:
    cases = [make_case("case-a")]
    out = tmp_path / "out"
    spawn = _fake_spawn(tmp_path, cases)
    assert cli._run_jobs(_args(tmp_path, "--jobs", "2"), tmp_path / "absent.yaml", out, None,
                         spawn=spawn) == 0
    ran = len(rig)
    assert cli._run_jobs(_args(tmp_path, "--jobs", "2"), tmp_path / "absent.yaml", out, None,
                         spawn=spawn) == 0
    assert len(rig) == ran  # nothing ran again
    assert len(list(read_jsonl(out / "runs.jsonl"))) == 9


def test_the_real_spawner_runs_children_through_the_shard_entry_point(
        tmp_path: Path) -> None:
    """Two real ``spawn`` processes run ``ares.cli._shard_main``: each runs the CLI over its own
    out and logs its output; a run that needs a missing manifest ends with the CLI's own exit
    code, and nothing is shared but the arguments."""
    out = tmp_path / "out"
    base = {k: v for k, v in vars(_args(tmp_path, "--jobs", "2")).items() if k != "func"}
    nss, logs = [], []
    for k in range(2):
        d = out / f"s{k}"
        d.mkdir(parents=True)
        nss.append({**base, "jobs": 1, "shard": f"{k}/2", "out": str(d)})
        logs.append(d / "shard.log")
    assert cli._spawn_shards(nss, logs) == [2, 2]  # "Blue manifest not found": ABORTED, rc 2
    assert all("ABORTED: Blue manifest not found" in lg.read_text() for lg in logs)
