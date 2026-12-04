# ruff: noqa: S603, S607  (git in a throwaway temp repository)
"""The v2 confirmatory launcher's preconditions (task 6.4): ``labs/blue/tools/v2_preflight.py``.

No model, no Docker, no network: temporary git repositories for the git checks, the repository's
own files (read only) for the pin, budget and configuration checks.
"""

from __future__ import annotations

import hashlib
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

from ares.eval.blue.arms import config_identity
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Budget, budget_hash
from ares.eval.blue.run import RunConfig
from ares.eval.blue.v2_runstats import RunStatsConfig

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "v2_preflight.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v2_preflight_under_test", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_preflight_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


pre = _load()
import v2_freeze as freeze  # noqa: E402  (the sibling tool; its directory is on sys.path now)

ARMS = list(pre.STUDY_ARMS)
FRESH = [f"fresh-{i:02d}" for i in range(12)]  # opaque stand-ins, no real case id
FIXTURE_FILES = tuple(sorted(
    p.relative_to(REPO_ROOT).as_posix()
    for p in (REPO_ROOT / "tests/blue/fixtures/graph_core/siblings").rglob("*") if p.is_file()))
CONFIG_FILES = (*FIXTURE_FILES, "configs/blue/v2/ares-blue-v2.yaml",
                "configs/blue/v2/ares-blue-v2-sweep.yaml", "configs/blue/v2/frozen-pins.json",
                "configs/blue/v2-study/budget.yaml",
                "configs/blue/v2-study/ceilings.yaml", "configs/blue/ares-blue.yaml",
                "configs/blue/dev-screen/budget.yaml", "pyproject.toml",
                "src/ares/eval/blue/arms/baseline.py", "src/ares/blue/loop.py")


def git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "user.email=t@example.invalid", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def commit(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


_QUANTITIES: dict[str, Any] = {}


def good_frozen(commit: str) -> dict[str, Any]:
    """A freeze of the repository's own v2 files (computed once: a scripted run per arm)."""
    if not _QUANTITIES:
        _QUANTITIES.update(freeze.frozen_quantities())
    return {"version": freeze.VERSION, "commit": commit, **_QUANTITIES}


def make_repo(tmp: Path, *, files: tuple[str, ...] = ()) -> tuple[Path, str, str]:
    """A repo with the amendment commit, then a descendant run commit (HEAD). With ``files``
    the repo first holds them (the freeze commit) and ``frozen.json`` recording that commit."""
    repo = tmp / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel in files:
        dest = repo / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / rel, dest)
    if files:
        frozen_at = commit(repo, "freeze base")
        (repo / freeze.FROZEN).write_text(json.dumps(good_frozen(frozen_at)))
    (repo / "labs/blue").mkdir(parents=True, exist_ok=True)
    (repo / pre.AMENDMENT).write_text("# amendment\n")
    amendment = commit(repo, "amendment")
    (repo / "notes.txt").write_text("run commit\n")
    run = commit(repo, "run commit")
    return repo, amendment, run


def file_sha(rel: str) -> str:
    return hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest()


def good_pin(amendment: str, run: str, **over: Any) -> dict[str, Any]:
    settings = pre.default_settings({"comment_policy": "raw"})
    budget = Budget.model_validate(yaml.safe_load(
        (REPO_ROOT / pre.BUDGET_FILE).read_text(encoding="utf-8")))
    pin: dict[str, Any] = {
        "amendment_commit": amendment, "run_commit": run, "arms": ARMS,
        "config_identities": {a: config_identity(a, settings) for a in ARMS},
        "budget_hash": budget_hash(budget), "budget_sha256": file_sha(pre.BUDGET_FILE),
        "ceilings_sha256": file_sha(pre.CEILINGS_FILE), "spend_cap_usd": 9.0, "repetitions": 3,
        "temperature": 0.7, "model": "deepseek/deepseek-chat"}
    pin.update(over)
    return pin


@pytest.fixture
def repo3(tmp_path: Path) -> tuple[Path, str, str]:
    return make_repo(tmp_path)


# --- the pin block -----------------------------------------------------------------------


def test_the_pin_block_is_parsed_and_validated() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    parsed, problems = pre.parse_pin(f"text\n<!-- v2-run-pin: {json.dumps(pin)} -->\nmore\n")
    assert problems == [] and parsed == pin


