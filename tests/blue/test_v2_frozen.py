# ruff: noqa: S603, S607  (git in a throwaway temp repository)
"""The v2 freeze (task 8.1): ``labs/blue/tools/v2_freeze.py`` and its check in the preflight.

``configs/blue/v2/frozen.json`` is in the repository (written 2026-11-30 for the round-3 pin
505a63d, after the gate held on the corrected data); most tests here build freezes in temporary
repositories that hold copies of the real v2 files, and the last one checks the real file against
the working tree. No model, no Docker, no network.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from ares.eval.blue.cases import REPO_ROOT

TOOLS = REPO_ROOT / "labs" / "blue" / "tools"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_frozen_test", TOOLS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{name}_frozen_test"] = mod
    spec.loader.exec_module(mod)
    return mod


fz = _load("v2_freeze")
pre = _load("v2_preflight")
lint = sys.modules["v2_lint"]
FIXTURE = REPO_ROOT / "tests/blue/fixtures/graph_core/siblings"
COPIED = (*sorted(p.relative_to(REPO_ROOT).as_posix() for p in FIXTURE.rglob("*")
                  if p.is_file()),
          "configs/blue/v2/ares-blue-v2.yaml", "configs/blue/v2/ares-blue-v2-sweep.yaml",
          "configs/blue/v2-study/budget.yaml", "configs/blue/v2-study/ceilings.yaml")
GOOD_COMMIT = "a" * 40


def _copy_repo(dest: Path) -> Path:
    for rel in COPIED:
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, out)
    return dest


@pytest.fixture(scope="module")
def quantities() -> dict[str, Any]:
    return fz.frozen_quantities()  # type: ignore[no-any-return]


def freeze_doc(quantities: dict[str, Any], commit: str = GOOD_COMMIT) -> dict[str, Any]:
    return {"version": fz.VERSION, "commit": commit, **json.loads(json.dumps(quantities))}


# --- the quantities ----------------------------------------------------------------------


def test_the_offer_hashes_do_not_depend_on_the_environment_or_the_order(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The system prompt embeds the scope allowlist and a scripted arm run leaves the variable set
    (found 2026-11-30: the sweep hash then differed between a fresh process and one that had hashed
    the other arm first). The frozen hashes are taken under the compiled default, whatever the
    environment and the order, and the variable is restored afterwards."""
    monkeypatch.setenv("ARES_TARGET_ALLOWLIST", "10.9.9.9,example.invalid")
    sweep_first = fz.scripted_offer("ares-blue-v2-sweep")
    plain = fz.scripted_offer("ares-blue-v2")
    sweep_second = fz.scripted_offer("ares-blue-v2-sweep")
    assert sweep_first == sweep_second
    monkeypatch.delenv("ARES_TARGET_ALLOWLIST")
    assert fz.scripted_offer("ares-blue-v2") == plain
    assert fz.scripted_offer("ares-blue-v2-sweep") == sweep_first
    import os

    assert "ARES_TARGET_ALLOWLIST" not in os.environ  # restored to what it was (unset)


def test_the_quantities_cover_both_v2_arms_and_are_deterministic(
        quantities: dict[str, Any]) -> None:
    assert set(quantities["arms"]) == {"ares-blue-v2", "ares-blue-v2-sweep"}
    for arm, entry in quantities["arms"].items():
        assert entry["config"] == f"configs/blue/v2/{arm}.yaml"
        for key in ("config_sha256", "prompt_sha256", "tool_schemas_sha256"):
            assert len(entry[key]) == 64
    assert len(quantities["budget_sha256"]) == len(quantities["ceilings_sha256"]) == 64
    assert fz.frozen_quantities() == quantities  # two scripted runs, identical hashes
    # the two arms are offered different prompts and tools, so the hashes are not shared
    a, b = quantities["arms"].values()
    assert a["prompt_sha256"] != b["prompt_sha256"]
    assert a["tool_schemas_sha256"] != b["tool_schemas_sha256"]


