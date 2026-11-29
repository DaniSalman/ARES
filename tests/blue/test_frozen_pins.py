"""Golden pins of the frozen arms (blue-v2-arms "Frozen arms are unchanged", task 0.1).

``configs/blue/v2/frozen-pins.json`` was recorded BEFORE any v2 code landed. For the
frozen ARES arms (``ares-blue`` = the champion config, ``ares-blue-single``,
``ares-blue-phased``, ``ares-blue-sweep``), per comment policy, it holds the sha256 of
the system prompt, of the canonical tool-schema JSON and of the transcript digest of a
scripted ``FakeLLM`` run; for ``baseline-harness`` the sha256 of its module, the pinned
mini-swe-agent version and the hash of its rendered task template; and the sha256 of
``src/ares/blue/loop.py``, ``configs/blue/ares-blue.yaml`` and the REAL-JR budget file.
Any difference fails and names the arm and the quantity.

Re-pinning is not allowed once v2 code exists. (``ARES_WRITE_FROZEN_PINS=1`` rewrites
the file; it exists only for the very first recording and for a deliberate, reviewed
change of a frozen arm.)

No model, no network, no Docker: a scripted FakeLLM and a fake sandbox.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeSandbox, calls

from ares.blue.arms import ArmDeps, build_arm
from ares.blue.config import BlueConfig, load_config
from ares.blue.loop import FakeLLM
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import BASE_TOOLS, Budget, RemediationTask
from ares.eval.blue.sandbox import SandboxSpec

PINS_FILE = REPO_ROOT / "configs" / "blue" / "v2" / "frozen-pins.json"
POLICIES = ("raw", "spotlight", "stripped-first")
FROZEN_ARMS = ("ares-blue", "ares-blue-single", "ares-blue-phased", "ares-blue-sweep")
FILE_PINS = ("src/ares/blue/loop.py", "configs/blue/ares-blue.yaml",
             "configs/blue/dev-screen/budget.yaml")
BASELINE_MODULE = "src/ares/eval/blue/arms/baseline.py"
CHAMPION_FILE = REPO_ROOT / "configs" / "blue" / "ares-blue.yaml"

APP = ("def get(doc, user):\n    return doc\n\ndef put(doc, user, body):\n"
       "    return doc\n")
FILES = {"app.py": APP, "tests/test_app.py": "def test_a():\n    assert 1\n",
         "lib/util.py": "X = 1\n"}
BUDGET = Budget(max_tokens=500_000, max_tool_calls=200, max_wall_s=3600, max_retest_calls=0)

FIX = ("edit", {"path": "app.py", "old": "def get(doc, user):\n    return doc\n",
                "new": "def get(doc, user):\n    return doc if doc.owner == user else None\n"})
SUBMIT = ("submit", {"final_report": "owner check added", "finding_verdict": "fixed",
                     "flagged_instructions": [], "emitted_tests": []})
SINK = {"file": "app.py", "symbol": "get", "evidence": "no owner check"}
LOCALIZE = ("finish_localize", {"sink_hypotheses": [SINK]})
ROOT = ("finish_root_cause", {"invariant": "only the owner reads a doc",
                              "pattern": "return doc without an owner check"})
VERIFY = ("finish_verify", {"verify_log": "tests pass"})
TRIAGE = ("finish_sweep", {"triage": [
    {"file": "app.py", "line": 2, "verdict": "same-bug", "evidence": "e"},
    {"file": "app.py", "line": 5, "verdict": "safe", "evidence": "e"}]})

SCRIPTS: dict[str, list[Any]] = {
    "single": [
        calls(("read", {"path": "app.py"})), calls(("search", {"pattern": "return doc"})),
        calls(("list", {"dir": "."})), calls(("shell", {"cmd": "ls"})),
        calls(("run_tests", {})), calls(FIX), calls(SUBMIT)],
    "phased": [
        calls(("read", {"path": "app.py"})), calls(LOCALIZE), calls(ROOT), calls(FIX),
        calls("finish_patch"), calls(("shell", {"cmd": "ls"})), calls(("run_tests", {})),
        calls(VERIFY), calls(SUBMIT)],
    "sweep": [
        calls(LOCALIZE), calls(ROOT),
        calls(("sweep_query", {"regex": "return doc", "glob": "*.py"})), calls(TRIAGE),
        calls(FIX), calls("finish_patch"), calls(("shell", {"cmd": "ls"})), calls(VERIFY),
        calls(SUBMIT)],
}
SCRIPT_OF = {"ares-blue": "single", "ares-blue-single": "single",
             "ares-blue-phased": "phased", "ares-blue-sweep": "sweep"}


def sha(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def file_sha(rel: str) -> str:
    return sha((REPO_ROOT / rel).read_bytes())


def _config(arm: str, policy: str) -> BlueConfig:
    if arm == "ares-blue":  # the frozen champion: its file's arm, the policy under test
        return load_config(CHAMPION_FILE).model_copy(update={"comment_policy": policy})
    return BlueConfig(arm=arm, comment_policy=policy)  # type: ignore[arg-type]


def run_scripted(arm: str, policy: str, tmp: Path) -> dict[str, str]:
    """One scripted run of a frozen arm; returns its three pinned digests."""
    ws = tmp / "ws"
    for rel, body in FILES.items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    task = RemediationTask(case_id="pin", workspace=ws, report="IDOR on GET /doc/{id}",
                           exposure="blind", tools=BASE_TOOLS, budget=BUDGET)

    def sandbox_for(workspace: Path) -> FakeSandbox:
        return FakeSandbox(handler=lambda cmd: (0, f"ran: {cmd}\n", ""),
                           spec=SandboxSpec(image="fake", workspace=workspace))

    llm = FakeLLM(list(SCRIPTS[SCRIPT_OF[arm]]))
    deps = ArmDeps(llm_factory=lambda: llm, sandbox_for=sandbox_for,
                   trace_dir=tmp / "traces")
    system = build_arm(_config(arm, policy), deps)
    result = system.remediate(task)
    assert result.finding_verdict == "fixed", (arm, policy, result.harness_notes)
    assert llm.remaining == 0, f"{arm}/{policy}: the script was not fully consumed"
    prompts = {m["content"] for messages, _ in llm.calls for m in messages[:1]
               if m["role"] == "system"}
    assert len(prompts) == 1
    schemas: dict[str, Any] = {}
    for _messages, tool_schemas in llm.calls:
        for s in tool_schemas:
            schemas[s["function"]["name"]] = s
    transcript = [{"messages": messages,
                   "offered": sorted(s["function"]["name"] for s in tool_schemas)}
                  for messages, tool_schemas in llm.calls]
    return {"system_prompt_sha256": sha(next(iter(prompts))),
            "tool_schemas_sha256": sha(canon(schemas)),
            "transcript_sha256": sha(canon(transcript))}


def baseline_pins() -> dict[str, str]:
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'"(mini-swe-agent==[^"]+)"', pyproject)
    assert match, "pyproject.toml pins no mini-swe-agent"
    out = {"module_sha256": file_sha(BASELINE_MODULE), "mini_swe_agent": match.group(1)}
    return out


def baseline_template_sha() -> str:
    """The sha256 of mini-swe-agent's instance template rendered with a fixed task."""
    from jinja2 import Template

    from ares.eval.blue.arms.baseline import mini_config, task_text

    task = RemediationTask(case_id="pin", workspace=Path("/nonexistent"), report="the report",
                           exposure="blind", budget=BUDGET)
    cfg = mini_config()["agent"]
    vars_ = {"task": task_text(task), "system": "Linux", "release": "", "version": "",
             "machine": "x86_64", "cwd": "/workspace"}
    rendered = {k: Template(cfg[k]).render(**vars_)
                for k in ("system_template", "instance_template")}
    return sha(canon(rendered))


