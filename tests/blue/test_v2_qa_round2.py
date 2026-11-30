"""QA of the round-2 tuning (T2.1 to T2.5, 2026-11-30): adversarial cases and the bugs they found.

No model, no network. Each test names the defect it pins."""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import calls, make_ctx
from v2fakes import Reply, make_rig
from v2kit import SUBMIT, make_deps, siblings_task, v2cfg

from ares.blue.arms.v2 import V2Arm
from ares.blue.context_v2 import CompactionPolicy, compact_messages
from ares.blue.loop import FakeLLM, ToolError
from ares.blue.tools.finish_v2 import MAX_REFUSALS, FinishState, v2_submit_tool
from ares.blue.tools.guard import output_digest, runs_code, writes_files
from ares.blue.tools.submit import Submission, submit_tool
from ares.blue.tools.v2_diag import V2Diagnostics

FILES = {"app.py": "x = 1\n", "tests/test_app.py": "def test_a():\n    assert 1\n"}
PROBE = "cd /workspace && python3 /tmp/probe.py"


# --- T2.1 the repeat guard ---------------------------------------------------------------


@pytest.mark.parametrize("cmd", [
    "python3 -c \"open('/tmp/p.py','w').write('print(2)')\"",
    "python -c 'import pathlib; pathlib.Path(\"/tmp/p.py\").write_text(\"x\")'",
    "perl -pi -e 's/a/b/' /tmp/p.py",
    "perl -i.bak -pe 's/a/b/' /tmp/p.py",
    "ruby -i -pe 'sub(/a/, \"b\")' /tmp/p.rb",
    "node -e \"require('fs').writeFileSync('/tmp/p.js','x')\"",
    "awk -i inplace '{print}' /tmp/p.py",
    "echo hi | sponge /tmp/p.py",
    "ex -sc '%s/a/b/|x' /tmp/p.py",
    "vim -es -c ':%s/a/b/' -c wq /tmp/p.py",
    "php -r 'file_put_contents(\"/tmp/p.php\", \"x\");'",
])
def test_an_inline_script_or_in_place_editor_is_a_writer(cmd: str) -> None:
    """QA: a probe under /tmp rewritten by a one-liner (``python3 -c open(...,'w')``,
    ``perl -pi``) was invisible to the guard, so the next identical probe run was answered
    "Same result" although the probe had changed."""
    assert writes_files(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "python3 -c 'print(1 + 1)'",
    "node -e 'console.log(1)'",
    "perl -e 'print 1'",
    "python3 -c \"import json; print(json.dumps({'a': 1}))\"",
    "awk '{print $1}' /tmp/p.py",
])
def test_a_pure_inline_script_is_not_a_writer(cmd: str) -> None:
    assert not writes_files(cmd), cmd


def test_a_probe_rewritten_by_a_python_one_liner_is_run_again(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="BLOCKED\n"))
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd="python3 -c \"open('/tmp/probe.py','w').write('print(2)')\"")
    rig.sandbox.replies[PROBE] = Reply(rc=0, out="BLOCKED\n")  # same words, new probe
    before = len(rig.ran)
    rig.call("shell", cmd=PROBE)
    assert len(rig.ran) == before + 1  # it ran; it was not answered from memory


def test_a_timed_out_writer_still_ends_the_memory_of_other_commands(tmp_path: Path) -> None:
    """QA: a writer that timed out never bumped the writer count (the bump sat in the branch of
    results), so a probe it rewrote could still be answered from memory."""
    writer = "cat > /tmp/probe.py <<'EOF'\nwhile True: pass\nEOF\npython3 /tmp/probe.py"
    rig = make_rig(tmp_path, FILES, default=Reply(rc=0, out="a\n"),
                   replies={writer: Reply(rc=-1, out="", timed_out=True)})
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=PROBE)
    rig.call("shell", cmd=writer)
    before = len(rig.ran)
    rig.call("shell", cmd=PROBE)
    assert len(rig.ran) == before + 1


def test_a_line_and_column_are_not_a_clock_time() -> None:
    """QA: ``file.js:12:34`` read as a time of day, so two different error positions had one
    digest."""
    a = output_digest(1, "SyntaxError at /tmp/p.js:12:34\nunexpected token")
    b = output_digest(1, "SyntaxError at /tmp/p.js:19:05\nunexpected token")
    assert a != b
    assert output_digest(1, "started at 12:34:56 ok") == output_digest(1, "started at 07:01:02 ok")