def test_the_scripted_runs_complete_and_offer_the_documented_tools(
        tmp_path: Path) -> None:
    """The sweep script enters every phase, so the tool schemas hashed are the whole surface."""
    seen: dict[str, set[str]] = {}
    real = fz.canon

    def spy(value: Any) -> str:
        if isinstance(value, dict) and value and all(isinstance(v, dict) and "function" in v
                                                     for v in value.values()):
            seen[str(len(seen))] = set(value)
        return real(value)  # type: ignore[no-any-return]

    fz.canon = spy
    try:
        fz.scripted_offer("ares-blue-v2")
        fz.scripted_offer("ares-blue-v2-sweep")
    finally:
        fz.canon = real
    single, sweep = seen["0"], seen["1"]
    assert {"read_many", "graph_query", "shell", "run_tests", "edit", "submit"} <= single
    assert {"finish_analysis", "sweep_query", "finish_sweep", "finish_patch", "back_to_patch",
            "graph_query", "submit"} <= sweep
    assert "retest" not in single | sweep  # exploit-blind


# --- verify ------------------------------------------------------------------------------


def test_an_unchanged_tree_matches_its_freeze(quantities: dict[str, Any]) -> None:
    assert fz.check_frozen(freeze_doc(quantities)) == []


def test_a_changed_config_file_is_named(tmp_path: Path, quantities: dict[str, Any]) -> None:
    repo = _copy_repo(tmp_path / "repo")
    cfg = repo / "configs/blue/v2/ares-blue-v2.yaml"
    data = yaml.safe_load(cfg.read_text())
    data["guard"] = False
    cfg.write_text(yaml.safe_dump(data))
    problems = fz.check_frozen(freeze_doc(quantities), repo)
    assert problems == ["ares-blue-v2: the configuration differs from the freeze "
                        "(config_sha256)"]


def test_a_changed_comment_policy_changes_the_prompt_hash(tmp_path: Path,
                                                          quantities: dict[str, Any]) -> None:
    repo = _copy_repo(tmp_path / "repo")
    cfg = repo / "configs/blue/v2/ares-blue-v2-sweep.yaml"
    data = yaml.safe_load(cfg.read_text())
    data["comment_policy"] = "stripped-first" if data.get("comment_policy") != "stripped-first" \
        else "raw"
    cfg.write_text(yaml.safe_dump(data))
    problems = fz.check_frozen(freeze_doc(quantities), repo)
    assert "ares-blue-v2-sweep: the system prompt differs from the freeze (prompt_sha256)" \
        in problems
    assert "ares-blue-v2-sweep: the configuration differs from the freeze (config_sha256)" \
        in problems
    assert not any(p.startswith("ares-blue-v2:") for p in problems)  # the other arm is untouched


def test_a_turned_off_graph_changes_the_tool_schemas_or_fails_closed(
        tmp_path: Path, quantities: dict[str, Any]) -> None:
    """With the graph off ``graph_query`` is not offered: the scripted run cannot complete, and
    the verify refuses instead of passing (fail closed)."""
    repo = _copy_repo(tmp_path / "repo")
    cfg = repo / "configs/blue/v2/ares-blue-v2.yaml"
    data = yaml.safe_load(cfg.read_text())
    data["graph"] = False
    cfg.write_text(yaml.safe_dump(data))
    problems = fz.check_frozen(freeze_doc(quantities), repo)
    assert problems and (any("cannot be recomputed" in p for p in problems)
                         or any("tool schemas differs" in p for p in problems)
                         or any("configuration differs" in p for p in problems))


@pytest.mark.parametrize("rel,key,label", [
    ("configs/blue/v2-study/budget.yaml", "budget_sha256", "study budget"),
    ("configs/blue/v2-study/ceilings.yaml", "ceilings_sha256", "study ceilings")])
def test_a_changed_budget_or_ceilings_file_is_named(tmp_path: Path, quantities: dict[str, Any],
                                                    rel: str, key: str, label: str) -> None:
    repo = _copy_repo(tmp_path / "repo")
    f = repo / rel
    f.write_text(f.read_text() + "# edited after the freeze\n")
    assert fz.check_frozen(freeze_doc(quantities), repo) == [
        f"the {label} file differs from the freeze ({key})"]


def test_a_freeze_with_a_missing_arm_or_an_unknown_version_is_refused(
        quantities: dict[str, Any]) -> None:
    doc = freeze_doc(quantities)
    del doc["arms"]["ares-blue-v2-sweep"]
    assert fz.check_frozen(doc) == ["configs/blue/v2/frozen.json: no entry for arm "
                                    "ares-blue-v2-sweep"]
    assert "unknown version" in fz.check_frozen({**freeze_doc(quantities), "version": 9})[0]


# --- write -------------------------------------------------------------------------------


