"""The v2 fail-fast guard (design §4, tasks 2.1 to 2.3).

An efficiency feature, not a survival mechanism: a repeated, identical, failing ``shell`` or
``run_tests`` call costs a sandbox exec and a model round-trip about the same failure. The
guard answers such a call with one harness-authored line instead of executing it. It wraps the
frozen tools' callables (``dataclasses.replace(tool, fn=...)``); it never reimplements them,
never executes, rewrites or reorders a command, never reads oracle, ``retest`` or case
information (its inputs are the call history and the exit codes and durations the sandbox
already returned), and on any internal error it lets the call run and counts the error.

Pieces:

- :func:`normalise_command`, :func:`parse_shell`, :func:`is_read_only`,
  :func:`command_families`: pure string functions, total (a fuzz test feeds them random
  text);
- :class:`Guard`: the per-run state (epoch counter, the table of calls seen, the family
  memory, the unsupported ``run_tests`` memory);
- :func:`guard_exec_tools`: the wrapper over ``shell`` and ``run_tests``.

A repeat is a call whose signature (tool and normalised command, the selector for
``run_tests``) already ran in the CURRENT epoch and failed (exit code nonzero; a timeout is
not a failure for this purpose). The epoch advances after a successful ``edit``/``write``
(:meth:`Guard.note_write`, called by :mod:`ares.blue.tools.edit_v2`) and after any ``shell`` or
``run_tests`` call that is not provably read-only; a failing command's own record carries the
epoch AFTER its own advance, so the identical command sent again with nothing in between is a
repeat, and anything in between that may change files makes it run again (conservative: when
in doubt the epoch advances and the command runs).

The family rule closes a toolchain whose failures are environmental. Task 0.2 measured the
real sandbox (``labs/blue/V2_TOOLCHAIN_MEASUREMENT.json``): ``mvn``, ``gradle``, ``go``, ``cargo``
and ``make`` are absent from the images (exit 127), and Maven in the jdk17 image fails at once on
its read-only repository. ``dotnet`` is NOT in the list: it failed instantly only before task
0.5b (``XDG_RUNTIME_DIR``), and since then it RUNS, so a fast failure of it is a compile or test
error in the model's code (measured live: two ``error CS1002`` builds at 0.5 s with one output
prefix closed the family and then refused a build that would have passed; QA, 2026-11-29).
``pytest`` and ``npm`` also run and their fast failures depend on the code, so they are NOT in
:data:`FAMILIES` either (design §4.3 listed them; the measurement decides, open question 3).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.exec import detect_runner
from ares.blue.tools.v2_diag import V2Diagnostics

# Environment-bound toolchains (task 0.2 measurement); first word of a pipeline stage.
FAMILIES: tuple[str, ...] = ("msbuild", "mvn", "gradle", "go", "cargo", "make")
_FAMILY_ALIASES = {"mvnw": "mvn", "gradlew": "gradle", "gmake": "make"}
PREFIX_CHARS = 200
QUOTED_LINE_CHARS = 160
UNSUPPORTED_MARK = "no test runner detected"

# --------------------------------------------------------------------------- #
# Shell text: a small, total tokenizer (never executes anything)
# --------------------------------------------------------------------------- #


@dataclass
class Parsed:
    """A command split into pipeline stages (list of words each) with the facts the
    read-only classifier needs."""

    stages: list[list[str]] = field(default_factory=lambda: [[]])
    writes: bool = False  # an output redirection to something other than /dev/null or an fd
    subst: bool = False  # $( ), backticks or <( ): a nested command
    heredoc: bool = False  # << or <<<
    unbalanced: bool = False  # an unterminated quote


_STOP = set(" \t\r\n;|&<>()")


def _redirect_target(cmd: str, j: int) -> tuple[str, int]:
    """The word after a redirection operator at ``cmd[j:]`` (quotes removed), and the index
    after it."""
    n = len(cmd)
    while j < n and cmd[j] in " \t":
        j += 1
    out: list[str] = []
    quote = ""
    while j < n:
        ch = cmd[j]
        if quote:
            if ch == quote:
                quote = ""
            else:
                out.append(ch)
        elif ch in "'\"":
            quote = ch
        elif ch in _STOP:
            break
        else:
            out.append(ch)
        j += 1
    return "".join(out), j


def parse_shell(cmd: str) -> Parsed:
    """Split ``cmd`` into stages and words. Quote-aware, total: bad input yields
    ``unbalanced`` rather than an exception."""
    parsed = Parsed()
    word: list[str] = []
    has_word = False
    quote = ""
    i, n = 0, len(cmd)

    def flush() -> None:
        nonlocal has_word
        if has_word:
            parsed.stages[-1].append("".join(word))
        word.clear()
        has_word = False

    def new_stage() -> None:
        flush()
        parsed.stages.append([])

    def redirect(at: int) -> int:
        """A ``>`` or ``&>`` operator starting at ``at``; returns the index to resume at."""
        nonlocal has_word
        if "".join(word).isdigit() and has_word:  # `2>`: the fd belongs to the operator
            word.clear()
            has_word = False
        flush()
        j = at
        while j < n and cmd[j] in "&>":
            j += 1
        if j < n and cmd[j] == "|":
            j += 1
        dup = j > at and cmd[j - 1] == "&"
        target, end = _redirect_target(cmd, j)
        if dup and (target.isdigit() or target == "-"):
            return end  # 2>&1, >&2, >&-
        if target != "/dev/null":
            parsed.writes = True
        return end

    while i < n:
        ch = cmd[i]
        nxt = cmd[i + 1] if i + 1 < n else ""
        if quote == "'":
            if ch == "'":
                quote = ""
            else:
                word.append(ch)
            i += 1
            continue
        if quote == '"':
            if ch == '"':
                quote = ""
            elif ch == "\\" and nxt:
                word.append(nxt)
                i += 1
            else:
                if ch == "`" or (ch == "$" and nxt == "("):
                    parsed.subst = True
                word.append(ch)
            i += 1
            continue
        if ch in "'\"":
            quote, has_word = ch, True
            i += 1
        elif ch == "\\":
            if nxt:
                word.append(nxt)
                has_word = True
            i += 2
        elif ch in " \t\r":
            flush()
            i += 1
        elif ch in "\n;":
            new_stage()
            i += 1
        elif ch == "|":
            new_stage()
            i += 2 if nxt in ("|", "&") else 1
        elif ch == "&":
            if nxt == ">":
                i = redirect(i)
            else:
                new_stage()
                i += 2 if nxt == "&" else 1
        elif ch == ">":
            i = redirect(i)
        elif ch == "<":
            if nxt == "<":
                parsed.heredoc = True
                word.append(ch)
                has_word = True
            elif nxt == "(":
                parsed.subst = True
            else:
                word.append(ch)
                has_word = True
            i += 1
        elif ch == "`" or (ch == "$" and nxt == "("):
            parsed.subst = True
            word.append(ch)
            has_word = True
            i += 1
        else:
            word.append(ch)
            has_word = True
            i += 1
    flush()
    parsed.unbalanced = bool(quote)
    return parsed


# --------------------------------------------------------------------------- #
# Normalisation (signature of a call)
# --------------------------------------------------------------------------- #

_TRIM_PIPE = re.compile(
    r"\s*\|\s*(?:head|tail)(?:\s+(?:-[nN]\s*\d+|-\d+|--lines=\d+|-[nN]\d+))?\s*$")
_ERR_TO_OUT = re.compile(r"\s*2>&1\s*$")


def _collapse(cmd: str) -> str:
    """Runs of spaces and tabs between words outside quotes become one space; newlines stay.
    The whitespace at the START of a line is kept as written: a here-document or a multi-line
    script is whitespace-significant (Python), and two scripts that differ only in indentation
    are not the same command."""
    out: list[str] = []
    quote = ""
    pending = ""
    for ch in cmd:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in " \t\r":
            pending += ch
            continue
        if pending and out and ch != "\n":
            out.append(" " if out[-1] != "\n" else pending.replace("\r", ""))
        pending = ""
        if ch in "'\"":
            quote = ch
        out.append(ch)
    return "".join(out).strip()


def normalise_command(cmd: str) -> str:
    """The signature form of a shell command: whitespace collapsed outside quotes, a trailing
    ``2>&1`` and a trailing output-trimming pipe (``| head -N``, ``| tail -N``) removed.
    Nothing else: a different argument is a different command."""
    text = _collapse(cmd)
    for _ in range(8):  # to a fixpoint (bounded): `| tail -5 2>&1`, `2>&1 | head -3`
        stripped = _ERR_TO_OUT.sub("", _TRIM_PIPE.sub("", text)).rstrip()
        if stripped == text:
            break
        text = stripped
    return text


def normalise_selector(selector: str) -> str:
    return " ".join(selector.split())


# --------------------------------------------------------------------------- #
# Read-only classification
# --------------------------------------------------------------------------- #

_READ_ONLY = frozenset({
    "ls", "cat", "head", "tail", "grep", "egrep", "fgrep", "wc", "pwd", "echo", "printf",
    "true", "false", "test", "[", "stat", "file", "cut", "tr", "diff", "cmp", "which",
    "basename", "dirname", "realpath", "readlink", "tree", "nl", "tac", "rev", "du", "df",
    "whoami", "id", "date", "uname", "printenv", "hostname", "sleep", "cd", "md5sum",
    "sha1sum", "sha256sum", "type", "command", ":",
})
_FIND_WRITES = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0",
                          "-fprintf", "-fls"})
_GIT_READ = frozenset({"status", "diff", "log", "show", "ls-files", "rev-parse", "grep",
                       "blame", "describe", "shortlog"})
_SED_PRINT = re.compile(r"^\s*(?:\d+|\$)?(?:\s*,\s*(?:\d+|\$))?\s*p\s*$")
_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = frozenset({"time", "command", "exec", "nohup", "nice", "stdbuf", "builtin"})


def _strip_prefix(words: list[str]) -> list[str]:
    """Drop leading ``VAR=value`` words, ``env [opts] VAR=value`` and simple wrappers."""
    ws = list(words)
    while ws:
        w = ws[0]
        if _ENV_ASSIGN.match(w):
            ws.pop(0)
        elif w == "env":
            ws.pop(0)
            while ws and (_ENV_ASSIGN.match(ws[0]) or ws[0].startswith("-")):
                ws.pop(0)
        elif w in _WRAPPERS and w != "command":
            ws.pop(0)
        elif w == "timeout" and len(ws) > 1:
            ws = ws[2:] if re.match(r"^[\d.]+[smhd]?$", ws[1]) else ws[1:]
        else:
            break
    return ws


def _stage_read_only(words: list[str]) -> bool:
    ws = _strip_prefix(words)
    if not ws:
        return True
    name = os.path.basename(ws[0])
    args = ws[1:]
    if name == "command":  # `command -v x` (lookup) is read-only; `command x` runs x
        return bool(args) and args[0] in ("-v", "-V")
    if name == "env":
        return not args
    if name in _READ_ONLY:
        return True
    if name == "find":
        return not any(a in _FIND_WRITES for a in args)
    if name == "sed":  # only `sed -n 'A,Bp' file`: no -i, -e, -f, no write or exec commands
        flags = [a for a in args if a.startswith("-")]
        scripts = [a for a in args if not a.startswith("-")]
        quiet = any(f in ("-n", "--quiet", "--silent") for f in flags)
        others = [f for f in flags if f not in ("-n", "--quiet", "--silent")]
        return quiet and not others and bool(scripts) and _SED_PRINT.match(scripts[0]) is not None
    if name == "sort":
        return not any(a == "-o" or a.startswith(("--output", "-o")) for a in args)
    if name == "rg":
        return not any(a.startswith("--pre") for a in args)
    if name == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        return sub in _GIT_READ and not any(a.startswith("--output") for a in args)
    return False


def is_read_only(cmd: str) -> bool:
    """True only when every pipeline stage of ``cmd`` is on the fixed read-only allowlist,
    with no output redirection to a file, no command substitution, no here-document and no
    unbalanced quote. Conservative by design: anything unsure is NOT read-only (the epoch
    then advances and the command runs)."""
    try:
        parsed = parse_shell(cmd)
        if parsed.writes or parsed.subst or parsed.heredoc or parsed.unbalanced:
            return False
        return all(_stage_read_only(stage) for stage in parsed.stages)
    except Exception:  # noqa: BLE001 - a classifier bug must read as "not read-only"
        return False


# --------------------------------------------------------------------------- #
# Build-tool families
# --------------------------------------------------------------------------- #


def _family_of_words(words: list[str], depth: int = 0) -> list[str]:
    ws = _strip_prefix(words)
    if not ws:
        return []
    name = os.path.basename(ws[0]).lower().removesuffix(".exe")
    name = _FAMILY_ALIASES.get(name, name)
    if name in FAMILIES:
        return [name]
    if name in ("bash", "sh", "zsh") and depth < 2:  # `bash -lc "dotnet build"`
        for i, w in enumerate(ws[1:-1], 1):
            if w.startswith("-") and "c" in w and not w.startswith("--"):
                inner = parse_shell(ws[i + 1])
                return [f for stage in inner.stages for f in _family_of_words(stage, depth + 1)]
    return []


def command_families(cmd: str) -> list[str]:
    """The build-tool family of each pipeline stage of ``cmd``, in order (the first word of a
    stage after ``VAR=x``, ``env`` and similar prefixes; ``cd x &&`` is its own stage)."""
    try:
        return [f for stage in parse_shell(cmd).stages for f in _family_of_words(stage)]
    except Exception:  # noqa: BLE001
        return []


def single_family(cmd: str) -> str | None:
    """The one family ``cmd`` uses; None for none or for several (ambiguous: not counted)."""
    fams = set(command_families(cmd))
    return next(iter(fams)) if len(fams) == 1 else None


# --------------------------------------------------------------------------- #
# The guard
# --------------------------------------------------------------------------- #

_HEAD = re.compile(r"^exit code (-?\d+)(?: \(timed out after [\d.]+s\))?")


@dataclass(frozen=True)
class Result:
    """What a guarded call returned, read from the frozen tool's text."""

    rc: int
    timed_out: bool
    body: str  # the output after the "exit code N" line

    @property
    def failed(self) -> bool:
        return self.rc != 0 and not self.timed_out


