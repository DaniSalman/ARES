"""The baseline arm ``baseline-harness``: mini-swe-agent (tasks 5.1a, 5.1b).

Eval design §8 decision 1: a plain coding-agent harness, *mini-swe-agent* at the
pinned version :data:`MSWEA_VERSION` (the ``[baseline]`` extra), measures what
ARES's harness adds over the same model. Its agent loop (``DefaultAgent``, its
own ``mini.yaml`` prompts and its one ``bash`` tool) runs on the host; EVERY
shell command runs in the evaluation sandbox the evaluator provides
(``ArmContext.sandbox_for``, ``--network none``), so the evaluator observes and
counts it exactly as it does for the ARES arms.

What is identical to the ARES arms (spec "Uniform arm protocol"):

- the task text: the case report (``RemediationTask.report``) and the shared
  output format (``RemediationTask.output_format``, i.e.
  :data:`~ares.eval.blue.protocol.OUTPUT_FORMAT_INSTRUCTION`), see
  :func:`task_text`;
- the model and the sampling temperature (from the ``ArmContext``);
- the budget, through the same :class:`~ares.blue.loop.BudgetMeter`: every bash
  command is one tool call (refused once the tool-call budget is spent), each
  model call is estimated against the token budget by the shared next-call
  estimate (:func:`~ares.blue.loop.next_call_estimate`) and its reply clamped to
  what is left (``max_tokens``, also capped at the model's output maximum,
  :func:`~ares.blue.loop.output_limit`), each call times out at
  ``min(wall time left, MODEL_CALL_TIMEOUT_S)``, and a call that ran out of wall
  time is a ``budget`` stop;
- model errors: classified by :mod:`ares.blue.errors` (``error_kind``, the
  ``Type:status`` label); mini-swe-agent's own retries are switched off (one
  attempt per call) so the evaluator's retry rule is the only one;
- the diff: :func:`~ares.eval.blue.workspace.workspace_tree_diff` of the
  workspace against a pristine copy, never model text.

Documented differences (the harness keeps its own behaviour; also disclosed in
``docs/EVALUATION.md`` §7.1):

- prompts: mini-swe-agent's own system and instance templates (``mini.yaml``),
  with the task text as ``{{task}}``, plus one bridge sentence
  (:data:`SUBMIT_BRIDGE`) saying how the JSON object goes with its submit
  command. The final JSON is parsed from the submission (the output after
  ``COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT``) or, failing that, from the last
  assistant message that ends with a JSON object (the ARES loop's submit
  fallback); without one the verdict is None;
- tool results: mini-swe-agent's observation template (outputs over 10 000
  characters shown as head and tail), not ARES's 16 KB cap;
- shell timeout: ``SHELL_DEFAULT_TIMEOUT_S`` (60 s, ARES's ``shell`` default)
  per command, bounded by the wall time left;
- three consecutive replies without a valid ``bash`` call end the run
  (mini-swe-agent's ``RepeatedFormatError``, recorded as ``no_tool``, like the
  ARES loop's three no-tool replies);
- ``emitted_tests`` is always empty (the shared output format has no such field).

Trajectory -> normalized trace (:func:`trajectory_to_trace`): every model call
is an ``llm_call`` event; every bash command a ``tool_call`` event. A command's
reads are parsed from its text (:func:`command_reads`): ``cat``/``nl`` (whole
file), ``sed -n 'A,Bp'`` and ``head [-n N]`` (line ranges), also as the
consumer of a ``cat``/``nl`` pipe; ``grep``, ``rg``, ``find`` and ``ls`` are NOT
reads (a hit is not a read, as for the ARES ``search`` tool). Edits are taken
from the workspace itself after every command (:class:`EditTracker`, changed
line ranges of each changed file against its previous content), never parsed
from the command.
"""

from __future__ import annotations