def _log(run_dir: Path, *, rounds: int = 1) -> str:
    """A dev log of ``rounds`` round blocks. The blocks carry NO gate flag: the gate is computed
    from the run data (tests/eval/blue/test_v2_gate.py), here it is injected."""
    return "\n".join(f"# round {n}\n" + lint.round_block(run_dir, n, "cfg" + str(n))
                     for n in range(1, rounds + 1))


def _gate(held: bool, round_no: int = 1) -> Any:
    """An injected gate result with the shape ``v2_gate.compute_gate`` returns."""
    parts = {k: {"held": held or k != "a", "n": 3} for k in "abcde"}
    return lambda: {"round": round_no, "held": held, "parts": parts,
                    "problems": [] if held else ["(a): case c-1: ares-blue-sweep 3 of 3, "
                                                 "ares-blue-v2-sweep 1 of 3 (a drop of more "
                                                 "than one third)"]}


def _runs(tmp: Path, name: str = "dev1", n: int = 6) -> Path:
    d = tmp / name
    d.mkdir()
    rows = [json.dumps({"run_id": f"ares-blue-v2/raw@abcd1234|b0b0b0b0:case-{i}:blind:0",
                        "case_id": f"case-{i}"}) for i in range(n)]
    (d / "runs.jsonl").write_text("\n".join(rows) + "\n")
    return d


def test_the_freeze_is_written_when_the_gate_held_and_the_dev_log_is_complete(
        tmp_path: Path, quantities: dict[str, Any]) -> None:
    repo = _copy_repo(tmp_path / "repo")
    runs = _runs(tmp_path)
    out = repo / fz.FROZEN
    problems = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                               log_text=_log(runs), gate=_gate(True), offer=lambda a, r: {
                                   "prompt_sha256": quantities["arms"][a]["prompt_sha256"],
                                   "tool_schemas_sha256": quantities["arms"][a][
                                       "tool_schemas_sha256"]})
    assert problems == [] and out.is_file()
    data = json.loads(out.read_text())
    assert data["version"] == 1 and data["commit"] == GOOD_COMMIT
    assert data["arms"] == quantities["arms"] and data["budget_sha256"]
    # the gate's aggregates are recorded; no problem text (which may name a case) is
    assert data["freeze_gate"]["round"] == 1 and set(data["freeze_gate"]["parts"]) == set("abcde")
    assert "problems" not in data["freeze_gate"] and "c-1" not in out.read_text()
    assert fz.check_frozen(data, repo) == []  # a real scripted run agrees with what was written
    # never rewritten
    again = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                            log_text=_log(runs), gate=_gate(True))
    assert any("already exists" in p and "never rewritten" in p for p in again)


def test_no_freeze_when_the_computed_gate_did_not_hold(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    runs = _runs(tmp_path)
    problems = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                               log_text=_log(runs), gate=_gate(False))
    assert any("freeze gate did not hold at round 1 (computed from the run data)" in p
               for p in problems)
    assert any(p.startswith("(a) NOT met") for p in problems)  # each part is named
    assert any("a drop of more than one third" in p for p in problems)  # and each reason
    assert not (repo / fz.FROZEN).exists()


def test_no_freeze_after_a_third_round_without_the_gate(tmp_path: Path) -> None:
    """Spec "Gate not met after three rounds": no frozen.json is written."""
    repo = _copy_repo(tmp_path / "repo")
    runs = _runs(tmp_path)
    problems = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                               log_text=_log(runs, rounds=3), gate=_gate(False, round_no=3))
    assert any("did not hold at round 3" in p for p in problems)
    assert not (repo / fz.FROZEN).exists()


def test_a_hand_written_gate_flag_in_the_dev_log_is_not_read(tmp_path: Path) -> None:
    """The old gate was ``"gate_held": true`` in the last round block. A block that says so, over
    run data that does not hold the gate, freezes nothing."""
    repo = _copy_repo(tmp_path / "repo")
    runs = _runs(tmp_path)
    log = f"# round 1\n{lint.round_block(runs, 1, 'cfg1', gate_held=True)}"
    problems = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                               log_text=log, gate=_gate(False))
    assert any("did not hold" in p for p in problems) and not (repo / fz.FROZEN).exists()
    # and without the flag the same data and an injected passing gate freeze (the flag is moot)
    ok = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True,
                         log_text=_log(runs), gate=_gate(True),
                         offer=lambda a, r: fz.scripted_offer(a, repo))
    assert ok == [] and (repo / fz.FROZEN).is_file()