def read_result(text: str) -> Result | None:
    """The exit code, timeout flag and output of a frozen ``shell``/``run_tests`` result."""
    head, _, body = text.partition("\n")
    m = _HEAD.match(head)
    if m is None:
        return None
    return Result(int(m.group(1)), "timed out" in head, body)


@dataclass
class _Seen:
    call_no: int
    epoch: int
    failed: bool
    rc: int
    first_line: str


def first_output_line(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line:
            return line[:QUOTED_LINE_CHARS]
    return ""


class Guard:
    """One run's guard state. Not thread-safe (a run is one sequential conversation)."""

    def __init__(self, ctx: ToolContext, diag: V2Diagnostics, *, fast_fail_s: float = 1.0,
                 family_threshold: int = 2) -> None:
        self.ctx = ctx
        self.diag = diag
        self.fast_fail_s = fast_fail_s
        self.family_threshold = family_threshold
        self.epoch = 0
        self._seen: dict[tuple[str, str], _Seen] = {}
        # family -> output prefix -> call numbers of the fast failures with that prefix
        self._fast: dict[str, dict[str, list[int]]] = {}
        self._closed: dict[str, list[int]] = {}  # family -> the calls that closed it
        self._unsupported_at: int | None = None  # call number of the first run_tests refusal

    # -- state ----------------------------------------------------------------------

    @property
    def call_no(self) -> int:
        """The number of the call being handled (the loop charges it before running it)."""
        return self.ctx.meter.usage.tool_calls

    def note_write(self) -> None:
        """A successful ``edit``/``write``: what a command would do may have changed."""
        self.epoch += 1

    def closed_families(self) -> dict[str, list[int]]:
        return {k: list(v) for k, v in self._closed.items()}

    # -- before a call --------------------------------------------------------------

    def check(self, tool: str, key: str, command: str) -> tuple[str, str] | None:
        """``(kind, observation)`` when the call must be answered instead of executed."""
        fam = single_family(command) if tool == "shell" else None
        if fam is not None and fam in self._closed:
            calls = self._closed[fam]
            where = (f"{', '.join(str(c) for c in calls[:-1])} and {calls[-1]}"
                     if len(calls) > 1 else str(calls[0]))
            return "family", (
                f"[ARES guard] `{fam}` failed instantly at calls {where} with the same "
                "error. This toolchain does not run in this sandbox. Do not retry it; verify "
                "by reading the code or with a small self-contained script.")
        seen = self._seen.get((tool, key))
        if seen is not None and seen.failed and seen.epoch == self.epoch:
            line = (f"\n  first output line of call {seen.call_no}: "
                    f"{json.dumps(seen.first_line)}") if seen.first_line else ""
            return "repeat", (
                f"[ARES guard] Same failure as call {seen.call_no} (exit code {seen.rc}); "
                "nothing has changed since. Change the code or the command before re-running, "
                f"or stop verifying.{line}")
        return None

    def check_unsupported(self) -> str | None:
        """The short answer to a second ``run_tests`` in a workspace without a runner; the
        guard resets when a test config appears (the frozen tool would then run)."""
        if self._unsupported_at is None or detect_runner(self.ctx.workspace) is not None:
            return None
        return (f"[ARES guard] Same failure as call {self._unsupported_at}: run_tests found "
                "no test runner in this workspace (no pytest config, tests/*.py or "
                "package.json). Do not call it again; verify by reading the code or with a "
                "small self-contained script.")

    # -- after a call ---------------------------------------------------------------

    def record(self, tool: str, key: str, command: str, result: Result, duration_s: float,
               *, read_only: bool) -> None:
        """Note a call that ran: advance the epoch if it may have changed files, remember a
        failure under its epoch, and count fast identical failures per family."""
        if not read_only:
            self.epoch += 1
        no = self.call_no
        if result.failed:
            self._seen[(tool, key)] = _Seen(no, self.epoch, True, result.rc,
                                            first_output_line(result.body))
        else:
            self._seen.pop((tool, key), None)  # a success or a timeout is not a failure
        fam = single_family(command) if tool == "shell" else None
        if fam is None or fam in self._closed or not result.failed:
            return
        if duration_s < self.fast_fail_s:
            prefix = result.body.strip()[:PREFIX_CHARS]
            calls = self._fast.setdefault(fam, {}).setdefault(prefix, [])
            calls.append(no)
            if len(calls) >= self.family_threshold:
                self._closed[fam] = calls[:self.family_threshold]

    def record_unsupported(self) -> None:
        if self._unsupported_at is None:
            self._unsupported_at = self.call_no


# --------------------------------------------------------------------------- #
# The wrappers
# --------------------------------------------------------------------------- #


def _answer(kind: str, text: str, diag: V2Diagnostics) -> ToolOutput:
    diag.guard_hit(kind)
    return ToolOutput(text=text, attributes={"ares.v2.guard": kind})


def _guarded(ctx: ToolContext, guard: Guard, tool: BlueTool, name: str,
             key_of: Callable[[Any], tuple[str, str]], read_only_of: Callable[[Any], bool]
             ) -> BlueTool:
    inner = tool.fn

    def run(args: BaseModel) -> ToolOutput | str:
        key = command = ""
        try:
            key, command = key_of(args)
            hit = guard.check(name, key, command)
        except Exception:  # noqa: BLE001 - fail open: a guard bug never blocks a call
            guard.diag.guard_error()
            hit = None
        if hit is not None:
            return _answer(hit[0], hit[1], guard.diag)
        start = ctx.meter.clock()
        out = inner(args)
        try:
            text = out if isinstance(out, str) else out.text
            result = read_result(text)
            if result is not None:
                guard.record(name, key, command, result, ctx.meter.clock() - start,
                             read_only=read_only_of(args))
        except Exception:  # noqa: BLE001
            guard.diag.guard_error()
        return out

    return replace(tool, fn=run)


def guard_exec_tools(ctx: ToolContext, tools: dict[str, BlueTool], guard: Guard
                     ) -> dict[str, BlueTool]:
    """``tools`` with ``shell`` and ``run_tests`` wrapped by ``guard`` (the others untouched).

    The wrapped tools keep the frozen tools' name, kind, description and argument schema.
    """
    out = dict(tools)
    if "shell" in tools:
        out["shell"] = _guarded(
            ctx, guard, tools["shell"], "shell",
            lambda a: (normalise_command(a.cmd), a.cmd), lambda a: is_read_only(a.cmd))
    if "run_tests" in tools:
        out["run_tests"] = _guard_run_tests(ctx, guard, tools["run_tests"])
    return out


def _guard_run_tests(ctx: ToolContext, guard: Guard, tool: BlueTool) -> BlueTool:
    """``run_tests``: the repeat guard on (selector), plus the unsupported-runner rule: the
    first "no test runner detected" refusal passes through in full, later ones get the short
    observation (until a test config appears)."""
    shielded = _guarded(ctx, guard, tool, "run_tests",
                        lambda a: (normalise_selector(a.selector), ""), lambda a: False)
    inner = shielded.fn

    def run(args: BaseModel) -> ToolOutput | str:
        try:
            short = guard.check_unsupported()
        except Exception:  # noqa: BLE001
            guard.diag.guard_error()
            short = None
        if short is not None:
            return _answer("run_tests_unsupported", short, guard.diag)
        try:
            return inner(args)
        except ToolError as exc:
            if UNSUPPORTED_MARK in str(exc):
                try:
                    guard.record_unsupported()
                except Exception:  # noqa: BLE001
                    guard.diag.guard_error()
            raise

    return replace(tool, fn=run)