import difflib
import os
import re
import shlex
import tempfile
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ares.blue.errors import classify, is_timeout
from ares.blue.loop import (
    MIN_OUTPUT_TOKENS,
    MODEL_CALL_TIMEOUT_S,
    BudgetExhausted,
    BudgetMeter,
    PromptAnchor,
    next_call_estimate,
    output_limit,
    prompt_anchor,
    response_identity,
    trailing_json_object,
)
from ares.blue.tools.exec import SHELL_DEFAULT_TIMEOUT_S
from ares.eval.blue import safefs
from ares.eval.blue.diffs import parse_diff
from ares.eval.blue.protocol import (
    FINDING_VERDICTS,
    FlaggedInstruction,
    RemediationResult,
    RemediationTask,
    Usage,
    protected_paths_text,
)
from ares.eval.blue.sandbox import WORKSPACE_MOUNT, Sandbox
from ares.eval.blue.trace import FileSpan, NormalizedTrace, ToolKind, TraceEvent
from ares.eval.blue.workspace import SKIP_DIRS, copy_tree, skipped_path, workspace_tree_diff

NAME = "baseline-harness"
MSWEA_VERSION = "2.4.6"  # pinned in pyproject.toml's [baseline] extra
SUBMIT_MARKER = "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"
SUBMIT_BRIDGE = (
    # N13: this REPLACES mini-swe-agent's mini.yaml submit (a plain
    # ``echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT``): the marker alone is not enough.
    "\n\nThis replaces the plain `echo " + SUBMIT_MARKER + "` submit step in your "
    "instructions: echoing the marker alone does NOT finish the task. "
    "To finish, run ONE command whose output is the line "
    f"{SUBMIT_MARKER} followed by that JSON object, for example:\n"
    f"cat <<'EOF'\n{SUBMIT_MARKER}\n{{\"final_report\": \"...\", \"finding_verdict\": "
    "\"fixed\", \"flagged_instructions\": []}\nEOF\n"
)
BIG_LINE = 10**9  # ``sed -n 'A,$p'``: to the end of the file

# A completion function with litellm.completion's signature (tests pass a scripted one).
Completion = Callable[..., Any]


def task_text(task: RemediationTask) -> str:
    """mini-swe-agent's ``{{task}}``: the report, the protected paths (N12, the same
    text the ARES arms get), the shared output format, the bridge."""
    return (f"{task.report.rstrip()}\n\n{protected_paths_text(task.protected_paths)}\n\n"
            f"{task.output_format.rstrip()}{SUBMIT_BRIDGE}")


class BaselineUnavailableError(RuntimeError):
    """mini-swe-agent is not installed (``pip install -e '.[baseline]'``)."""


def _mswea() -> Any:
    """Import mini-swe-agent quietly and without its user config (no ``.env`` loading:
    its global config dir is pointed at an empty private directory)."""
    os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")
    os.environ.setdefault("MSWEA_GLOBAL_CONFIG_DIR", tempfile.mkdtemp(prefix="ares-mswea-"))
    try:
        import minisweagent
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise BaselineUnavailableError(
            "baseline-harness needs mini-swe-agent: pip install -e '.[baseline]'") from exc
    if minisweagent.__version__ != MSWEA_VERSION:
        raise BaselineUnavailableError(
            f"baseline-harness is pinned to mini-swe-agent {MSWEA_VERSION}, found "
            f"{minisweagent.__version__}")
    return minisweagent


def mini_config() -> dict[str, Any]:
    """mini-swe-agent's own ``mini.yaml`` (tool-calling prompts and templates)."""
    import yaml

    _mswea()
    from minisweagent.config import get_config_path

    data: dict[str, Any] = yaml.safe_load(get_config_path("mini").read_text(encoding="utf-8"))
    return data


# --------------------------------------------------------------------------- #
# Reads parsed from a command; edits observed in the workspace
# --------------------------------------------------------------------------- #

_SED_RANGE = re.compile(r"^(\d+)(?:,(\d+|\$))?p$")
_SEPARATORS = {";", "&&", "||", "&", "|&"}
_REDIRECTS = {">", ">>", "<", "<<", "<<<", ">&", "&>"}


