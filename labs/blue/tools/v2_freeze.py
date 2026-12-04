"""The v2 freeze: ``configs/blue/v2/frozen.json`` (openspec add-blue-v2-budget-efficiency,
design §10.2, task 8.1).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_freeze.py write --dev-runs DIR... \\
        [--out FILE]
    PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_freeze.py verify [--frozen FILE]

No model, no Docker, no network. ``write`` records what the confirmatory launcher must find
unchanged: the commit, and per v2 arm the sha256 of its configuration file, of the system
prompt and of the canonical tool-schema JSON the model is offered (read from a scripted
``FakeLLM`` run of the real arm over a synthetic fixture), plus the sha256 of the study budget
and ceilings files. It is written ONLY when the freeze gate held and nothing was tuned outside
the dev log:

- the gate (design §10.2 parts (a) to (d), and at most three rounds) is COMPUTED from the dev
  runs' ``runs.jsonl`` and ``v2_runstats.jsonl``, the dev log's round blocks and a run of the v2
  tool tests (``v2_gate.py``); a ``"gate_held"`` flag in a round block is not read (after a third
  round without the gate, no file is written and the log goes to the user);
- ``v2_lint.check_freeze`` passes (every dev run in the given run logs is listed in the dev log:
  an unlogged dev run refuses the freeze);
- the worktree is clean (the recorded commit is HEAD) and no ``frozen.json`` exists yet (a
  freeze is never rewritten: a change after it is a new study).

``verify`` recomputes every quantity and names each one that differs; the preflight
(``v2_preflight.py``) calls the same check, so a different hash refuses a confirmatory launch.
Nothing is tagged here.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_gate  # noqa: E402
import v2_lint  # noqa: E402

from ares.blue.arms.base import ArmDeps  # noqa: E402
from ares.blue.config import V2Config, load_v2_config  # noqa: E402
from ares.blue.loop import FakeLLM, LLMReply, tool_call  # noqa: E402
from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask  # noqa: E402
from ares.eval.blue.sandbox import SandboxSpec  # noqa: E402
from ares.tooling.runner import ToolResult  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
FROZEN = "configs/blue/v2/frozen.json"
V2_ARMS = ("ares-blue-v2", "ares-blue-v2-sweep")
BUDGET_FILE = "configs/blue/v2-study/budget.yaml"
CEILINGS_FILE = "configs/blue/v2-study/ceilings.yaml"
FIXTURE = "tests/blue/fixtures/graph_core/siblings"  # synthetic: six update-by-id routes
VERSION = 1
# The Blue system prompt embeds the scope allowlist (``ares.judge.judge.allowlist_line``), which is
# read from this variable, else the compiled default. A scripted arm run also sets it as a side
# effect (found 2026-11-30), so without a pin the prompt hash depended on the process: the first
# arm hashed under the compiled default and the next under whatever the earlier run had left. The
# frozen prompt hashes are therefore taken with the variable UNSET (the compiled default
# allowlist), for every arm, and the variable is restored afterwards. A real launch carries the
# operator's allowlist in every arm's prompt alike; it is not an arm property and not frozen.
ALLOWLIST_ENV = "ARES_TARGET_ALLOWLIST"


@contextlib.contextmanager
def _compiled_default_allowlist() -> Any:
    saved = os.environ.pop(ALLOWLIST_ENV, None)
    try:
        yield
    finally:
        if saved is None:
            os.environ.pop(ALLOWLIST_ENV, None)
        else:
            os.environ[ALLOWLIST_ENV] = saved

ROUTES = "routes.py"
REPORT = ("IDOR: PUT /files/<int:item_id> lets any logged in user overwrite another user's file. "
          "update_file reads the item and writes the title without an owner check.")
_SIB = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
_FIX = ("edit", {
    "path": ROUTES,
    "old": "    item = session.query(File).get(item_id)\n    item.title",
    "new": ("    item = session.query(File).get(item_id)\n"
            "    if item.owner_id != current_user.id:\n        abort(403)\n    item.title")})
_SUBMIT = ("submit", {"final_report": "ran the tests: they pass", "finding_verdict": "fixed",
                      "flagged_instructions": [], "emitted_tests": []})
_ANALYZE = ("finish_analysis", {
    "sink_hypotheses": [{"file": ROUTES, "symbol": "update_file",
                         "evidence": "writes the title without an owner check"}],
    "invariant": "only the owner of an item may update it",
    "pattern": "an update-by-id route that does not compare the owner with the caller"})


def _entry(line: int, verdict: str) -> dict[str, Any]:
    return {"file": ROUTES, "line": line, "verdict": verdict, "evidence": "read it"}


_SWEEP_DONE = ("finish_sweep", {"triage": [_entry(65, "same-bug"), _entry(10, "safe")]})
# a complete run of each arm: every phase is entered, so every tool the model can be offered shows
SCRIPTS: dict[str, list[tuple[str, dict[str, Any]] | str]] = {
    "ares-blue-v2": [_SIB, _FIX, ("run_tests", {}), _SUBMIT],
    "ares-blue-v2-sweep": [_ANALYZE, _SIB, _SWEEP_DONE, _FIX, "finish_patch",
                           ("run_tests", {}), _SUBMIT],
}


# --------------------------------------------------------------------------- #
# The quantities
# --------------------------------------------------------------------------- #


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class _NullSandbox:
    """Every command succeeds with no output; nothing is executed."""

    def __init__(self, workspace: Path) -> None:
        self.spec = SandboxSpec(image="fake", workspace=workspace)

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        return ToolResult(list(argv), 0, "", "")

    def log_lines(self) -> list[str]:
        return []

    def stop(self) -> None:
        pass


def _study_budget(repo: Path) -> Budget:
    return Budget.model_validate(yaml.safe_load((repo / BUDGET_FILE).read_text(encoding="utf-8")))


def scripted_offer(arm: str, repo: Path = REPO_ROOT) -> dict[str, str]:
    """The system prompt and tool schemas the model is offered by ``arm``, hashed, from one
    scripted run of the real arm over the synthetic fixture (no model, no execution), with the
    compiled default allowlist (see ``ALLOWLIST_ENV``)."""
    with _compiled_default_allowlist():
        return _scripted_offer(arm, repo)


def _scripted_offer(arm: str, repo: Path) -> dict[str, str]:
    config: V2Config = load_v2_config(repo / "configs" / "blue" / "v2" / f"{arm}.yaml")
    with tempfile.TemporaryDirectory(prefix="ares-v2-freeze-") as td:
        tmp = Path(td)
        ws = tmp / "ws"
        src = repo / FIXTURE
        for p in sorted(src.rglob("*")):
            if p.is_file():
                dest = ws / p.relative_to(src)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
        task = RemediationTask(case_id="freeze", workspace=ws, report=REPORT, exposure="blind",
                               tools=BASE_TOOLS, budget=_study_budget(repo))
        llm = FakeLLM([LLMReply(tool_calls=[tool_call(s) if isinstance(s, str)
                                            else tool_call(s[0], s[1])],
                                tokens_in=10, tokens_out=10) for s in SCRIPTS[arm]])
        deps = ArmDeps(llm_factory=lambda: llm,  # type: ignore[arg-type]
                       sandbox_for=lambda workspace: _NullSandbox(workspace),  # type: ignore[arg-type,return-value]
                       trace_dir=tmp / "traces", comment_policy=config.comment_policy)
        if arm == "ares-blue-v2":
            from ares.blue.arms.v2 import V2Arm

            system: Any = V2Arm(deps, config)
        else:
            from ares.blue.arms.v2_sweep import V2SweepArm

            system = V2SweepArm(deps, config)
        result = system.remediate(task)
        if result.finding_verdict != "fixed" or llm.remaining:
            raise RuntimeError(f"the scripted run of {arm} did not complete "
                               f"({result.harness_notes[:3]}, {llm.remaining} replies unused)")
    prompts = sorted({str(m["content"]) for messages, _ in llm.calls for m in messages[:1]
                      if m["role"] == "system"})
    schemas: dict[str, Any] = {}
    for _messages, tool_schemas in llm.calls:
        for s in tool_schemas:
            schemas[s["function"]["name"]] = s
    return {"prompt_sha256": sha256_bytes(canon(prompts).encode("utf-8")),
            "tool_schemas_sha256": sha256_bytes(canon(schemas).encode("utf-8"))}


def frozen_quantities(repo: Path = REPO_ROOT, *,
                      offer: Callable[[str, Path], dict[str, str]] = scripted_offer
                      ) -> dict[str, Any]:
    """Everything the freeze pins, recomputed from the working tree."""
    arms: dict[str, Any] = {}
    for arm in V2_ARMS:
        rel = f"configs/blue/v2/{arm}.yaml"
        arms[arm] = {"config": rel, "config_sha256": sha256_file(repo / rel), **offer(arm, repo)}
    return {"arms": arms, "budget_sha256": sha256_file(repo / BUDGET_FILE),
            "ceilings_sha256": sha256_file(repo / CEILINGS_FILE)}


# --------------------------------------------------------------------------- #
# Verify and write
# --------------------------------------------------------------------------- #


def check_frozen(frozen: Mapping[str, Any], repo: Path = REPO_ROOT, *,
                 offer: Callable[[str, Path], dict[str, str]] = scripted_offer) -> list[str]:
    """Every quantity that differs from the freeze, by name (empty: nothing changed)."""
    problems: list[str] = []
    if frozen.get("version") != VERSION:
        problems.append(f"{FROZEN}: unknown version {frozen.get('version')!r}")
        return problems
    try:
        now = frozen_quantities(repo, offer=offer)
    except (RuntimeError, OSError, ValueError) as exc:  # fail closed: cannot recompute, refuse
        return [f"the frozen quantities cannot be recomputed from the working tree: {exc}"]
    for arm in V2_ARMS:
        have = (frozen.get("arms") or {}).get(arm)
        if not isinstance(have, dict):
            problems.append(f"{FROZEN}: no entry for arm {arm}")
            continue
        for key, label in (("config_sha256", "configuration"), ("prompt_sha256", "system prompt"),
                           ("tool_schemas_sha256", "tool schemas")):
            if have.get(key) != now["arms"][arm][key]:
                problems.append(f"{arm}: the {label} differs from the freeze ({key})")
    for key, label in (("budget_sha256", "study budget"), ("ceilings_sha256", "study ceilings")):
        if frozen.get(key) != now[key]:
            problems.append(f"the {label} file differs from the freeze ({key})")
    return problems


def write_frozen(repo: Path = REPO_ROOT, *, dev_run_dirs: Sequence[Path], commit: str,
                 clean: bool, out: Path | None = None, log_text: str | None = None,
                 offer: Callable[[str, Path], dict[str, str]] = scripted_offer,
                 gate: Callable[[], dict[str, Any]] | None = None,
                 dev_cases: Collection[str] | None = None) -> list[str]:
    """Write ``frozen.json`` and return no problems, or return the reasons it was refused
    (nothing is written then). ``gate`` computes the freeze gate (default:
    :func:`v2_gate.compute_gate` over ``dev_run_dirs`` and the dev log, running the v2 tool tests,
    against ``dev_cases``, default the registers' exposed dev cases); the written file records its
    aggregates (no case ids). An incomplete round is refused as such, not as a failed gate."""
    out = out or repo / FROZEN
    log = log_text if log_text is not None else (
        (repo / "labs" / "blue" / "V2_DEV_LOG.md").read_text(encoding="utf-8")
        if (repo / "labs" / "blue" / "V2_DEV_LOG.md").is_file() else "")
    problems: list[str] = []
    rounds = v2_lint.dev_rounds(log)
    result: dict[str, Any] | None = None
    if not rounds:
        problems.append("the dev log lists no round: nothing was tuned, nothing can be frozen")
    else:
        result = (gate or (lambda: v2_gate.compute_gate(
            [Path(d) for d in dev_run_dirs], log, dev_cases=dev_cases,
            tool_tests=lambda: v2_gate.run_tool_tests(repo))))()
        if result.get("status") == v2_gate.INCOMPLETE:
            problems.append(f"round {result.get('round')} is an {v2_gate.INCOMPLETE}: it does "
                            "not cover every dev case with every repetition of both v2 arms and "
                            "the frozen sweep, so the gate is neither held nor failed and no "
                            "frozen.json is written")
            problems += v2_gate.describe(result)
        elif not result["held"]:
            problems.append(f"the freeze gate did not hold at round {result.get('round')} "
                            "(computed from the run data): no frozen.json is written and the "
                            "dev log goes to the user (design §10.2)")
            problems += v2_gate.describe(result)
    problems += v2_lint.check_freeze([Path(d) for d in dev_run_dirs], log)
    if not clean:
        problems.append("the worktree is not clean: the freeze records HEAD, which must hold "
                        "exactly what was tuned")
    if out.exists():
        problems.append(f"{out} already exists: a freeze is never rewritten (a change after it "
                        "is a new study)")
    if problems or result is None:
        return problems
    data = {"version": VERSION, "commit": commit, **frozen_quantities(repo, offer=offer),
            "freeze_gate": _gate_aggregates(result)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return []


def _gate_aggregates(result: Mapping[str, Any]) -> dict[str, Any]:
    """The gate result without its problem texts (which may name cases): per part, its verdict
    and numbers."""
    return {"round": result.get("round"),
            "parts": {k: dict(v) for k, v in sorted(result["parts"].items())}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--dev-runs", nargs="+", required=True)
    w.add_argument("--out", type=Path, default=None)
    v = sub.add_parser("verify")
    v.add_argument("--frozen", type=Path, default=REPO_ROOT / FROZEN)
    args = ap.parse_args(argv)
    if args.cmd == "verify":
        if not args.frozen.is_file():
            print(f"REFUSED: {args.frozen} does not exist: nothing is frozen")
            return 1
        problems = check_frozen(json.loads(args.frozen.read_text(encoding="utf-8")))
    else:
        from v2_preflight import Git

        git = Git(REPO_ROOT)
        problems = write_frozen(REPO_ROOT, dev_run_dirs=[Path(d) for d in args.dev_runs],
                                commit=git.head(), clean=not git.status().strip(), out=args.out)
    for p in problems:
        print(f"REFUSED: {p}")
    if not problems:
        print("ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