@pytest.mark.parametrize("text,needle", [
    ("no block here", "no <!-- v2-run-pin"),
    ("<!-- v2-run-pin: {not json} -->", "not valid JSON"),
    ("<!-- v2-run-pin: [1] -->", "does not match"),  # the regex needs an object
])
def test_a_missing_or_broken_pin_block_is_refused(text: str, needle: str) -> None:
    pin, problems = pre.parse_pin(text)
    assert pin is None and problems
    if needle != "does not match":
        assert needle in problems[0]


def test_two_pin_blocks_are_refused() -> None:
    one = f"<!-- v2-run-pin: {json.dumps(good_pin('a' * 40, 'b' * 40))} -->"
    pin, problems = pre.parse_pin(one + "\n" + one)
    assert pin is None and "exactly one" in problems[0]


@pytest.mark.parametrize("change,needle", [
    ({"run_commit": "abc123"}, "run_commit must be a full 40-hex"),
    ({"budget_hash": "xyz"}, "budget_hash must be 8 hex"),
    ({"budget_sha256": "00"}, "budget_sha256 must be a sha256"),
    ({"spend_cap_usd": 0}, "spend_cap_usd must be a positive number"),
    ({"spend_cap_usd": True}, "spend_cap_usd must be a positive number"),
    ({"repetitions": 5}, "repetitions is 5; the study fixes 2"),
    ({"repetitions": 1}, "repetitions is 1; the study fixes 2"),
    ({"min_cases": 9}, "min_cases is below 12"),
    ({"cases_sha256": "nope"}, "cases_sha256 must be a sha256"),
    ({"arms": ARMS[:-1]}, "omits the arm 'ares-blue-v2-sweep'"),
    ({"config_identities": {"ares-blue": "x"}}, "config_identities lacks arm"),
])
def test_a_malformed_pin_names_the_problem(change: dict[str, Any], needle: str) -> None:
    problems = pre.check_pin_shape(good_pin("a" * 40, "b" * 40, **change))
    assert any(needle in p for p in problems), problems


@pytest.mark.parametrize("reps", [2, 3])
def test_the_pin_accepts_the_amendments_two_repetitions_and_the_designs_three(reps: int) -> None:
    assert pre.check_pin_shape(good_pin("a" * 40, "b" * 40, repetitions=reps)) == []


def test_a_pin_missing_a_key_is_refused() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    del pin["ceilings_sha256"]
    assert pre.check_pin_shape(pin) == ["pin: missing 'ceilings_sha256'"]


# --- git: clean worktree, pinned commit, amendment ancestor ------------------------------


def test_a_clean_worktree_at_the_pinned_commit_passes(repo3: tuple[Path, str, str]) -> None:
    repo, amendment, run = repo3
    git_ = pre.Git(repo)
    pin = good_pin(amendment, run)
    assert pre.check_worktree(git_, pin) == []
    assert pre.check_amendment(git_, pin) == []


def test_a_dirty_worktree_is_refused_tracked_or_untracked(repo3: tuple[Path, str, str]) -> None:
    repo, amendment, run = repo3
    git_, pin = pre.Git(repo), good_pin(amendment, run)
    (repo / "notes.txt").write_text("edited\n")
    assert "not clean" in pre.check_worktree(git_, pin)[0]
    git(repo, "checkout", "--", "notes.txt")
    assert pre.check_worktree(git_, pin) == []
    (repo / "stray.txt").write_text("x\n")
    problems = pre.check_worktree(git_, pin)
    assert problems and "not clean" in problems[0] and "stray.txt" in problems[0]


def test_head_must_be_the_pinned_run_commit(repo3: tuple[Path, str, str]) -> None:
    repo, amendment, run = repo3
    (repo / "later.txt").write_text("x\n")
    later = commit(repo, "later")
    problems = pre.check_worktree(pre.Git(repo), good_pin(amendment, run))
    assert problems == [f"HEAD is {later[:12]}, the amendment pins run commit {run[:12]}"]


def test_no_amendment_no_run(repo3: tuple[Path, str, str]) -> None:
    repo, _amendment, run = repo3
    problems = pre.check_amendment(pre.Git(repo), good_pin("c" * 40, run))
    assert len(problems) == 1 and "does not exist" in problems[0] and "no amendment" in problems[0]
    assert pre.AMENDMENT in problems[0]