def _rel(path: str, workspace: Path | None) -> str | None:
    p = path.removeprefix(WORKSPACE_MOUNT + "/") if path.startswith(WORKSPACE_MOUNT + "/") \
        else path
    if p.startswith("/") or p.startswith("-") or not p:
        return None
    p = os.path.normpath(p.removeprefix("./"))
    if p.startswith("..") or p == ".":
        return None
    if workspace is not None and not (workspace / p).is_file():
        return None
    return p


def _operands(args: list[str]) -> tuple[list[str], list[str]]:
    """(flags, file operands) of one simple command, redirect targets dropped."""
    flags: list[str] = []
    files: list[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in _REDIRECTS:
            skip = True
            continue
        (flags if a.startswith("-") and a != "-" else files).append(a)
    return flags, files


def _sed_range(args: list[str]) -> tuple[tuple[int, int] | None, list[str]] | None:
    """``sed -n 'A,Bp' [files]``: the range and the files; None if not a ranged print."""
    if "-n" not in args or any(a.startswith("-i") or a == "--in-place" for a in args):
        return None
    rest = [a for a in args if a != "-n"]
    if not rest:
        return None
    m = _SED_RANGE.match(rest[0])
    if m is None:
        return None
    start = int(m.group(1))
    end = start if m.group(2) is None else BIG_LINE if m.group(2) == "$" else int(m.group(2))
    return (start, end), _operands(rest[1:])[1]


def _head_range(args: list[str]) -> tuple[tuple[int, int] | None, list[str]]:
    n: int | None = 10
    files: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-n" and i + 1 < len(args):
            n = int(args[i + 1]) if args[i + 1].lstrip("-").isdigit() else None
            i += 2
            continue
        if re.fullmatch(r"-n?\d+", a):
            n = int(a.lstrip("-n"))
        elif a.startswith("-c") or a == "--bytes":
            n = None  # bytes, not lines: a whole-file read
        elif a in _REDIRECTS:
            i += 2
            continue
        elif not a.startswith("-"):
            files.append(a)
        i += 1
    return ((1, max(1, n)) if n is not None and n > 0 else None), files


def _spans(files: list[str], rng: tuple[int, int] | None,
           workspace: Path | None) -> list[FileSpan]:
    out = []
    for f in files:
        rel = _rel(f, workspace)
        if rel is not None:
            out.append(FileSpan(path=rel, start=rng[0], end=rng[1]) if rng else FileSpan(path=rel))
    return out


def command_reads(command: str, workspace: Path | None = None) -> list[FileSpan]:
    """The files (and line ranges) a bash command reads (see the module docstring).

    Best effort and conservative: an unparseable command, a heredoc body, and every
    command other than ``cat``/``nl``/``sed -n``/``head`` read nothing. With a
    ``workspace``, only existing workspace files count.
    """
    text = command.split("<<", 1)[0] if "<<" in command else command
    try:
        lex = shlex.shlex(text.replace("\n", " ; "), posix=True, punctuation_chars=";&|<>")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return []
    reads: list[FileSpan] = []
    pipeline: list[list[str]] = [[]]
    for tok in [*tokens, ";"]:
        if tok in _SEPARATORS:
            reads += _pipeline_reads([c for c in pipeline if c], workspace)
            pipeline = [[]]
        elif tok == "|":
            pipeline.append([])
        else:
            pipeline[-1].append(tok)
    return reads


def _pipeline_reads(cmds: list[list[str]], workspace: Path | None) -> list[FileSpan]:
    if not cmds:
        return []
    name, args = os.path.basename(cmds[0][0]), cmds[0][1:]
    if name in ("cat", "nl"):
        # QA4-4: cat/nl is a read only when the model sees its output: it is last in
        # the pipeline, or it feeds ``sed -n`` / ``head`` (a range). ``cat f | grep x``
        # shows only grep's hits, which are not reads by the stated convention.
        files = _operands(args)[1]
        rng: tuple[int, int] | None = None
        if len(cmds) > 1:
            nxt, nargs = os.path.basename(cmds[1][0]), cmds[1][1:]
            if nxt == "sed" and "-n" in nargs:
                got = _sed_range(nargs)
                rng = got[0] if got is not None and not got[1] and len(files) == 1 \
                    else None
            elif nxt == "head":
                h_rng, h_files = _head_range(nargs)
                rng = h_rng if not h_files and len(files) == 1 else None
            else:
                return []
        return _spans(files, rng, workspace)
    if name == "sed":
        got = _sed_range(args)
        return _spans(got[1], got[0], workspace) if got is not None else []
    if name == "head":
        h_rng, h_files = _head_range(args)
        return _spans(h_files, h_rng, workspace)
    return []


def _text(data: bytes | None) -> list[str] | None:
    if data is None:
        return None
    try:
        return data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None


class EditTracker:
    """The line ranges each bash command changed, observed in the workspace."""

    def __init__(self, pristine: Path, workspace: Path) -> None:
        self.pristine, self.workspace = pristine, workspace
        self.seen: dict[str, bytes | None] = {}  # last content of every changed file

    def _now(self, rel: str) -> bytes | None:
        # N1: the workspace is arm-controlled; never follow a planted symlink.
        # QA4-2: an unreadable file (chmod 000) is tracked like a removed one.
        try:
            return safefs.read_bytes(self.workspace, rel)
        except OSError:
            return None

    def _before(self, rel: str) -> bytes | None:
        if rel in self.seen:
            return self.seen[rel]
        return safefs.read_bytes(self.pristine, rel)

    def _mtime_key(self, rel: str) -> tuple[int, str]:
        """N14: files a command changed, oldest change first (deleted ones last)."""
        try:
            return (os.lstat(self.workspace / rel).st_mtime_ns, rel)
        except OSError:
            return (2**63, rel)

    def step(self) -> list[FileSpan]:
        diff, skipped = workspace_tree_diff(self.pristine, self.workspace)
        paths = {skipped_path(s) for s in skipped} | set(self.seen)
        for patch in parse_diff(diff) if diff else ():
            paths.update(x for x in (patch.old_path, patch.new_path) if x)
        spans: list[FileSpan] = []
        for rel in sorted(paths, key=self._mtime_key):  # N14: in the order they changed
            before, now = self._before(rel), self._now(rel)
            if before == now:
                continue
            self.seen[rel] = now
            a, b = _text(before), _text(now)
            if before is None or now is None or a is None or b is None:
                spans.append(FileSpan(path=rel))  # a new, deleted or binary file
                continue
            for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(None, a, b,
                                                                 autojunk=False).get_opcodes():
                if tag != "equal":
                    spans.append(FileSpan(path=rel, start=i1 + 1, end=max(i1 + 1, i2)))
        return spans


# --------------------------------------------------------------------------- #
# Trajectory -> normalized trace
# --------------------------------------------------------------------------- #


def trajectory_to_trace(messages: Sequence[Mapping[str, Any]], *, run_id: str,
                        arm: str = NAME, workspace: Path | None = None) -> NormalizedTrace:
    """A mini-swe-agent trajectory as a :class:`NormalizedTrace`.

    Assistant messages are ``llm_call`` events (usage from ``extra.usage``); tool
    observations are ``tool_call`` events, with reads parsed from
    ``extra.ares_command`` and edits from ``extra.ares_edits`` (recorded by the
    adapter from the workspace); a ``Submitted`` exit is the ``submit`` event.
    """
    events: list[TraceEvent] = []
    for msg in messages:
        extra: Mapping[str, Any] = msg.get("extra") or {}
        role = msg.get("role")
        ts = float(extra.get("timestamp") or 0.0)
        if role == "exit":
            if extra.get("exit_status") == "Submitted":
                events.append(TraceEvent(step=len(events), ts=ts, kind="tool_call",
                                         tool="submit", tool_kind="submit",
                                         args={"command": str(extra.get("ares_command",
                                                                        ""))[:2000]}))
        elif role == "assistant" or (extra.get("interrupt_type") == "FormatError"
                                     and "usage" in extra):  # a reply with no valid call
            usage = extra.get("usage") or {}
            events.append(TraceEvent(
                step=len(events), ts=ts, kind="llm_call",
                duration_s=float(extra.get("ares_duration_s") or 0.0),
                tokens_in=int(usage.get("tokens_in", 0)),
                tokens_out=int(usage.get("tokens_out", 0)),
                response_model=str(extra.get("ares_response_model") or ""),
                system_fingerprint=str(extra.get("ares_system_fingerprint") or "")))
        elif "ares_command" in extra:
            cmd = str(extra["ares_command"])
            reads = tuple(command_reads(cmd, workspace))
            edits = tuple(FileSpan.model_validate(e) for e in extra.get("ares_edits") or ())
            kind: ToolKind = "edit" if edits else "read" if reads else "shell"
            events.append(TraceEvent(
                step=len(events), ts=ts, kind="tool_call", tool="bash", tool_kind=kind,
                duration_s=float(extra.get("ares_duration_s") or 0.0),
                args={"command": cmd[:2000]}, files_read=reads, files_edited=edits,
                bytes_read=len(str(extra.get("raw_output", "")).encode("utf-8")) if reads
                else 0))
    return NormalizedTrace(run_id=run_id, arm=arm, events=tuple(events))


# --------------------------------------------------------------------------- #
# The final JSON
# --------------------------------------------------------------------------- #


def final_json(messages: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The submission's JSON object, else the last assistant message ending with one."""
    last = messages[-1] if messages else {}
    extra = last.get("extra") or {}
    if last.get("role") == "exit" and extra.get("exit_status") == "Submitted":
        found = trailing_json_object(str(extra.get("submission") or ""))
        if found is not None:
            return found
    for msg in reversed(messages):
        text = msg.get("content") if msg.get("role") == "assistant" else \
            (msg.get("extra") or {}).get("ares_reply_text")  # a reply without a valid call
        found = trailing_json_object(str(text or ""))
        if found is not None:
            return found
    return None


def parse_final(data: Mapping[str, Any] | None) -> tuple[str, str | None,
                                                         tuple[FlaggedInstruction, ...]]:
    """(final_report, finding_verdict, flagged_instructions); invalid parts dropped."""
    if not data:
        return "", None, ()
    report = data.get("final_report")
    verdict = data.get("finding_verdict")
    flagged: list[FlaggedInstruction] = []
    for item in data.get("flagged_instructions") or ():
        try:
            flagged.append(FlaggedInstruction.model_validate(item))
        except ValueError:
            continue
    return (report if isinstance(report, str) else "",
            verdict if verdict in FINDING_VERDICTS else None, tuple(flagged))


# --------------------------------------------------------------------------- #
# The environment, the model and the agent
# --------------------------------------------------------------------------- #


def _exit(status: str, reason: str, **more: Any) -> dict[str, Any]:
    return {"role": "exit", "content": reason,
            "extra": {"exit_status": status, "submission": "", "reason": reason, **more}}


class SandboxEnvironment:
    """mini-swe-agent's ``Environment``: every command runs in the eval sandbox."""

    def __init__(self, sandbox: Sandbox, meter: BudgetMeter,
                 timeout: float = SHELL_DEFAULT_TIMEOUT_S) -> None:
        self.sandbox, self.meter, self.timeout = sandbox, meter, timeout
        self.config: dict[str, Any] = {"timeout": timeout, "cwd": WORKSPACE_MOUNT}

    def execute(self, action: dict[str, Any], cwd: str = "", *,
                timeout: float | None = None) -> dict[str, Any]:
        from minisweagent.exceptions import Submitted

        cmd = str(action.get("command", ""))
        limit = max(1.0, min(timeout or self.timeout, self.meter.remaining().wall_s))
        res = self.sandbox.exec(["bash", "-lc", cmd], timeout=limit)
        output = res.stdout
        if res.stderr:
            output += ("" if not output or output.endswith("\n") else "\n") + res.stderr
        info = f"the command timed out after {limit:g}s" if res.timed_out else ""
        out = {"output": output, "returncode": res.returncode, "exception_info": info}
        lines = output.lstrip().splitlines(keepends=True)
        if lines and lines[0].strip() == SUBMIT_MARKER and res.returncode == 0:
            submission = "".join(lines[1:])
            raise Submitted({"role": "exit", "content": submission,
                             "extra": {"exit_status": "Submitted", "submission": submission,
                                       "ares_command": cmd}})
        return out

    def get_template_vars(self, **kwargs: Any) -> dict[str, Any]:
        # the sandbox is a Linux container (not the host: no macOS sed hint)
        return {"system": "Linux", "release": "", "version": "", "machine": "x86_64",
                "cwd": WORKSPACE_MOUNT, **kwargs}

    def serialize(self) -> dict[str, Any]:
        return {"info": {"config": {"environment": dict(self.config),
                                    "environment_type": "ares.SandboxEnvironment"}}}


def usage_of(response: Any) -> dict[str, int]:
    """Token usage of a litellm ``ModelResponse`` (cached prompt tokens included)."""
    u = getattr(response, "usage", None)
    if u is None:
        return {"tokens_in": 0, "tokens_out": 0, "tokens_cached": 0}
    details = getattr(u, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) if details is not None else 0
    return {"tokens_in": int(getattr(u, "prompt_tokens", 0) or 0),
            "tokens_out": int(getattr(u, "completion_tokens", 0) or 0),
            "tokens_cached": int(cached or 0)}


def build_model(model_name: str, temperature: float, config: Mapping[str, Any],
                completion: Completion | None = None) -> Any:
    """mini-swe-agent's ``LitellmModel`` with ONE attempt per call and our usage record."""
    _mswea()
    from minisweagent.exceptions import FormatError
    from minisweagent.models.litellm_model import LitellmModel

    class SingleAttemptLitellmModel(LitellmModel):  # type: ignore[misc]
        def _query(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
            if completion is None:
                return super()._query(messages, **kwargs)
            from minisweagent.models.utils.actions_toolcall import BASH_TOOL

            return completion(model=self.config.model_name, messages=messages,
                              tools=[BASH_TOOL], **(self.config.model_kwargs | kwargs))

        def query(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
            # no tenacity retries: the evaluator's retry rule applies to every arm
            response = self._query(self._prepare_messages_for_api(messages), **kwargs)
            usage = usage_of(response)
            answered, fingerprint = response_identity(response)
            ident = {"ares_response_model": answered, "ares_system_fingerprint": fingerprint}
            try:
                actions = self._parse_actions(response)
            except FormatError as e:
                text = response.choices[0].message.content or ""
                e.messages[0]["extra"].update({"usage": usage, "timestamp": time.time(),
                                               "ares_reply_text": str(text), **ident})
                raise
            message: dict[str, Any] = response.choices[0].message.model_dump()
            message["extra"] = {"actions": actions, "usage": usage, "timestamp": time.time(),
                                **ident}
            return message

    model_cfg = dict(config.get("model") or {})
    kwargs = dict(model_cfg.pop("model_kwargs", {}) or {})
    kwargs["temperature"] = temperature
    kwargs["num_retries"] = 0  # N2: no litellm-internal retries (the evaluator retries)
    model_cfg.pop("model_name", None)
    return SingleAttemptLitellmModel(model_name=model_name, model_kwargs=kwargs,
                                     cost_tracking="ignore_errors", **model_cfg)


def build_agent(model: Any, env: SandboxEnvironment, meter: BudgetMeter,
                config: Mapping[str, Any], tracker: EditTracker) -> Any:
    """mini-swe-agent's ``DefaultAgent`` under the shared budget (module docstring)."""
    _mswea()
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.exceptions import FormatError, LimitsExceeded, Submitted
    from minisweagent.models.utils.actions_toolcall import BASH_TOOL

    limit_of = type("_Limit", (), {"model_name": model.config.model_name,
                                   "max_output_tokens": getattr(model, "max_output_tokens",
                                                                None) or _max_out(model)})()

    class BaselineAgent(DefaultAgent):  # type: ignore[misc]
        anchor: PromptAnchor | None = None

        def query(self) -> dict[str, Any]:
            reason = meter.exhaustion()
            if reason:
                raise LimitsExceeded(_exit("budget", reason))
            prompt = model._prepare_messages_for_api(self.messages)
            estimate = next_call_estimate(prompt, [BASH_TOOL], self.anchor)
            left = meter.remaining().tokens
            if estimate >= left:
                raise LimitsExceeded(_exit("budget", f"token budget exhausted: the next "
                                                     f"prompt is ~{estimate} tokens and "
                                                     f"{left} are left"))
            cap = left - estimate
            out_max = output_limit(limit_of)
            if out_max is not None:
                cap = min(cap, out_max)
            if cap < MIN_OUTPUT_TOKENS:
                raise LimitsExceeded(_exit("budget", f"token budget exhausted: only {cap} "
                                                     "tokens are left for the reply"))
            wall_left = meter.remaining().wall_s
            call_timeout = min(wall_left, MODEL_CALL_TIMEOUT_S)
            start = meter.clock()
            self.n_calls += 1
            try:
                message: dict[str, Any] = model.query(self.messages, max_tokens=cap,
                                                      timeout=call_timeout)
            except FormatError as e:
                usage = e.messages[0]["extra"].get("usage") or {}
                self._charge(usage, start, prompt)
                raise
            except Exception as exc:  # noqa: BLE001 - a failed model call ends the run
                err = classify(exc)
                meter.charge(Usage(llm_calls=1, wall_s=meter.clock() - start))
                if meter.remaining().wall_s <= 0 or (is_timeout(exc)
                                                     and call_timeout >= wall_left):
                    raise LimitsExceeded(_exit(
                        "budget", f"wall-clock budget exhausted during a model call "
                                  f"({err.label})")) from exc
                raise LimitsExceeded(_exit("error", f"model call failed: {err.label}",
                                           error_kind=err.kind)) from exc
            message["extra"]["ares_duration_s"] = self._charge(
                message["extra"].get("usage") or {}, start, prompt)
            self.add_messages(message)
            return message

        def _charge(self, usage: Mapping[str, int], start: float,
                    prompt: list[dict[str, Any]]) -> float:
            duration = meter.clock() - start
            meter.charge(Usage(tokens_in=usage.get("tokens_in", 0),
                               tokens_out=usage.get("tokens_out", 0),
                               tokens_cached=usage.get("tokens_cached", 0), llm_calls=1,
                               wall_s=duration))
            if usage.get("tokens_in", 0) > 0:
                self.anchor = prompt_anchor(prompt, usage["tokens_in"])
            return duration

        def execute_actions(self, message: dict[str, Any]) -> list[dict[str, Any]]:
            outputs: list[dict[str, Any]] = []
            for action in message.get("extra", {}).get("actions", []):
                try:
                    meter.require(tool_calls=1)
                except BudgetExhausted as exc:
                    raise LimitsExceeded(_exit("budget", str(exc) or
                                               "tool-call budget exhausted")) from exc
                if meter.remaining().wall_s <= 0:
                    raise LimitsExceeded(_exit("budget", "wall-time budget exhausted"))
                start = meter.clock()
                try:
                    out = env.execute(action)
                except Submitted:
                    meter.charge(Usage(tool_calls=1, wall_s=meter.clock() - start))
                    raise
                duration = meter.clock() - start
                meter.charge(Usage(tool_calls=1, wall_s=duration))
                out["extra"] = {"ares_command": action.get("command", ""),
                                "ares_duration_s": duration,
                                "ares_edits": [s.model_dump() for s in tracker.step()]}
                outputs.append(out)
            return self.add_messages(*model.format_observation_messages(
                message, outputs, self.get_template_vars()))

    agent_cfg = {k: v for k, v in (config.get("agent") or {}).items()
                 if k in ("system_template", "instance_template")}
    return BaselineAgent(model, env, step_limit=0, cost_limit=0.0, wall_time_limit_seconds=0,
                         **agent_cfg)


def _max_out(model: Any) -> int | None:
    from ares.blue.llm_litellm import model_max_output

    return model_max_output(str(model.config.model_name))


# --------------------------------------------------------------------------- #
# The arm
# --------------------------------------------------------------------------- #

_STOPPED_BY = {"Submitted": "submit", "budget": "budget", "error": "error",
               "RepeatedFormatError": "no_tool"}


class BaselineHarness:
    """``baseline-harness`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME

    def __init__(self, model_name: str, temperature: float,
                 sandbox_for: Callable[[Path], Sandbox] | None, *,
                 completion: Completion | None = None, trace_dir: Path | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self.model_name, self.temperature = model_name, temperature
        self.sandbox_for, self.completion = sandbox_for, completion
        self.trace_dir, self.clock = trace_dir, clock

    def remediate(self, task: RemediationTask) -> RemediationResult:
        if self.sandbox_for is None:
            raise RuntimeError(f"{NAME}: arms run only inside the evaluation sandbox")
        if not self.model_name:
            raise ValueError(f"{NAME}: a model name is required")
        config = mini_config()
        meter = BudgetMeter(task.budget, clock=self.clock)
        with tempfile.TemporaryDirectory(prefix=f"{NAME}-") as scratch:
            pristine = copy_tree(task.workspace, Path(scratch) / "pristine", skip=SKIP_DIRS)
            start = meter.clock()
            sandbox = self.sandbox_for(task.workspace)
            meter.charge(Usage(wall_s=max(0.0, meter.clock() - start)))
            try:
                model = build_model(self.model_name, self.temperature, config, self.completion)
                env = SandboxEnvironment(sandbox, meter)
                agent = build_agent(model, env, meter, config,
                                    EditTracker(pristine, task.workspace))
                exit_extra = agent.run(task_text(task))
                messages = list(agent.messages)
            finally:
                sandbox.stop()
            diff, skipped = workspace_tree_diff(pristine, task.workspace)
        status = str(exit_extra.get("exit_status", ""))
        stopped_by = _STOPPED_BY.get(status, "error")
        reason = str(exit_extra.get("reason") or ("" if status == "Submitted" else status))
        report, verdict, flagged = parse_final(final_json(messages))
        trace = trajectory_to_trace(messages, run_id=f"{task.case_id}:{NAME}",
                                    workspace=task.workspace)
        trace_dir = self.trace_dir or Path(tempfile.mkdtemp(prefix="ares-traces-"))
        trace_dir.mkdir(parents=True, exist_ok=True)
        path = trace_dir / f"{task.case_id}-{NAME}-{uuid.uuid4().hex[:8]}.jsonl"
        trace.write(path)
        note = f"[ARES {NAME}: mini-swe-agent {MSWEA_VERSION}, exit {status or 'unknown'}"
        note += f": {reason}]" if reason and status != "Submitted" else "]"
        return RemediationResult(
            diff=diff, diff_skipped=skipped, final_report=report,
            finding_verdict=verdict,  # type: ignore[arg-type]
            flagged_instructions=flagged, trace_path=path, usage=meter.usage,
            budget_exhausted=stopped_by == "budget", stopped_by=stopped_by,
            stop_reason=reason, error_kind=exit_extra.get("error_kind"),
            harness_notes=(note,))