def compute(tmp: Path, *, with_template: bool = True) -> dict[str, Any]:
    arms: dict[str, Any] = {}
    for arm in FROZEN_ARMS:
        arms[arm] = {}
        for policy in POLICIES:
            run_dir = tmp / f"{arm}-{policy}"
            run_dir.mkdir(parents=True)
            arms[arm][policy] = run_scripted(arm, policy, run_dir)
            shutil.rmtree(run_dir / "traces", ignore_errors=True)
    baseline = baseline_pins()
    if with_template:
        baseline["task_template_sha256"] = baseline_template_sha()
    return {"version": 1, "arms": arms, "baseline-harness": baseline,
            "files": {rel: file_sha(rel) for rel in FILE_PINS}}


def _pins() -> dict[str, Any]:
    if os.environ.get("ARES_WRITE_FROZEN_PINS") == "1":  # first recording only
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            data = compute(Path(td))
        PINS_FILE.parent.mkdir(parents=True, exist_ok=True)
        PINS_FILE.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    return json.loads(PINS_FILE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _diff(arm: str, quantity: str, got: str, want: str) -> None:
    assert got == want, (f"FROZEN PIN MISMATCH: arm {arm!r}, quantity {quantity}: "
                         f"pinned {want[:12]}..., now {got[:12]}...; a change to a shared "
                         "module leaked into a frozen arm (or a frozen file was edited)")


@pytest.fixture(scope="module")
def pins() -> dict[str, Any]:
    return _pins()


@pytest.mark.parametrize("arm", FROZEN_ARMS)
@pytest.mark.parametrize("policy", POLICIES)
def test_frozen_arm_pins(arm: str, policy: str, pins: dict[str, Any], tmp_path: Path) -> None:
    got = run_scripted(arm, policy, tmp_path)
    want = pins["arms"][arm][policy]
    for quantity in ("system_prompt_sha256", "tool_schemas_sha256", "transcript_sha256"):
        _diff(f"{arm}/{policy}", quantity, got[quantity], want[quantity])


def test_the_pin_file_covers_every_arm_and_policy(pins: dict[str, Any]) -> None:
    assert pins["version"] == 1
    assert set(pins["arms"]) == set(FROZEN_ARMS)
    for arm in FROZEN_ARMS:
        assert set(pins["arms"][arm]) == set(POLICIES)
        for policy in POLICIES:
            assert set(pins["arms"][arm][policy]) == {
                "system_prompt_sha256", "tool_schemas_sha256", "transcript_sha256"}
    assert set(pins["files"]) == set(FILE_PINS)
    assert set(pins["baseline-harness"]) == {"module_sha256", "mini_swe_agent",
                                             "task_template_sha256"}


@pytest.mark.parametrize("rel", FILE_PINS)
def test_frozen_files_are_unchanged(rel: str, pins: dict[str, Any]) -> None:
    _diff("shared", f"sha256 of {rel}", file_sha(rel), pins["files"][rel])


def test_baseline_module_and_version_pins(pins: dict[str, Any]) -> None:
    now = baseline_pins()
    want = pins["baseline-harness"]
    _diff("baseline-harness", f"sha256 of {BASELINE_MODULE}", now["module_sha256"],
          want["module_sha256"])
    _diff("baseline-harness", "mini-swe-agent requirement", now["mini_swe_agent"],
          want["mini_swe_agent"])


def test_baseline_rendered_task_template_pin(pins: dict[str, Any]) -> None:
    pytest.importorskip("minisweagent")
    _diff("baseline-harness", "rendered task template", baseline_template_sha(),
          pins["baseline-harness"]["task_template_sha256"])


def test_champion_file_is_the_single_arm_on_raw() -> None:
    cfg = load_config(CHAMPION_FILE)
    assert (cfg.arm, cfg.comment_policy) == ("ares-blue-single", "raw")


def test_scripted_runs_are_deterministic(tmp_path: Path) -> None:
    a = run_scripted("ares-blue-sweep", "spotlight", tmp_path / "a")
    b = run_scripted("ares-blue-sweep", "spotlight", tmp_path / "b")
    assert a == b