def test_a_commit_without_the_amendment_file_is_not_the_amendment(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("no amendment yet\n")
    base = commit(repo, "base")
    (repo / "labs/blue").mkdir(parents=True)
    (repo / pre.AMENDMENT).write_text("# amendment\n")
    head = commit(repo, "amendment")
    problems = pre.check_amendment(pre.Git(repo), good_pin(base, head))
    assert problems == [f"commit {base[:12]} does not contain {pre.AMENDMENT}: not the amendment"]


def test_an_amendment_that_is_not_an_ancestor_of_head_is_refused(tmp_path: Path) -> None:
    repo, amendment, _run = make_repo(tmp_path)
    git(repo, "checkout", "-q", "--orphan", "other")
    git(repo, "rm", "-rfq", ".")
    (repo / "x.txt").write_text("unrelated history\n")
    head = commit(repo, "unrelated")
    problems = pre.check_amendment(pre.Git(repo), good_pin(amendment, head))
    assert any("not an ancestor of HEAD" in p for p in problems)


# --- baseline pins -------------------------------------------------------------------------


def test_the_baseline_and_shared_pins_hold_in_this_repository() -> None:
    pytest.importorskip("minisweagent")
    assert pre.check_baseline_pins() == []
    # the preflight's own computation equals the pin file (so it cannot drift from the test's)
    pins = json.loads((REPO_ROOT / pre.PINS_FILE).read_text(encoding="utf-8"))
    assert pre.baseline_pins() == pins["baseline-harness"]


def test_a_baseline_pin_mismatch_names_the_quantity(tmp_path: Path) -> None:
    pytest.importorskip("minisweagent")
    pins = json.loads((REPO_ROOT / pre.PINS_FILE).read_text(encoding="utf-8"))
    pins["baseline-harness"]["module_sha256"] = "0" * 64
    pins["baseline-harness"]["task_template_sha256"] = "1" * 64
    pins["baseline-harness"]["mini_swe_agent"] = "mini-swe-agent==0.0.0"
    pins["files"]["src/ares/blue/loop.py"] = "2" * 64
    f = tmp_path / "pins.json"
    f.write_text(json.dumps(pins))
    problems = pre.check_baseline_pins(f)
    assert any("sha256 of src/ares/eval/blue/arms/baseline.py differs" in p for p in problems)
    assert any("rendered task template differs" in p for p in problems)
    assert any("mini-swe-agent requirement differs" in p for p in problems)
    assert any("src/ares/blue/loop.py differs from the pin" in p for p in problems)
    assert all(p.startswith(("baseline-harness", "shared frozen file")) for p in problems)


def test_an_unverifiable_template_fails_closed(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> str:
        raise ImportError("No module named 'minisweagent'")

    monkeypatch.setattr(pre, "_baseline_template_sha", boom)
    problems = pre.check_baseline_pins()
    assert len(problems) == 1 and "cannot verify the rendered task template" in problems[0]


def test_a_missing_shared_file_is_refused(tmp_path: Path) -> None:
    pytest.importorskip("minisweagent")
    pins = json.loads((REPO_ROOT / pre.PINS_FILE).read_text(encoding="utf-8"))
    pins["files"]["configs/blue/does-not-exist.yaml"] = "3" * 64
    f = tmp_path / "pins.json"
    f.write_text(json.dumps(pins))
    assert any("does-not-exist.yaml is missing" in p for p in pre.check_baseline_pins(f))


# --- configuration identity ----------------------------------------------------------------


def test_the_configuration_identities_match_the_pin() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    assert pin["config_identities"]["baseline-harness"] is None
    assert pin["config_identities"]["ares-blue-v2"].startswith("ares-blue-v2/raw@")
    assert pre.check_config_identities(pin, pre.default_settings(pin)) == []


def test_a_differing_config_hash_is_refused_naming_the_arm(tmp_path: Path) -> None:
    pin = good_pin("a" * 40, "b" * 40)
    settings = pre.default_settings(pin)
    # a v2 config file that differs from the amendment's (guard switched off)
    src = yaml.safe_load((REPO_ROOT / "configs/blue/v2/ares-blue-v2.yaml").read_text())
    src["guard"] = False
    changed = tmp_path / "ares-blue-v2.yaml"
    changed.write_text(yaml.safe_dump(src))
    settings["blue_configs"] = {**settings["blue_configs"], "ares-blue-v2": changed}
    problems = pre.check_config_identities(pin, settings)
    assert len(problems) == 1 and problems[0].startswith("ares-blue-v2: configuration identity")
    # a different comment policy changes the identity of every real arm
    bad = pre.check_config_identities(pin, {**pre.default_settings(pin),
                                            "comment_policy": "spotlight"})
    assert {p.split(":")[0] for p in bad} >= {"ares-blue-sweep"}


def test_a_baseline_identity_in_the_pin_is_refused() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    pin["config_identities"]["baseline-harness"] = "baseline-harness/raw@deadbeef"
    problems = pre.check_config_identities(pin, pre.default_settings(pin))
    assert problems and problems[0].startswith("baseline-harness:")


# --- the budget and ceilings -----------------------------------------------------------------


def test_the_study_files_equal_the_pin() -> None:
    assert pre.check_study_files(good_pin("a" * 40, "b" * 40)) == []


def test_a_budget_hash_mismatch_refuses(tmp_path: Path) -> None:
    pin = good_pin("a" * 40, "b" * 40)
    assert any("budget hash is" in p for p in pre.check_study_files({**pin, "budget_hash":
                                                                     "00000000"}))
    # a budget file that differs from the amendment's (wall limit moved by one second)
    root = tmp_path / "r"
    (root / "configs/blue/v2-study").mkdir(parents=True)
    budget = yaml.safe_load((REPO_ROOT / pre.BUDGET_FILE).read_text())
    budget["max_wall_s"] += 1
    (root / pre.BUDGET_FILE).write_text(yaml.safe_dump(budget))
    shutil.copy(REPO_ROOT / pre.CEILINGS_FILE, root / pre.CEILINGS_FILE)
    problems = pre.check_study_files(pin, root)
    assert any("budget hash is" in p for p in problems)
    assert any("budget.yaml differs from the amendment's sha256" in p for p in problems)


def test_a_ceilings_hash_mismatch_refuses(tmp_path: Path) -> None:
    pin = good_pin("a" * 40, "b" * 40)
    root = tmp_path / "r"
    (root / "configs/blue/v2-study").mkdir(parents=True)
    shutil.copy(REPO_ROOT / pre.BUDGET_FILE, root / pre.BUDGET_FILE)
    ceilings = yaml.safe_load((REPO_ROOT / pre.CEILINGS_FILE).read_text())
    ceilings["max_cost_usd"] = 2.0
    (root / pre.CEILINGS_FILE).write_text(yaml.safe_dump(ceilings))
    assert pre.check_study_files(pin, root) == [
        "configs/blue/v2-study/ceilings.yaml differs from the amendment's sha256"]
    (root / pre.CEILINGS_FILE).unlink()
    assert "ceilings.yaml is missing" in pre.check_study_files(pin, root)[0]


# --- the arm list ----------------------------------------------------------------------------


def test_the_pinned_arm_list_passes() -> None:
    assert pre.check_arm_list(ARMS, {"arms": ARMS}) == []


@pytest.mark.parametrize("frozen", ["ares-blue", "ares-blue-sweep"])
def test_an_arm_list_that_omits_a_frozen_arm_is_refused(frozen: str) -> None:
    problems = pre.check_arm_list([a for a in ARMS if a != frozen], {"arms": ARMS})
    assert problems == [f"the arm list omits the frozen arm {frozen!r}"]


def test_every_missing_arm_is_listed_and_foreign_or_duplicate_arms_refused() -> None:
    problems = pre.check_arm_list(["baseline-harness", "ares-blue-v2-sweep", "ares-blue-sample",
                                   "baseline-harness"], {"arms": ARMS})
    assert "the arm list omits the frozen arm 'ares-blue'" in problems
    assert "the arm list omits the frozen arm 'ares-blue-sweep'" in problems
    assert "the arm list omits the arm 'ares-blue-v2'" in problems
    assert any("'ares-blue-sample', which is not an arm of the study" in p for p in problems)
    assert any("more than once" in p for p in problems)


def test_a_reordered_arm_list_is_not_the_registered_rotation() -> None:
    problems = pre.check_arm_list([*ARMS[1:], ARMS[0]], {"arms": ARMS})
    assert len(problems) == 1 and "pre-registered rotation list" in problems[0]


# --- the fresh cases --------------------------------------------------------------------------


def test_twelve_validated_fresh_cases_pass_and_nine_do_not() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    assert pre.check_cases(FRESH, pin, dev_case_ids=set(), exposed=set()) == []
    nine = pre.check_cases(FRESH[:9], pin, dev_case_ids=set(), exposed=set())
    assert nine == ["9 validated fresh case(s): the confirmatory run needs at least 12"]


def test_duplicate_ids_do_not_count_twice() -> None:
    pin = good_pin("a" * 40, "b" * 40)
    problems = pre.check_cases([*FRESH[:11], FRESH[0]], pin, dev_case_ids=set(), exposed=set())
    assert any("11 validated fresh case(s)" in p for p in problems)
    assert any("listed twice" in p for p in problems)


def test_an_exposed_or_dev_seen_case_is_not_fresh(tmp_path: Path) -> None:
    pin = good_pin("a" * 40, "b" * 40)
    runs = tmp_path / "dev"
    runs.mkdir()
    (runs / "runs.jsonl").write_text("\n".join(
        json.dumps({"run_id": f"r{i}", "case_id": c}) for i, c in enumerate(
            ["fresh-03-jr", "fresh-04"])) + "\n")
    seen = pre.v2_lint.run_log_case_ids([runs])  # holds the -jr id and its base id
    problems = pre.check_cases(FRESH, pin, dev_case_ids=seen, exposed={"fresh-05"})
    assert any("fresh-05" in p and "exposed_cases" in p for p in problems)
    assert any("fresh-04" in p and "dev run record" in p for p in problems)
    assert any("fresh-03" in p and "dev run record" in p for p in problems)  # the -jr base id
    # and through the preflight: a dev run directory is read for its case ids
    repo, amendment, run = make_repo(tmp_path)
    both = pre.preflight(good_pin(amendment, run), git=pre.Git(repo), arms=ARMS,
                         validated_ids=FRESH, dev_run_dirs=[runs], exposed=set(),
                         spend_env="9")
    assert any("fresh-04" in p and "dev run record" in p for p in both)


def test_a_failing_git_query_is_a_refusal_not_a_crash(tmp_path: Path) -> None:
    not_a_repo = tmp_path / "plain"
    not_a_repo.mkdir()
    problems = pre.preflight(good_pin("a" * 40, "b" * 40), git=pre.Git(not_a_repo), arms=ARMS,
                             validated_ids=FRESH, exposed=set(), spend_env="9")
    assert any(p.startswith("check_worktree: git status failed") for p in problems)


def test_the_pinned_case_list_digest_is_checked() -> None:
    digest = pre.case_ids_digest(FRESH)
    assert digest == hashlib.sha256("\n".join(sorted(FRESH)).encode()).hexdigest()
    pin = good_pin("a" * 40, "b" * 40, cases_sha256=digest)
    assert pre.check_cases(FRESH, pin, dev_case_ids=set(), exposed=set()) == []
    other = [*FRESH[:11], "fresh-99"]
    problems = pre.check_cases(other, pin, dev_case_ids=set(), exposed=set())
    assert problems == ["the validated case list differs from the amendment's (cases_sha256)"]
    # the pinned minimum can only raise the floor
    big = good_pin("a" * 40, "b" * 40, min_cases=14)
    assert any("at least 14" in p for p in pre.check_cases(FRESH, big, dev_case_ids=set(),
                                                           exposed=set()))


# --- the spend cap ------------------------------------------------------------------------------


@pytest.mark.parametrize("value,ok", [(None, False), ("", False), ("abc", False), ("nan", False),
                                      ("-3", False), ("8.99", False), ("9", True), ("9.00", True),
                                      ("12.5", True)])
def test_the_spend_cap_must_meet_the_amendments(value: str | None, ok: bool) -> None:
    problems = pre.check_spend_cap(value, good_pin("a" * 40, "b" * 40))
    assert (problems == []) is ok, problems


def test_a_low_cap_message_states_both_figures() -> None:
    (msg,) = pre.check_spend_cap("6", good_pin("a" * 40, "b" * 40))
    assert "$6.00" in msg and "$9.00" in msg and pre.SPEND_ENV in msg


# --- the RunConfig the launcher builds -----------------------------------------------------------


def good_run_config(**over: Any) -> RunConfig:
    budget = Budget.model_validate(yaml.safe_load(
        (REPO_ROOT / pre.BUDGET_FILE).read_text(encoding="utf-8")))
    cfg: dict[str, Any] = {
        "arms": tuple(ARMS), "budget": budget, "commit": "x", "repetitions": 3,
        "model_name": "deepseek/deepseek-chat", "temperature": 0.7, "rotate_arms": True,
        "runstats": RunStatsConfig(max_cost_usd=0.5), "max_spend_usd": 9.0,
        "exposures": ("blind",), "tools": frozenset(
            {"read", "search", "list", "edit", "write", "shell", "run_tests", "submit"})}
    cfg.update(over)
    return RunConfig(**cfg)


def test_the_pre_registered_run_config_passes() -> None:
    assert pre.check_run_config(good_run_config(), good_pin("a" * 40, "b" * 40)) == []


@pytest.mark.parametrize("change,needle", [
    ({"rotate_arms": False}, "rotate_arms is off"),
    ({"arms": tuple(ARMS[:-1])}, "RunConfig.arms"),
    ({"repetitions": 5}, "repetitions is 5"),
    ({"temperature": 0.2}, "temperature is 0.2"),
    ({"model_name": "other/model"}, "model_name is 'other/model'"),
    ({"runstats": None}, "no per-run cost ceiling"),
    ({"runstats": RunStatsConfig(max_cost_usd=5.0)}, "ceiling is 5.0"),
    ({"max_spend_usd": 8.0}, "max_spend_usd is 8.0"),
    ({"max_spend_usd": None}, "max_spend_usd is None"),
    ({"exposures": ("full",)}, "exposures is ('full',)"),
])
def test_a_run_config_that_departs_from_the_amendment_is_refused(change: dict[str, Any],
                                                                 needle: str) -> None:
    problems = pre.check_run_config(good_run_config(**change), good_pin("a" * 40, "b" * 40))
    assert any(needle in p for p in problems), problems


def test_the_real_jr_budget_is_not_the_study_budget() -> None:
    real_jr = Budget.model_validate(yaml.safe_load(
        (REPO_ROOT / "configs/blue/dev-screen/budget.yaml").read_text(encoding="utf-8")))
    problems = pre.check_run_config(good_run_config(budget=real_jr),
                                    good_pin("a" * 40, "b" * 40))
    assert any("RunConfig.budget hashes to" in p for p in problems)


def test_retest_in_the_tool_set_is_refused() -> None:
    tools = frozenset({"read", "search", "list", "edit", "write", "shell", "run_tests", "submit",
                       "retest"})
    problems = pre.check_run_config(good_run_config(tools=tools), good_pin("a" * 40, "b" * 40))
    assert any("exploit-blind" in p for p in problems)


# --- everything together ----------------------------------------------------------------


def _go(repo: Path, amendment: str, run: str, **kw: Any) -> list[str]:
    # the graph extractor has its own tests below; these ones do not depend on the extra
    pin = good_pin(amendment, run, **{"graph_languages": ["python"], **kw.pop("pin_over", {})})
    frozen = repo.parent / "frozen.json"
    frozen.write_text(json.dumps(good_frozen(amendment)))
    args: dict[str, Any] = {"git": pre.Git(repo), "arms": ARMS, "validated_ids": FRESH,
                            "spend_env": "9.00", "exposed": set(), "frozen_path": frozen}
    args.update(kw)
    return pre.preflight(pin, **args)  # type: ignore[no-any-return]


def test_a_complete_valid_launch_has_nothing_to_refuse(repo3: tuple[Path, str, str]) -> None:
    pytest.importorskip("minisweagent")
    repo, amendment, run = repo3
    assert _go(repo, amendment, run, run_config=good_run_config()) == []


def test_every_violation_is_reported_at_once(repo3: tuple[Path, str, str]) -> None:
    pytest.importorskip("minisweagent")
    repo, amendment, run = repo3
    (repo / "stray.txt").write_text("x\n")
    problems = _go(repo, amendment, run, arms=ARMS[:3], validated_ids=FRESH[:9],
                   spend_env="1", pin_over={"budget_hash": "00000000"})
    text = "\n".join(problems)
    for needle in ("not clean", "omits the arm", "9 validated fresh case(s)", "below the "
                   "amendment's cap", "budget hash is"):
        assert needle in text, (needle, problems)


def test_a_malformed_pin_stops_before_anything_else(repo3: tuple[Path, str, str]) -> None:
    repo, amendment, run = repo3
    pin = good_pin(amendment, run)
    del pin["arms"]
    assert pre.preflight(pin, git=pre.Git(repo), arms=ARMS, validated_ids=FRESH) == [
        "pin: missing 'arms'"]


# --- the graph must not silently fall back to the regex extractor -----------------------------


def _graph_pin(**over: Any) -> dict[str, Any]:
    return good_pin("a" * 40, "b" * 40, **over)


def _pinned_versions() -> dict[str, str]:
    return pre._graph_pins(REPO_ROOT)  # type: ignore[no-any-return]


def test_with_the_pinned_extra_installed_the_graph_check_passes() -> None:
    """Hermetic: every grammar available, every package at its pinned version."""
    pins = _pinned_versions()
    assert pre.check_graph_extractor(_graph_pin(), REPO_ROOT, available=lambda _lang: True,
                                     installed=pins.get) == []


def test_this_environments_own_tree_sitter_is_judged_by_the_same_check() -> None:
    """The real check, with whatever is installed here: it passes exactly when the pinned extra is
    (the suite runs both ways: with the extra it passes, without it names the missing grammars)."""
    from ares.blue.tools.code_graph import ts_support

    problems = pre.check_graph_extractor(_graph_pin(), REPO_ROOT)
    complete = all(ts_support.available(lang) for lang in pre.GRAPH_LANGUAGES)
    if complete:
        assert not any("silently fall back" in p for p in problems), problems
    else:
        assert any("silently fall back" in p for p in problems), problems


def test_a_missing_grammar_is_refused_naming_the_languages_and_the_fix(
        monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.blue.tools.code_graph import ts_support

    monkeypatch.setattr(ts_support, "_PARSERS", dict.fromkeys(
        (*ts_support.GRAMMARS, "tsx"), None))  # as if the extra were not installed
    problems = pre.check_graph_extractor(_graph_pin(), REPO_ROOT)
    assert len(problems) == 1
    text = problems[0]
    assert "ares-blue-v2, ares-blue-v2-sweep" in text and "silently fall back" in text
    for lang in pre.GRAPH_LANGUAGES:
        assert lang in text
    assert "pip install" in text and "graph_extractor: regex" in text


def test_only_the_languages_of_the_study_are_required() -> None:
    only_php = lambda lang: lang == "php"  # noqa: E731
    pins = _pinned_versions()
    ok = pre.check_graph_extractor(_graph_pin(graph_languages=["php", "python"]), REPO_ROOT,
                                   available=only_php, installed=pins.get)
    assert ok == []
    bad = pre.check_graph_extractor(_graph_pin(graph_languages=["php", "java"]), REPO_ROOT,
                                    available=only_php, installed=pins.get)
    assert len(bad) == 1 and "for java:" in bad[0] and "php" not in bad[0].split("for ")[-1]
    assert pre.check_graph_extractor(_graph_pin(graph_languages=["python"]), REPO_ROOT,
                                     available=lambda _l: False) == []


def test_an_installed_package_that_differs_from_the_pinned_extra_is_refused() -> None:
    pins = _pinned_versions()
    old = {**pins, "tree-sitter-java": "0.23.4"}
    gone = {k: v for k, v in pins.items() if k != "tree-sitter-php"}
    for installed, dist in ((old, "tree-sitter-java 0.23.4"), (gone, "tree-sitter-php is not")):
        problems = pre.check_graph_extractor(_graph_pin(), REPO_ROOT, available=lambda _l: True,
                                             installed=installed.get)
        assert len(problems) == 1 and dist in problems[0] and "==" in problems[0], problems


def _repo_with_arm_configs(tmp: Path, **fields: Any) -> Path:
    repo = tmp / "r"
    (repo / "configs/blue/v2").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "pyproject.toml", repo / "pyproject.toml")
    for arm in pre.V2_STUDY_ARMS:
        cfg = yaml.safe_load((REPO_ROOT / f"configs/blue/v2/{arm}.yaml").read_text("utf-8"))
        cfg.update(fields)
        (repo / f"configs/blue/v2/{arm}.yaml").write_text(yaml.safe_dump(cfg), "utf-8")
    return repo


def test_a_deliberate_regex_extractor_or_no_graph_needs_no_grammar(tmp_path: Path) -> None:
    for i, fields in enumerate(({"graph_extractor": "regex"}, {"graph": False})):
        repo = _repo_with_arm_configs(tmp_path / str(i), **fields)
        assert pre.check_graph_extractor(_graph_pin(), repo, available=lambda _l: False) == []
    repo = _repo_with_arm_configs(tmp_path / "auto")
    assert pre.check_graph_extractor(_graph_pin(), repo, available=lambda _l: False) != []


def test_an_unreadable_arm_config_or_pin_list_is_a_problem_not_a_pass(tmp_path: Path) -> None:
    repo = _repo_with_arm_configs(tmp_path)
    (repo / "configs/blue/v2/ares-blue-v2.yaml").write_text("arm: ares-blue-v2\nmodel: x\n")
    problems = pre.check_graph_extractor(_graph_pin(), repo, available=lambda _l: True,
                                         installed=_pinned_versions().get)
    assert len(problems) == 1 and problems[0].startswith("ares-blue-v2: the configuration")
    assert pre.check_pin_shape(_graph_pin(graph_languages=["cobol"])) != []
    assert pre.check_pin_shape(_graph_pin(graph_languages="php")) != []
    assert pre.check_pin_shape(_graph_pin(graph_languages=["php", "python"])) == []


def test_the_preflight_refuses_a_launch_whose_graph_would_fall_back(
        repo3: tuple[Path, str, str]) -> None:
    pytest.importorskip("minisweagent")
    repo, amendment, run = repo3
    problems = _go(repo, amendment, run, pin_over={"graph_languages": ["java", "csharp"]},
                   graph_available=lambda _lang: False)
    assert any("silently fall back to the regex extractor" in p for p in problems), problems
    quiet = _go(repo, amendment, run, pin_over={"graph_languages": ["python"]},
                graph_available=lambda _lang: False)
    assert not any("graph_extractor" in p for p in quiet), quiet  # Python needs no grammar


# --- the command line --------------------------------------------------------------------


def test_the_order_command_prints_the_rotation(capsys: pytest.CaptureFixture[str]) -> None:
    assert pre.main(["order", "--arms", ",".join(ARMS), "case-a", "case-b"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 6 and lines[0].split()[-5:] == ARMS
    assert lines[1].split()[-5:] == [*ARMS[1:], ARMS[0]]


def test_the_check_command_in_a_real_flow(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """The amendment commit, a descendant run commit, then the pin recorded by a follow-up commit
    that touches only the amendment file; the launcher runs from the DETACHED run commit and
    reads the pin from the newer ref."""
    pytest.importorskip("minisweagent")
    repo, amendment, run = make_repo(tmp_path, files=CONFIG_FILES)
    pin = good_pin(amendment, run, graph_languages=["python"])  # no dependence on the extra here
    # the copy's file hashes equal the real ones (the pin was built from the real files)
    (repo / pre.AMENDMENT).write_text(
        f"# amendment\n\n## Amendment run pin\n<!-- v2-run-pin: {json.dumps(pin)} -->\n")
    commit(repo, "amendment run pin")
    git(repo, "checkout", "-q", "--detach", run)
    ids = tmp_path / "ids.txt"
    ids.write_text("\n".join(FRESH) + "\n")
    monkeypatch.setenv(pre.SPEND_ENV, "9.00")
    argv = ["check", "--pin-ref", "main", "--arms", ",".join(ARMS), "--validated-ids", str(ids),
            "--repo", str(repo)]
    code = pre.main(argv)
    out = capsys.readouterr().out
    assert code == 0 and out.strip() == "ok", out
    # the same launch with a low cap and nine cases is refused, exit 1, every reason printed
    ids.write_text("\n".join(FRESH[:9]) + "\n")
    monkeypatch.setenv(pre.SPEND_ENV, "6")
    assert pre.main(argv) == 1
    out = capsys.readouterr().out
    assert "REFUSED: 9 validated fresh case(s)" in out and "REFUSED: ARES_MAX_SPEND_USD" in out


def test_the_check_command_refuses_without_an_amendment(tmp_path: Path,
                                                        capsys: pytest.CaptureFixture[str]
                                                        ) -> None:
    repo, _a, _r = make_repo(tmp_path)
    ids = tmp_path / "ids.txt"
    ids.write_text("\n".join(FRESH) + "\n")
    code = pre.main(["check", "--pin-ref", "HEAD", "--arms", ",".join(ARMS), "--validated-ids",
                     str(ids), "--repo", str(repo)])
    out = capsys.readouterr().out
    assert code == 1 and "REFUSED:" in out and "v2-run-pin" in out  # the amendment has no pin
    code = pre.main(["check", "--pin-ref", "nonexistent-ref", "--arms", ",".join(ARMS),
                     "--validated-ids", str(ids), "--repo", str(repo)])
    assert code == 1 and "no amendment, no run" in capsys.readouterr().out