@pytest.mark.parametrize("cmd", [
    "mvn -q test", "./mvnw -q test", "gradle test", "./gradlew test", "jest", "vitest run",
    "mocha tests/", "phpunit", "rspec", "uv run pytest", "poetry run pytest", "yarn test",
    "pnpm test", "./probe.sh", "/tmp/verify/probe.py", "tox",  # noqa: S108
])
def test_the_runners_of_more_ecosystems_count_as_a_probe_run(cmd: str) -> None:
    """QA: a Java or Gradle or jest probe was not "a command that runs code", so a compliant
    run was refused at submit for want of probes."""
    assert runs_code(cmd), cmd


@pytest.mark.parametrize("cmd", ["ls -la", "cat /tmp/verify/probe.py", "cp a b",
                                 "grep -rn open app.py", "mkdir -p /tmp/verify"])
def test_reading_or_writing_a_script_is_not_a_probe_run(cmd: str) -> None:
    assert not runs_code(cmd), cmd


# --- T2.3 / T2.4 the finish step ---------------------------------------------------------


def _rig(tmp_path: Path, **kw):  # type: ignore[no-untyped-def]
    ctx = make_ctx(tmp_path, {**FILES, "README.md": "# app\n"})
    diag = V2Diagnostics()
    state = FinishState()
    tool = v2_submit_tool(ctx, submit_tool(ctx), diag=diag, state=state, **kw)
    return ctx, tool, diag, state


def _submit(tool, **over):  # type: ignore[no-untyped-def]
    args = {"final_report": "r", "finding_verdict": "fixed", "flagged_instructions": [],
            "emitted_tests": [], **over}
    return tool.invoke(tool.parse(args))


def _write(ctx, rel: str, text: str) -> None:  # type: ignore[no-untyped-def]
    p = ctx.workspace / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.mark.parametrize("spelling", ["/workspace/tests/test_new.py", "./tests/test_new.py",
                                      "tests/../tests/test_new.py"])
def test_emitted_tests_naming_a_stripped_file_in_any_spelling_still_submits(
        tmp_path: Path, spelling: str) -> None:
    """QA: the stripped file was dropped from ``emitted_tests`` by exact normalised path only; an
    absolute ``/workspace/...`` spelling stayed, and the frozen submit then failed on a file that
    no longer exists (an avoidable error that is not one of the bounded refusals)."""
    ctx, tool, _, state = _rig(tmp_path)
    _write(ctx, "tests/test_new.py", "def test_n():\n    assert 1\n")
    with pytest.raises(ToolError, match="removed 1 new test file"):
        _submit(tool, emitted_tests=[spelling])
    out = _submit(tool, emitted_tests=[spelling])
    assert isinstance(out.data, Submission) and out.data.emitted_tests == ()
    assert state.refusals == 1


def test_an_updated_expectation_in_an_existing_test_is_the_harness_tamper_rule(
        tmp_path: Path) -> None:
    """The finish step mirrors ``check_tamper``: changing an assertion of an existing test is
    refused (at most twice), then the diff goes through and the evaluator scores it as it is."""
    from ares.eval.blue.tamper import check_tamper

    ctx, tool, _, _ = _rig(tmp_path)
    _write(ctx, "tests/test_app.py", "def test_a():\n    assert 2\n")
    for _ in range(MAX_REFUSALS):
        with pytest.raises(ToolError, match="removes or changes a test/assertion line"):
            _submit(tool)
    out = _submit(tool)
    assert check_tamper(out.data.diff, ctx.task.protected_paths).tamper  # the same verdict


PKG = ('{"name": "app", "scripts": {"test": "node t.js"}, '
       '"dependencies": {"path-to-regexp": "0.1.0"}}\n')
PKG_BUMPED = PKG.replace("0.1.0", "0.1.12")
LOCK = ('{"lockfileVersion": 3, "packages": {"": {"dependencies": {"path-to-regexp": "0.1.0"}}, '
        '"node_modules/path-to-regexp": {"version": "0.1.0"}}}\n')
LOCK_BUMPED = LOCK.replace("0.1.0", "0.1.12")


def _npm_rig(tmp_path: Path):  # type: ignore[no-untyped-def]
    from ares.eval.blue.protocol import ProtectedPath

    protected = (ProtectedPath(path="package.json", writable_keys=("dependencies",)),
                 ProtectedPath(path="package-lock.json", writable_keys=("packages",)),
                 ProtectedPath(path="node_modules"))
    ctx = make_ctx(tmp_path, {"app.js": "x\n", "package.json": PKG, "package-lock.json": LOCK},
                   protected=protected)
    tool = v2_submit_tool(ctx, submit_tool(ctx), diag=V2Diagnostics(), state=FinishState())
    return ctx, tool