def test_the_freeze_refuses_with_an_unlogged_dev_run(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    logged = _runs(tmp_path, "logged", n=6)
    unlogged = _runs(tmp_path, "unlogged", n=4)  # a dev run the dev log does not list
    problems = fz.write_frozen(repo, dev_run_dirs=[logged, unlogged], commit=GOOD_COMMIT,
                               clean=True, log_text=_log(logged), gate=_gate(True))
    assert any(str(unlogged) in p and "does not list" in p for p in problems)
    assert not (repo / fz.FROZEN).exists()


def test_no_freeze_without_rounds_or_from_a_dirty_tree(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    runs = _runs(tmp_path)
    none = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=True, log_text="",
                           gate=_gate(True))
    assert any("lists no round" in p for p in none)
    dirty = fz.write_frozen(repo, dev_run_dirs=[runs], commit=GOOD_COMMIT, clean=False,
                            log_text=_log(runs), gate=_gate(True))
    assert any("worktree is not clean" in p for p in dirty)
    assert not (repo / fz.FROZEN).exists()


# --- the preflight refuses a different hash ---------------------------------------------------


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _git_repo(tmp: Path, quantities: dict[str, Any]) -> tuple[Path, str]:
    repo = _copy_repo(tmp / "repo")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "freeze base")
    base = git(repo, "rev-parse", "HEAD")
    (repo / fz.FROZEN).write_text(json.dumps(freeze_doc(quantities, base)))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "frozen.json")
    return repo, base


def test_the_preflight_accepts_an_unchanged_freeze(tmp_path: Path,
                                                   quantities: dict[str, Any]) -> None:
    repo, _base = _git_repo(tmp_path, quantities)
    assert pre.check_frozen_file(pre.Git(repo), repo) == []


def test_the_preflight_refuses_a_different_hash(tmp_path: Path,
                                                quantities: dict[str, Any]) -> None:
    repo, _base = _git_repo(tmp_path, quantities)
    cfg = repo / "configs/blue/v2/ares-blue-v2-sweep.yaml"
    cfg.write_text(cfg.read_text() + "# one more comment\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "tuned after the freeze")
    problems = pre.check_frozen_file(pre.Git(repo), repo)
    assert problems == ["ares-blue-v2-sweep: the configuration differs from the freeze "
                        "(config_sha256)"]


def test_the_preflight_refuses_when_nothing_is_frozen(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    problems = pre.check_frozen_file(pre.Git(repo), repo)
    assert problems == ["configs/blue/v2/frozen.json does not exist: nothing is frozen (task 8.1)"]


def test_the_repository_freeze_matches_the_working_tree() -> None:
    """The real ``frozen.json`` (round-3 pin 505a63d): the v2 configs, system prompts, tool
    schemas, budget and ceilings are byte-for-byte what was frozen. A change to any of them is a
    new study (design 10.2), so this fails on it."""
    real = json.loads((REPO_ROOT / "configs/blue/v2/frozen.json").read_text(encoding="utf-8"))
    assert real["commit"] == "505a63dce8df0fdfd05a96da0d699ce9cb23a410"
    assert set(real["arms"]) == {"ares-blue-v2", "ares-blue-v2-sweep"}
    assert real["freeze_gate"]["round"] == 3
    assert all(p["held"] for p in real["freeze_gate"]["parts"].values())
    assert fz.check_frozen(real) == []


def test_the_preflight_checks_the_freeze_commit(tmp_path: Path, quantities: dict[str, Any]) -> None:
    repo, _base = _git_repo(tmp_path, quantities)
    f = repo / fz.FROZEN
    for commit, needle in (("nope", "40-hex"), ("b" * 40, "does not exist")):
        f.write_text(json.dumps(freeze_doc(quantities, commit)))
        assert any(needle in p for p in pre.check_frozen_file(pre.Git(repo), repo))
    # a commit that exists but is not an ancestor of HEAD
    git(repo, "checkout", "-q", "--orphan", "side")
    git(repo, "rm", "-rfq", ".")
    (repo / "x.txt").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "orphan")
    side = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    f.write_text(json.dumps(freeze_doc(quantities, side)))
    problems = pre.check_frozen_file(pre.Git(repo), repo)
    assert any("is not an ancestor of HEAD" in p for p in problems)


def test_the_verify_command_refuses_without_a_freeze(tmp_path: Path,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    assert fz.main(["verify", "--frozen", str(tmp_path / "frozen.json")]) == 1
    assert "nothing is frozen" in capsys.readouterr().out
