"""The v2 confirmatory launcher's preconditions and the run-order table (openspec
add-blue-v2-budget-efficiency, design §2.5, §10.3 item 10, §11.4; task 6.4).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_preflight.py check \\
        (--pin-file FILE | --pin-ref GIT_REF) --arms A,B,... --validated-ids FILE \\
        [--dev-runs DIR...]
    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_preflight.py order \\
        (--pin-file FILE | --arms A,B,...) [--repetitions 3] CASE_ID...

The launcher script lives OUTSIDE the repository (as for REAL-JR); this module is the tested
part of it. No model, no Docker, nothing written, no case file read: the case ids come from a
list the launcher supplies (opaque ids only), and the only environment variable read is
``ARES_MAX_SPEND_USD``. Every check returns a list of problems (empty: it passes); the CLI prints
``REFUSED: ...`` per problem and exits 1 on any.

The amendment's machine-readable pin
------------------------------------
``labs/blue/V2_PRECOMMIT.md`` (task 9.1) holds, in its "amendment run pin" section (task 9.2), one
block ``<!-- v2-run-pin: {...} -->`` of JSON with: ``amendment_commit`` (the commit that added the
amendment), ``run_commit`` (the clean descendant the study runs from), ``arms`` (the five arms in
their pre-registered rotation order), ``config_identities`` (arm to
``ares.eval.blue.arms.config_identity``, null for the baseline), ``budget_hash`` (8 hex, the run-id
hash), ``budget_sha256`` and ``ceilings_sha256`` (file hashes), ``spend_cap_usd``,
``repetitions``, ``temperature``, ``model``; optional ``comment_policy`` (default ``raw``),
``exposures`` (default ``["blind"]``), ``min_cases`` (at least 12) and ``cases_sha256`` (sha256 of
the sorted opaque case ids joined by newlines).

What :func:`preflight` refuses (spec "Pre-registration amendment before any scored run", "Pin
check before a scored run", "Frozen arms are in the arm list", "Confirmatory run waits for fresh
validated cases"): a dirty worktree or a HEAD that is not the pinned run commit; a missing amendment
(not an ancestor of HEAD, or without the amendment file); a baseline or shared-file pin mismatch; a
missing or different ``configs/blue/v2/frozen.json`` (task 8.1: v2 config, prompt and tool-schema
hashes); a differing arm config identity; a budget or ceilings hash that differs from the
amendment's; an arm list that omits a frozen arm (or differs from the pinned rotation list); fewer
than 12 validated fresh cases (or one that is exposed or in a dev run record); a spend cap below the
amendment's; a v2 arm with ``graph_extractor: auto`` whose environment lacks the pinned tree-sitter
extra for a language of the study (optional pin key ``graph_languages``, default every tree-sitter
language), where the graph would silently fall back to the regex extractor and find a different
structure (QA, 2026-11-29); an installed tree-sitter package that differs from the pinned extra.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from importlib import metadata
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lint  # noqa: E402  (a sibling tool: the shared helpers of the study lints)

from ares.blue.config import load_v2_config  # noqa: E402
from ares.blue.tools.code_graph import ts_support  # noqa: E402
from ares.eval.blue.arms import config_identity  # noqa: E402
from ares.eval.blue.protocol import Budget, RemediationTask, budget_hash  # noqa: E402
from ares.eval.blue.v2_order import run_order  # noqa: E402
from ares.scope import ScopeGuard  # noqa: E402
from ares.scope.allowlist import load_allowlist  # noqa: E402
from ares.tooling.runner import GuardedRunner  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
AMENDMENT = "labs/blue/V2_PRECOMMIT.md"
PINS_FILE = "configs/blue/v2/frozen-pins.json"
BUDGET_FILE = "configs/blue/v2-study/budget.yaml"
CEILINGS_FILE = "configs/blue/v2-study/ceilings.yaml"
BASELINE_MODULE = "src/ares/eval/blue/arms/baseline.py"
SPEND_ENV = "ARES_MAX_SPEND_USD"
MIN_CASES = 12
PIN_REPETITIONS = (2, 3)  # 2: the amendment of 2026-11-30 (a spend decision); 3: design 10.3
# the five arms of the study, in the order the amendment lists them (rotation order is the pin's)
STUDY_ARMS = ("baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2",
              "ares-blue-v2-sweep")
FROZEN_STUDY_ARMS = ("ares-blue", "ares-blue-sweep")
V2_STUDY_ARMS = ("ares-blue-v2", "ares-blue-v2-sweep")
PIN_BLOCK = re.compile(r"<!--\s*v2-run-pin:\s*(\{.*?\})\s*-->", re.DOTALL)
SHA = re.compile(r"[0-9a-f]{40}")
HEX8 = re.compile(r"[0-9a-f]{8}")
HEX64 = re.compile(r"[0-9a-f]{64}")
# The languages the graph reads with tree-sitter (Python is read with ast, always), and the
# distribution of the pinned ``graph`` extra that carries each one's grammar.
GRAPH_LANGUAGES = ("javascript", "typescript", "tsx", "csharp", "java", "php")
GRAPH_DISTRIBUTIONS = {
    "javascript": "tree-sitter-javascript", "typescript": "tree-sitter-typescript",
    "tsx": "tree-sitter-typescript", "csharp": "tree-sitter-c-sharp",
    "java": "tree-sitter-java", "php": "tree-sitter-php"}
REQUIRED_PIN_KEYS = ("amendment_commit", "run_commit", "arms", "config_identities", "budget_hash",
                     "budget_sha256", "ceilings_sha256", "spend_cap_usd", "repetitions",
                     "temperature", "model")


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def case_ids_digest(ids: Sequence[str]) -> str:
    """sha256 of the sorted, de-duplicated case ids joined by newlines (the amendment's pin)."""
    return sha256_bytes("\n".join(sorted(set(ids))).encode("utf-8"))


# --------------------------------------------------------------------------- #
# The amendment's pin
# --------------------------------------------------------------------------- #


def parse_pin(text: str) -> tuple[dict[str, Any] | None, list[str]]:
    """The single ``v2-run-pin`` block of the amendment text, validated for shape."""
    blocks = PIN_BLOCK.findall(text)
    if not blocks:
        return None, ["the amendment holds no <!-- v2-run-pin: {...} --> block (task 9.2)"]
    if len(blocks) > 1:
        return None, [f"the amendment holds {len(blocks)} v2-run-pin blocks; exactly one is "
                      "allowed"]
    try:
        pin = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        return None, [f"the v2-run-pin block is not valid JSON: {exc}"]
    if not isinstance(pin, dict):
        return None, ["the v2-run-pin block is not a JSON object"]
    return pin, check_pin_shape(pin)


def check_pin_shape(pin: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    for key in REQUIRED_PIN_KEYS:
        if key not in pin:
            problems.append(f"pin: missing {key!r}")
    if problems:
        return problems
    for key in ("amendment_commit", "run_commit"):
        if not isinstance(pin[key], str) or not SHA.fullmatch(pin[key]):
            problems.append(f"pin: {key} must be a full 40-hex commit id")
    if not isinstance(pin["budget_hash"], str) or not HEX8.fullmatch(pin["budget_hash"]):
        problems.append("pin: budget_hash must be 8 hex characters")
    for key in ("budget_sha256", "ceilings_sha256"):
        if not isinstance(pin[key], str) or not HEX64.fullmatch(pin[key]):
            problems.append(f"pin: {key} must be a sha256 (64 hex characters)")
    arms = pin["arms"]
    if not isinstance(arms, list) or not all(isinstance(a, str) for a in arms):
        problems.append("pin: arms must be a list of arm names")
    else:
        problems += check_arm_list(arms, pin={"arms": list(STUDY_ARMS)}, ordered=False,
                                   what="the pin's arm list")
    ids = pin["config_identities"]
    if not isinstance(ids, dict):
        problems.append("pin: config_identities must be an object")
    elif isinstance(arms, list):
        for arm in arms:
            if arm not in ids:
                problems.append(f"pin: config_identities lacks arm {arm!r}")
    cap = pin["spend_cap_usd"]
    if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(cap) \
            or cap <= 0:
        problems.append("pin: spend_cap_usd must be a positive number")
    if pin["repetitions"] not in PIN_REPETITIONS:
        problems.append(f"pin: repetitions is {pin['repetitions']!r}; the study fixes 2 (the "
                        "amendment of 2026-11-30; the earlier design said 3) and never extends "
                        "them after a result")
    if pin.get("min_cases", MIN_CASES) < MIN_CASES:
        problems.append(f"pin: min_cases is below {MIN_CASES}")
    cs = pin.get("cases_sha256")
    if cs is not None and (not isinstance(cs, str) or not HEX64.fullmatch(cs)):
        problems.append("pin: cases_sha256 must be a sha256 (64 hex characters)")
    langs = pin.get("graph_languages")
    if langs is not None and (not isinstance(langs, list) or any(
            lang not in (*GRAPH_LANGUAGES, "python") for lang in langs)):
        problems.append(f"pin: graph_languages must be a list drawn from "
                        f"{[*GRAPH_LANGUAGES, 'python']}")
    return problems


# --------------------------------------------------------------------------- #
# Git (through the scope-guarded runner, like freeze_checker)
# --------------------------------------------------------------------------- #


class Git:
    """The few read-only git queries the preflight needs."""

    def __init__(self, repo: Path = REPO_ROOT, runner: GuardedRunner | None = None) -> None:
        self.repo = repo
        self.runner = runner or GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
        self.git = shutil.which("git") or "git"

    def _run(self, *args: str) -> Any:
        return self.runner.run([self.git, *args], target="localhost", cwd=self.repo, timeout=60)

    def head(self) -> str:
        res = self._run("rev-parse", "HEAD")
        if res.returncode != 0:
            raise RuntimeError(f"git rev-parse HEAD failed: {res.stderr.strip()[:200]}")
        return str(res.stdout.strip())

    def status(self) -> str:
        """``git status --porcelain``: tracked changes AND untracked files (not ignored ones)."""
        res = self._run("status", "--porcelain")
        if res.returncode != 0:
            raise RuntimeError(f"git status failed: {res.stderr.strip()[:200]}")
        return str(res.stdout)

    def commit_exists(self, sha: str) -> bool:
        return bool(self._run("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0)

    def has_file(self, sha: str, path: str) -> bool:
        return bool(self._run("cat-file", "-e", f"{sha}:{path}").returncode == 0)

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        res = self._run("merge-base", "--is-ancestor", ancestor, descendant)
        if res.returncode in (0, 1):
            return bool(res.returncode == 0)
        raise RuntimeError(f"git merge-base failed: {res.stderr.strip()[:200]}")

    def show(self, ref: str, path: str) -> str | None:
        res = self._run("show", f"{ref}:{path}")
        return str(res.stdout) if res.returncode == 0 else None


# --------------------------------------------------------------------------- #
# The checks
# --------------------------------------------------------------------------- #


def check_worktree(git: Git, pin: Mapping[str, Any]) -> list[str]:
    """A clean worktree at the pinned run commit."""
    problems: list[str] = []
    dirty = [ln for ln in git.status().splitlines() if ln.strip()]
    if dirty:
        problems.append(f"the worktree is not clean: {len(dirty)} changed or untracked path(s) "
                        f"(first: {dirty[0][:80]!r}); run from a clean worktree at the pinned "
                        "commit")
    head = git.head()
    if head != pin["run_commit"]:
        problems.append(f"HEAD is {head[:12]}, the amendment pins run commit "
                        f"{str(pin['run_commit'])[:12]}")
    return problems


def check_amendment(git: Git, pin: Mapping[str, Any]) -> list[str]:
    """The amendment commit exists, holds the amendment file and is an ancestor of HEAD."""
    sha = str(pin["amendment_commit"])
    if not git.commit_exists(sha):
        return [f"the amendment commit {sha[:12]} does not exist in this repository: no "
                f"amendment, no run ({AMENDMENT})"]
    problems: list[str] = []
    if not git.has_file(sha, AMENDMENT):
        problems.append(f"commit {sha[:12]} does not contain {AMENDMENT}: not the amendment")
    if not git.is_ancestor(sha, git.head()):
        problems.append(f"the amendment ({AMENDMENT} at {sha[:12]}) is not an ancestor of HEAD: "
                        "the run commit must descend from the committed amendment")
    return problems


def _baseline_template_sha() -> str:
    """The sha256 of mini-swe-agent's instance template rendered with a fixed task (the same
    quantity ``tests/blue/test_frozen_pins.py`` pins)."""
    from pathlib import Path as _P

    from jinja2 import Template

    from ares.eval.blue.arms.baseline import mini_config, task_text

    budget = Budget(max_tokens=500_000, max_tool_calls=200, max_wall_s=3600, max_retest_calls=0)
    task = RemediationTask(case_id="pin", workspace=_P("/nonexistent"), report="the report",
                           exposure="blind", budget=budget)
    cfg = mini_config()["agent"]
    vars_ = {"task": task_text(task), "system": "Linux", "release": "", "version": "",
             "machine": "x86_64", "cwd": "/workspace"}
    rendered = {k: Template(cfg[k]).render(**vars_)
                for k in ("system_template", "instance_template")}
    return sha256_bytes(json.dumps(rendered, sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False).encode("utf-8"))


def baseline_pins(repo: Path = REPO_ROOT) -> dict[str, str]:
    """The baseline quantities as the pin file records them (task template included)."""
    pyproject = (repo / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'"(mini-swe-agent==[^"]+)"', pyproject)
    out = {"module_sha256": sha256_file(repo / BASELINE_MODULE),
           "mini_swe_agent": match.group(1) if match else ""}
    out["task_template_sha256"] = _baseline_template_sha()
    return out


def check_baseline_pins(pins_file: Path | None = None, repo: Path = REPO_ROOT) -> list[str]:
    """The baseline module, version and rendered task template, and the shared frozen files,
    equal the pins recorded before any v2 code landed (``configs/blue/v2/frozen-pins.json``).
    Fail closed: a quantity that cannot be computed is a problem, never a pass."""
    pins_file = pins_file or repo / PINS_FILE
    want = json.loads(pins_file.read_text(encoding="utf-8"))
    problems: list[str] = []
    try:
        now = baseline_pins(repo)
    except ImportError as exc:
        now = {}
        problems.append("baseline-harness: cannot verify the rendered task template "
                        f"({exc.__class__.__name__}: {exc}); install the baseline extra")
    pinned = want["baseline-harness"]
    for quantity, label in (("module_sha256", f"sha256 of {BASELINE_MODULE}"),
                            ("mini_swe_agent", "mini-swe-agent requirement"),
                            ("task_template_sha256", "rendered task template")):
        if quantity in now and now[quantity] != pinned[quantity]:
            problems.append(f"baseline-harness: {label} differs from the pin "
                            f"({str(pinned[quantity])[:20]}... vs {now[quantity][:20]}...)")
    for rel, digest in sorted(want["files"].items()):
        path = repo / rel
        if not path.is_file():
            problems.append(f"shared frozen file {rel} is missing")
        elif sha256_file(path) != digest:
            problems.append(f"shared frozen file {rel} differs from the pin")
    return problems


def default_settings(pin: Mapping[str, Any], repo: Path = REPO_ROOT) -> dict[str, Any]:
    """The ``ArmContext.settings`` identity-relevant part the launcher passes: the v2 arms'
    configuration files and the comment policy of the pin."""
    return {"blue_configs": {a: repo / "configs" / "blue" / "v2" / f"{a}.yaml"
                             for a in V2_STUDY_ARMS},
            "comment_policy": pin.get("comment_policy", "raw")}


def check_config_identities(pin: Mapping[str, Any], settings: Mapping[str, Any]) -> list[str]:
    """Each arm's configuration identity (arm, comment policy, hash of the whole config) equals
    the amendment's; the baseline has none."""
    problems: list[str] = []
    pinned = pin["config_identities"]
    for arm in pin["arms"]:
        try:
            now = config_identity(arm, dict(settings))
        except (OSError, ValueError, KeyError) as exc:
            problems.append(f"{arm}: the configuration cannot be loaded ({exc})")
            continue
        if now != pinned.get(arm):
            problems.append(f"{arm}: configuration identity is {now!r}, the amendment pins "
                            f"{pinned.get(arm)!r}")
    return problems


def check_study_files(pin: Mapping[str, Any], repo: Path = REPO_ROOT) -> list[str]:
    """The study budget and ceilings equal the amendment's (run-id hash and file hashes)."""
    problems: list[str] = []
    bfile, cfile = repo / BUDGET_FILE, repo / CEILINGS_FILE
    try:
        budget = Budget.model_validate(yaml.safe_load(bfile.read_text(encoding="utf-8")))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        problems.append(f"{BUDGET_FILE}: cannot be loaded as a Budget ({exc})")
    else:
        if budget_hash(budget) != pin["budget_hash"]:
            problems.append(f"the budget hash is {budget_hash(budget)}, the amendment pins "
                            f"{pin['budget_hash']}")
        if sha256_file(bfile) != pin["budget_sha256"]:
            problems.append(f"{BUDGET_FILE} differs from the amendment's sha256")
    if not cfile.is_file():
        problems.append(f"{CEILINGS_FILE} is missing")
    elif sha256_file(cfile) != pin["ceilings_sha256"]:
        problems.append(f"{CEILINGS_FILE} differs from the amendment's sha256")
    return problems


def check_frozen_file(git: Git, repo: Path = REPO_ROOT, frozen_path: Path | None = None,
                      offer: Any = None) -> list[str]:
    """``configs/blue/v2/frozen.json`` exists, its commit is an ancestor of HEAD and every
    quantity it records (v2 config files, system prompts, tool schemas, budget and ceilings
    files) is unchanged. Nothing frozen, nothing to run."""
    import v2_freeze

    path = frozen_path or repo / v2_freeze.FROZEN
    if not path.is_file():
        return [f"{v2_freeze.FROZEN} does not exist: nothing is frozen (task 8.1)"]
    try:
        frozen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{v2_freeze.FROZEN} cannot be read: {exc}"]
    problems: list[str] = []
    commit = frozen.get("commit")
    if not isinstance(commit, str) or not SHA.fullmatch(commit):
        problems.append(f"{v2_freeze.FROZEN}: commit must be a full 40-hex commit id")
    elif not git.commit_exists(commit):
        problems.append(f"{v2_freeze.FROZEN}: the freeze commit {commit[:12]} does not exist")
    elif not git.is_ancestor(commit, git.head()):
        problems.append(f"the freeze commit {commit[:12]} is not an ancestor of HEAD")
    kw = {} if offer is None else {"offer": offer}
    problems += v2_freeze.check_frozen(frozen, repo, **kw)
    return problems


def _graph_pins(repo: Path) -> dict[str, str]:
    """``distribution -> exact version`` of the pinned ``graph`` extra in ``pyproject.toml``."""
    data = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    pins: dict[str, str] = {}
    for spec in data["project"]["optional-dependencies"]["graph"]:
        name, _, version = spec.partition("==")
        pins[name.strip()] = version.strip()
    return pins


def check_graph_extractor(
    pin: Mapping[str, Any], repo: Path = REPO_ROOT, *,
    available: Callable[[str], bool] = ts_support.available,
    installed: Callable[[str], str | None] | None = None,
) -> list[str]:
    """No v2 arm may silently fall back to the regex extractor. A v2 arm with the graph on and
    ``graph_extractor: auto`` reads every non-Python language with tree-sitter when the pinned
    ``graph`` extra is installed and with the lexical (regex) extractor, which finds different
    structure and is slow on large files, when it is not. Nothing else records the difference
    before the run, so each language of the study (the pin's ``graph_languages``, default every
    tree-sitter language) must have a working grammar, at the version the extra pins. A config
    that says ``graph_extractor: regex`` is a deliberate choice, already part of the arm's pinned
    configuration identity, and passes."""
    languages = [lang for lang in pin.get("graph_languages", GRAPH_LANGUAGES) if lang != "python"]
    needs = []
    problems: list[str] = []
    for arm in pin["arms"]:
        if arm not in V2_STUDY_ARMS:
            continue
        try:
            cfg = load_v2_config(repo / "configs" / "blue" / "v2" / f"{arm}.yaml")
        except Exception as exc:  # noqa: BLE001 - config_identity reports the same file
            problems.append(f"{arm}: the configuration cannot be loaded ({exc})")
            continue
        if cfg.graph and cfg.graph_extractor == "auto":
            needs.append(arm)
    if not needs or not languages:
        return problems
    where = ", ".join(needs)
    fix = ('install the pinned extra into the run environment (pip install -e ".[graph]") or '
           "pin graph_extractor: regex in the arm configuration before the freeze")
    missing = [lang for lang in languages if not available(lang)]
    if missing:
        problems.append(
            f"graph_extractor is 'auto' for {where} but no working tree-sitter grammar for "
            f"{', '.join(missing)}: the graph would silently fall back to the regex extractor "
            f"for those languages; {fix}")
        return problems
    try:
        pinned = _graph_pins(repo)
    except (OSError, KeyError, ValueError) as exc:
        return [*problems, f"pyproject.toml: the pinned graph extra cannot be read ({exc})"]
    get = installed or _installed_version
    for dist in sorted({"tree-sitter", *(GRAPH_DISTRIBUTIONS[lang] for lang in languages)}):
        have, want = get(dist), pinned.get(dist)
        if want is not None and have != want:
            problems.append(f"{dist} {have or 'is not installed'} here, the pinned graph extra "
                            f"says =={want}: the graph would differ from the pinned one; {fix}")
    return problems


def _installed_version(dist: str) -> str | None:
    try:
        return metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None


def check_arm_list(arms: Sequence[str], pin: Mapping[str, Any], *, ordered: bool = True,
                   what: str = "the arm list") -> list[str]:
    """The five study arms, each once (the frozen arms included), in the pinned rotation order."""
    problems: list[str] = []
    names = list(arms)
    for arm in STUDY_ARMS:
        if arm not in names:
            kind = "frozen " if arm in FROZEN_STUDY_ARMS else ""
            problems.append(f"{what} omits the {kind}arm {arm!r}")
    for arm in names:
        if arm not in STUDY_ARMS:
            problems.append(f"{what} holds {arm!r}, which is not an arm of the study")
    dup = sorted({a for a in names if names.count(a) > 1})
    if dup:
        problems.append(f"{what} lists {dup} more than once")
    if ordered and not problems and names != list(pin["arms"]):
        problems.append(f"{what} {names} is not the pre-registered rotation list "
                        f"{list(pin['arms'])}")
    return problems


def check_cases(validated_ids: Sequence[str], pin: Mapping[str, Any], *,
                dev_case_ids: set[str], exposed: set[str]) -> list[str]:
    """At least 12 validated fresh cases, none exposed or in a dev run record, equal to the
    amendment's list when it pins one."""
    minimum = max(MIN_CASES, int(pin.get("min_cases", MIN_CASES)))
    ids = list(validated_ids)
    problems: list[str] = []
    unique = set(ids)
    if len(unique) < minimum:
        problems.append(f"{len(unique)} validated fresh case(s): the confirmatory run needs at "
                        f"least {minimum}")
    problems += v2_lint.check_confirmatory_ids(ids, exposed=exposed, dev_case_ids=dev_case_ids)
    want = pin.get("cases_sha256")
    if want is not None and case_ids_digest(ids) != want:
        problems.append("the validated case list differs from the amendment's (cases_sha256)")
    return problems


def check_spend_cap(value: str | None, pin: Mapping[str, Any]) -> list[str]:
    """``ARES_MAX_SPEND_USD`` meets the amendment's cap (a cap above it is allowed)."""
    if value is None or not value.strip():
        return [f"{SPEND_ENV} is not set: the amendment's cap is ${pin['spend_cap_usd']:.2f}"]
    try:
        cap = float(value)
    except ValueError:
        return [f"{SPEND_ENV} is not a number"]
    if not math.isfinite(cap) or cap <= 0:
        return [f"{SPEND_ENV} must be a positive number"]
    if cap < float(pin["spend_cap_usd"]):
        return [f"{SPEND_ENV} is ${cap:.2f}, below the amendment's cap of "
                f"${float(pin['spend_cap_usd']):.2f}"]
    return []


def check_run_config(cfg: Any, pin: Mapping[str, Any], repo: Path = REPO_ROOT) -> list[str]:
    """The ``RunConfig`` the launcher built is the pre-registered one."""
    problems: list[str] = []
    if list(cfg.arms) != list(pin["arms"]):
        problems.append(f"RunConfig.arms {list(cfg.arms)} is not the pinned list "
                        f"{list(pin['arms'])}")
    if not cfg.rotate_arms:
        problems.append("RunConfig.rotate_arms is off: the arms must run in the pre-registered "
                        "rotation (design §2.5)")
    if cfg.repetitions != pin["repetitions"]:
        problems.append(f"RunConfig.repetitions is {cfg.repetitions}, the amendment pins "
                        f"{pin['repetitions']}")
    if cfg.temperature != pin["temperature"]:
        problems.append(f"RunConfig.temperature is {cfg.temperature}, the amendment pins "
                        f"{pin['temperature']}")
    if cfg.model_name != pin["model"]:
        problems.append(f"RunConfig.model_name is {cfg.model_name!r}, the amendment pins "
                        f"{pin['model']!r}")
    if tuple(cfg.exposures) != tuple(pin.get("exposures", ["blind"])):
        problems.append(f"RunConfig.exposures is {tuple(cfg.exposures)}, the amendment pins "
                        f"{tuple(pin.get('exposures', ['blind']))}")
    if "retest" in cfg.tools:
        problems.append("RunConfig.tools holds retest: the study is exploit-blind")
    if budget_hash(cfg.budget) != pin["budget_hash"]:
        problems.append(f"RunConfig.budget hashes to {budget_hash(cfg.budget)}, the amendment "
                        f"pins {pin['budget_hash']}")
    ceilings = yaml.safe_load((repo / CEILINGS_FILE).read_text(encoding="utf-8")) or {}
    stats = cfg.runstats
    if stats is None or stats.max_cost_usd is None:
        problems.append("RunConfig.runstats carries no per-run cost ceiling")
    elif stats.max_cost_usd != ceilings.get("max_cost_usd"):
        problems.append(f"RunConfig.runstats ceiling is {stats.max_cost_usd}, "
                        f"{CEILINGS_FILE} says {ceilings.get('max_cost_usd')}")
    if cfg.max_spend_usd is None or cfg.max_spend_usd < float(pin["spend_cap_usd"]):
        problems.append(f"RunConfig.max_spend_usd is {cfg.max_spend_usd}, below the "
                        f"amendment's cap of ${float(pin['spend_cap_usd']):.2f}")
    return problems


def preflight(
    pin: Mapping[str, Any], *, git: Git, arms: Sequence[str], validated_ids: Sequence[str],
    dev_run_dirs: Sequence[Path] = (), spend_env: str | None = None,
    settings: Mapping[str, Any] | None = None, run_config: Any = None,
    repo: Path = REPO_ROOT, pins_file: Path | None = None, exposed: set[str] | None = None,
    frozen_path: Path | None = None, frozen_offer: Any = None,
    graph_available: Callable[[str], bool] = ts_support.available,
) -> list[str]:
    """Every precondition of a confirmatory launch; the list of reasons to refuse (empty: go)."""
    problems = check_pin_shape(pin)
    if problems:  # nothing else can be judged against a malformed pin
        return problems
    for git_check in (check_worktree, check_amendment):
        try:
            problems += git_check(git, pin)
        except RuntimeError as exc:  # fail closed: a git query that fails is a refusal
            problems.append(f"{git_check.__name__}: {exc}")
    problems += check_baseline_pins(pins_file, repo)
    try:
        problems += check_frozen_file(git, repo, frozen_path, frozen_offer)
    except RuntimeError as exc:
        problems.append(f"check_frozen_file: {exc}")
    problems += check_arm_list(arms, pin)
    problems += check_graph_extractor(pin, repo, available=graph_available)
    problems += check_config_identities(pin, settings if settings is not None
                                        else default_settings(pin, repo))
    problems += check_study_files(pin, repo)
    problems += check_cases(
        validated_ids, pin, dev_case_ids=v2_lint.run_log_case_ids(list(dev_run_dirs)),
        exposed=exposed if exposed is not None else v2_lint.seen_ids())
    problems += check_spend_cap(spend_env, pin)
    if run_config is not None:
        problems += check_run_config(run_config, pin, repo)
    return problems


# --------------------------------------------------------------------------- #
# Task equality (one task and one context per cell, the same for every arm)
# --------------------------------------------------------------------------- #


def tree_digest(root: Path) -> str:
    """sha256 over the sorted relative paths and bytes of the files under ``root``."""
    h = hashlib.sha256()
    for p in sorted(q for q in root.rglob("*") if q.is_file()):
        h.update(p.relative_to(root).as_posix().encode("utf-8") + b"\0")
        h.update(p.read_bytes() + b"\0")
    return h.hexdigest()


def task_signature(task: RemediationTask) -> dict[str, Any]:
    """The serialised task without its (per-arm, fresh) workspace PATH, with a digest of the
    workspace CONTENT instead: equal across arms exactly when the arms got the same task."""
    sig = json.loads(task.model_dump_json(exclude={"workspace"}))
    sig["workspace_sha256"] = tree_digest(task.workspace) if task.workspace.is_dir() else None
    sig["tools"] = sorted(sig["tools"])
    return sig


def context_signature(ctx: Any) -> dict[str, Any]:
    """The identity-relevant part of an ``ArmContext``: model, temperature, the setting names and
    whether a sandbox factory is present (the callables themselves are shared objects)."""
    return {"model_name": ctx.model_name, "temperature": ctx.temperature,
            "settings": sorted(ctx.settings), "sandbox": ctx.sandbox_for is not None}


def check_task_equality(signatures: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Every arm's signature equals the first arm's; names the arm and the differing field."""
    problems: list[str] = []
    items = list(signatures.items())
    if len(items) < 2:
        return problems
    ref_arm, ref = items[0]
    for arm, sig in items[1:]:
        for key in sorted(set(ref) | set(sig)):
            if ref.get(key) != sig.get(key):
                problems.append(f"{arm}: {key} differs from {ref_arm}'s")
    return problems


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _read_ids(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    chk = sub.add_parser("check")
    src = chk.add_mutually_exclusive_group(required=True)
    src.add_argument("--pin-file", type=Path, help="a file holding the v2-run-pin block")
    src.add_argument("--pin-ref", help="a git ref: read the amendment's pin block from it")
    chk.add_argument("--arms", required=True,
                     help="the launcher's arm list, comma-separated, in its run order")
    chk.add_argument("--validated-ids", type=Path, required=True,
                     help="file of validated fresh case ids, one per line (opaque ids only)")
    chk.add_argument("--dev-runs", nargs="*", default=[])
    chk.add_argument("--repo", type=Path, default=REPO_ROOT)
    order = sub.add_parser("order")
    osrc = order.add_mutually_exclusive_group(required=True)
    osrc.add_argument("--pin-file", type=Path)
    osrc.add_argument("--arms", help="comma-separated arm list in rotation order")
    order.add_argument("--repetitions", type=int, default=3)
    order.add_argument("--exposures", default="blind")
    order.add_argument("cases", nargs="+")
    args = ap.parse_args(argv)

    if args.cmd == "order":
        if args.pin_file is not None:
            pin, bad = parse_pin(args.pin_file.read_text(encoding="utf-8"))
            if pin is None or bad:
                for p in bad:
                    print(f"REFUSED: {p}")
                return 1
            arm_list = list(pin["arms"])
        else:
            arm_list = [a for a in args.arms.split(",") if a]
        for cell in run_order(args.cases, arm_list, repetitions=args.repetitions,
                              exposures=tuple(args.exposures.split(","))):
            print(f"{cell.index:4d}  {cell.case_id}  {cell.exposure}  rep {cell.repetition}  "
                  + " ".join(cell.arms))
        return 0

    repo = args.repo.resolve()
    git = Git(repo)
    text = args.pin_file.read_text(encoding="utf-8") if args.pin_file is not None \
        else git.show(args.pin_ref, AMENDMENT)
    if text is None:
        print(f"REFUSED: {AMENDMENT} cannot be read at {args.pin_ref}: no amendment, no run")
        return 1
    pin, problems = parse_pin(text)
    if pin is not None and not problems:
        problems = preflight(
            pin, git=git, arms=[a for a in args.arms.split(",") if a],
            validated_ids=_read_ids(args.validated_ids),
            dev_run_dirs=[Path(d) for d in args.dev_runs], spend_env=os.environ.get(SPEND_ENV),
            repo=repo)
    for p in problems:
        print(f"REFUSED: {p}")
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