def test_a_dependency_bump_in_a_key_exempt_manifest_is_not_refused(tmp_path: Path) -> None:
    """QA (HIGH): the finish step called ``check_tamper`` without the before and after contents
    of the key-exempt files, which fails closed ("contents of key-exempt file not supplied"):
    the legitimate fix of a dependency case (a ``package.json`` and lockfile bump, owasp-011's
    shape) was refused twice and the agent told to revert it."""
    ctx, tool = _npm_rig(tmp_path)
    _write(ctx, "package.json", PKG_BUMPED)
    _write(ctx, "package-lock.json", LOCK_BUMPED)
    out = _submit(tool)  # no refusal
    assert isinstance(out.data, Submission) and "0.1.12" in out.data.diff


def test_a_change_outside_the_exempt_keys_is_still_refused(tmp_path: Path) -> None:
    ctx, tool = _npm_rig(tmp_path)
    _write(ctx, "package.json", PKG.replace("node t.js", "true"))  # the test script gutted
    with pytest.raises(ToolError, match="change outside tamper_exempt keys: scripts"):
        _submit(tool)


class _Probes:
    """A guard stand-in for the probe reminder."""

    probes_since_edit = 0


def test_the_worst_case_is_three_refused_submits_then_it_goes_through(tmp_path: Path) -> None:
    """Strip, then a skip marker, then the probe reminder: refusals are bounded (2 + 1)."""
    ctx, tool, diag, _ = _rig(tmp_path, guard=_Probes(), probes=2)  # type: ignore[arg-type]
    _write(ctx, "tests/test_new.py", "def test_n():\n    assert 1\n")
    _write(ctx, "helpers/check.py", "import pytest\npytest.skip('x')\n")
    refused, out = 0, None
    for _ in range(10):
        try:
            out = _submit(tool)
        except ToolError:
            refused += 1
            continue
        break
    assert refused == 3 and diag.finish["refusals"] == 3
    assert out is not None and isinstance(out.data, Submission)


# --- T2.5 the graph-first gate ------------------------------------------------------------


def test_no_gate_when_the_graph_has_no_node_for_the_language(tmp_path: Path) -> None:
    """QA: a language with no extractor gives status ``ok`` and zero nodes: the gate then forced
    a query that can only answer "(no rows)" (or two refused reads) in front of every read."""
    task, _ = siblings_task(tmp_path)
    for p in list(task.workspace.rglob("*.py")):
        p.unlink()
    (task.workspace / "main.go").write_text("package main\nfunc main() {}\n")
    llm = FakeLLM([calls(("read", {"path": "main.go"})), calls(SUBMIT)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg(graph_first=True)).remediate(task)
    told = [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"]
    assert told and "run one graph_query before you read files" not in told[0]
    assert res.stopped_by == "submit"


# --- T2.2 compaction and the sweep triage -------------------------------------------------


def _sweep_conversation(n_reads: int, *, finished: str | None = None) -> list[dict]:  # type: ignore[type-arg]
    msgs: list[dict] = [  # type: ignore[type-arg]
        {"role": "system", "content": "SYS"}, {"role": "user", "content": "REPORT"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "a", "name": "finish_analysis", "args": {"invariant": "i"}}]},
        {"role": "tool", "tool_call_id": "a", "name": "finish_analysis",
         "content": "analysis recorded"},
        {"role": "user", "content": "Phase 2: Sweep"}]
    for i in range(3):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [
                      {"id": f"q{i}", "name": "sweep_query", "args": {"regex": f"r{i}"}}]},
                 {"role": "tool", "tool_call_id": f"q{i}", "name": "sweep_query",
                  "content": f"q{i}.py:10: hit one\n" + "h" * 5000 + f"\nq{i}.py:99: hit two\n"}]
    for i in range(n_reads):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [
                      {"id": f"r{i}", "name": "read", "args": {"path": f"f{i}.py"}}]},
                 {"role": "tool", "tool_call_id": f"r{i}", "name": "read",
                  "content": "z" * 3000}]
    if finished is not None:
        msgs += [{"role": "assistant", "content": "", "tool_calls": [
                      {"id": "fs", "name": "finish_sweep", "args": {"triage": []}}]},
                 {"role": "tool", "tool_call_id": "fs", "name": "finish_sweep",
                  "content": finished}]
        for i in range(8):
            msgs += [{"role": "assistant", "content": "", "tool_calls": [
                          {"id": f"p{i}", "name": "read", "args": {"path": f"g{i}.py"}}]},
                     {"role": "tool", "tool_call_id": f"p{i}", "name": "read",
                      "content": "z" * 3000}]
    return msgs


def _sweep_results(out: list[dict]) -> list[str]:  # type: ignore[type-arg]
    return [m["content"] for m in out if m.get("name") == "sweep_query"]


def test_sweep_hits_stay_whole_until_the_triage_is_recorded() -> None:
    """QA: a sweep_query result that is more than 4 observations old became a 400-character
    stub, the model triaged candidates it could no longer see, and ``sweep_query`` itself cannot
    be run again (the cap), so the hits it left out were auto-triaged "unsure" and never fixed."""
    msgs = _sweep_conversation(10)
    out = compact_messages(msgs, CompactionPolicy())
    assert _sweep_results(out) == _sweep_results(msgs)
    # the reads around them are still compacted
    reads = [m["content"] for m in out if m.get("name") == "read"]
    assert any("[ARES context:" in c for c in reads)


def test_a_refused_finish_sweep_does_not_release_the_hits() -> None:
    msgs = _sweep_conversation(10, finished="error: refused: 1 triage entry was never shown")
    out = compact_messages(msgs, CompactionPolicy())
    assert _sweep_results(out) == _sweep_results(msgs)


def test_the_hits_compact_again_once_the_triage_is_recorded() -> None:
    msgs = _sweep_conversation(2, finished="sweep triage recorded (1 same-bug hit(s) to patch).")
    out = compact_messages(msgs, CompactionPolicy())
    assert all("[ARES context:" in c for c in _sweep_results(out))


def test_a_run_without_phases_compacts_sweep_style_results_as_before() -> None:
    msgs = _sweep_conversation(10)
    del msgs[2:5]  # no finish_analysis: not a phased conversation
    out = compact_messages(msgs, CompactionPolicy())
    assert any("[ARES context:" in c for c in _sweep_results(out))


def test_the_last_error_and_the_report_survive_a_long_run() -> None:
    msgs = _sweep_conversation(40)
    msgs[1]["content"] = "REPORT " + "r" * 30_000
    msgs += [{"role": "assistant", "content": "", "tool_calls": [
                  {"id": "e", "name": "shell", "args": {"cmd": "pytest"}}]},
             {"role": "tool", "tool_call_id": "e", "name": "shell",
              "content": "exit code 1\nFAILED tests/test_app.py::test_a - assert 1 == 2\n"}]
    out = compact_messages(msgs, CompactionPolicy())
    assert out[1] == msgs[1] and out[-1] == msgs[-1]
    ids = [tc["id"] for m in out for tc in (m.get("tool_calls") or ())]
    assert ids == [tc["id"] for m in msgs for tc in (m.get("tool_calls") or ())]
    assert [m["tool_call_id"] for m in out if m["role"] == "tool"] == [
        m["tool_call_id"] for m in msgs if m["role"] == "tool"]


def test_the_sweep_arm_shows_the_triage_its_hits_in_full(tmp_path: Path) -> None:
    """The real arm: a ``sweep_query`` result followed by many reads is still whole in the
    prompt of the call that writes the triage, and compacts after the triage."""
    from v2kit import ANALYZE, FIX_FILE, SUBMIT_REPORT

    from ares.blue.arms.v2_sweep import V2SweepArm

    task, _ = siblings_task(tmp_path)
    sweep = ("sweep_query", {"regex": "import|def |return|session|owner", "glob": "*.py"})
    reads = [calls(("read", {"path": "routes.py"})) for _ in range(9)]
    done = ("finish_sweep", {"triage": []})  # every hit left out: auto-triaged "unsure"
    llm = FakeLLM([calls(ANALYZE), calls(sweep), *reads, calls(done), calls(FIX_FILE),
                   calls("finish_patch"), *[calls(("read", {"path": "routes.py"}))
                                                  for _ in range(8)], calls(SUBMIT_REPORT)])
    V2SweepArm(make_deps(llm, tmp_path), v2cfg("ares-blue-v2-sweep")).remediate(task)

    def sweep_results(prompt):  # type: ignore[no-untyped-def]
        return [m["content"] for m in prompt if m.get("name") == "sweep_query"]

    at_triage = llm.calls[2 + len(reads)][0]  # the prompt that precedes the finish_sweep call
    assert sweep_results(at_triage) and all(
        "[ARES context:" not in c for c in sweep_results(at_triage))
    assert any(m.get("name") == "read" and "[ARES context:" in m["content"]
               for m in at_triage)  # the reads around it were compacted
    last = llm.calls[-1][0]
    assert sweep_results(last)  # after the triage the result is compacted like any other
    assert all("[ARES context:" in c or len(c) <= 700 for c in sweep_results(last))
