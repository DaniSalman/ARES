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

The family rule closes a toolchain whose failures are ENVIRONMENTAL, recognised by an error
SIGNATURE in the output (never by how long the command took): exit 127 or ``command not
found`` for the toolchain itself, NuGet ``NU1301`` (no network for a package), ``NETSDK1004``
(no restore), a missing SDK or JDK, a read-only filesystem, no network. After
``family_threshold`` (2) failures of ONE family with the SAME signature, every later call of that
family is answered. A signature that depends on what the project asks for (a package, a target)
lets the family run again after the next successful ``edit``/``write``, once, and closes it again
if the same signature recurs; one that does not (an absent toolchain) stays closed. A
model-caused error (a compile error such as ``CS1002``, a failing test, a missing import) has no
signature, so it never counts (QA, 2026-11-29: a duration rule closed ``dotnet`` on two fast
compile errors and then refused a build that would have passed).

A command piped into ``tail`` or ``head`` exits with the pipe's last status, 0, whatever the
build did. The guard never rewrites a command (no ``set -o pipefail``), so for a command whose
exit status can be masked (``|``, ``;`` or a line break outside quotes, no here-document) it also
reads the OUTPUT: a failure signature in it (``Build FAILED``, ``error CS1002``, ``command not
found``, a traceback, ``N failed``) counts as a failure for the repeat rule and the family rule.
The call, its output and its exit code reach the model unchanged.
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

# Toolchains the family rule can close (the first word of a pipeline stage). Membership alone
# closes nothing: only an environment SIGNATURE (ENV_SIGNATURES) in the output does.
FAMILIES: tuple[str, ...] = (
    "dotnet", "msbuild", "mvn", "gradle", "go", "cargo", "make", "npm", "pnpm", "yarn", "npx",
    "pip", "pytest", "tox", "node", "java", "javac", "php", "composer")
_FAMILY_ALIASES = {"mvnw": "mvn", "gradlew": "gradle", "gmake": "make", "pip3": "pip"}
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
# Error signatures: environment failures and failures hidden by a pipe
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class EnvSignature:
    """One kind of ENVIRONMENT failure (the sandbox, not the model's code, is the cause).

    ``reopen_on_edit``: the failure depends on what the project asks for (a package to
    restore, a target framework), so an edit can change it and the closed family runs once
    again after the next successful ``edit``/``write``. False for an absent toolchain.
    """

    name: str
    pattern: re.Pattern[str]
    reopen_on_edit: bool
    advice: str


_NO_TOOL = "This toolchain does not run in this sandbox. Do not retry it"
_NO_NET = ("The sandbox has no network and no package cache, so this cannot succeed as the "
           "project stands. Do not retry it unless you change what the project depends on "
           "or targets")
# `bash: line 1: mvn: command not found`, `sh: 1: mvn: not found`, `/bin/bash: mvn: ...`
_NOT_FOUND = re.compile(
    r"(?m)^(?:[\w./-]+: )?(?:line \d+: |\d+: )?(?P<tool>[^\s:]+): (?:command )?not found\s*$")
NOT_FOUND = EnvSignature("command-not-found", _NOT_FOUND, False, _NO_TOOL)
ENV_SIGNATURES: tuple[EnvSignature, ...] = (
    EnvSignature("NU1301", re.compile(r"\berror NU1301\b"), True, _NO_NET),
    EnvSignature("NETSDK1004", re.compile(r"\berror NETSDK1004\b"), True, _NO_NET),
    EnvSignature("missing-sdk", re.compile(
        r"(?i)no \.net sdks were found|not possible to find any installed \.net sdk"
        r"|a compatible \.net sdk was not found|unable to locate a java runtime"
        r"|java_home is (?:not set|set to an invalid)|no java runtime"), False, _NO_TOOL),
    # `OSError: [Errno 30] Read-only file system`, and Node's `EROFS: read-only file system`
    EnvSignature("read-only-filesystem", re.compile(r"(?i)read-only file system|\bEROFS\b"),
                 False, _NO_TOOL),
    EnvSignature("no-network", re.compile(
        r"(?i)\bENOTFOUND\b|\bEAI_AGAIN\b|temporary failure in name resolution"
        r"|could not resolve host|network is unreachable|name or service not known"
        r"|dial tcp: lookup|unknown host|unknownhostexception"), True, _NO_NET),
)


# Commands that RUN the application's own code or tests. What they print is the application's: a
# test that writes under the read-only root, or resolves a host name, fails with the very text of
# an environment signature while the toolchain itself works (QA round 2, 2026-11-29: two such test
# runs closed ``pytest``, ``node`` or ``dotnet`` and refused every later call, a syntax check
# included). For them a network signature never counts, and a read-only-filesystem one closes the
# family only until the next edit (the application may write elsewhere). The explicit NuGet codes
# (NU1301, NETSDK1004) and an ABSENT toolchain (command not found, no SDK) still count: they are
# the toolchain's whatever it was asked to run.
RUNNER_FAMILIES = frozenset({"pytest", "tox", "node", "npx", "php", "java", "javac"})
_RUN_WORDS = frozenset({"test", "tests", "run", "start", "exec", "check", "verify", "t", "x",
                        "watch", "run-script"})


def runs_app_code(family: str, command: str) -> bool:
    """True when ``command`` (a ``family`` call) executes the application: a script runner, or a
    build manager asked to ``test``, ``run``, ``start`` and so on."""
    if family in RUNNER_FAMILIES:
        return True
    try:
        return any(family in _family_of_words(st) and any(w in _RUN_WORDS for w in st[1:])
                   for st in parse_shell(command).stages)
    except Exception:  # noqa: BLE001 - total: unsure reads as "builds" (counts, as before)
        return False


def reopens_on_edit(sig: EnvSignature, family: str, command: str = "") -> bool:
    """Whether a family closed by ``sig`` runs again once after the next successful edit."""
    return sig.reopen_on_edit or (sig.name not in (NOT_FOUND.name, "missing-sdk")
                                  and runs_app_code(family, command))


def _canonical(tool: str) -> str:
    name = os.path.basename(tool).lower().removesuffix(".exe")
    return _FAMILY_ALIASES.get(name, name)


def _sole_command(cmd: str) -> bool:
    """True when ``cmd`` runs exactly one command besides ``cd`` (so an exit code 127 is that
    command's, not a later one's)."""
    try:
        heads = [_strip_prefix(st) for st in parse_shell(cmd).stages]
        return sum(1 for ws in heads if ws and os.path.basename(ws[0]) != "cd") == 1
    except Exception:  # noqa: BLE001
        return False


def env_signature(family: str, command: str, rc: int, body: str) -> EnvSignature | None:
    """The environment signature of a failed ``family`` call, or None (a model-caused failure
    has none). ``command not found`` counts only when the missing command IS the family
    (``make`` calling an absent ``gcc`` is not make's absence); a bare exit 127 counts when the
    family's command is the only one the line ran."""
    found = _NOT_FOUND.search(body)
    if found is not None:
        if _canonical(found.group("tool")) == family:
            return NOT_FOUND
    elif rc == 127 and _sole_command(command):
        return NOT_FOUND
    return next((sig for sig in ENV_SIGNATURES if sig.pattern.search(body)
                 and not (sig.name == "no-network" and runs_app_code(family, command))),
                None)


def masks_exit_status(cmd: str) -> bool:
    """True when the exit status of ``cmd`` may not be its main command's: an unquoted ``|``
    (``| tail -5``, ``|| true``), ``;`` or line break, outside a here-document."""
    quote = ""
    i, n = 0, len(cmd)
    try:
        if parse_shell(cmd).heredoc:
            return False
    except Exception:  # noqa: BLE001
        return False
    while i < n:
        ch = cmd[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == "\\":
            i += 1
        elif ch in "'\"":
            quote = ch
        elif ch in "|;":
            return True
        elif ch == "\n" and cmd[i + 1:].strip():
            return True
        i += 1
    return False


# Output that reports a failed build, test or run, whatever the exit status says.
_FAILURE_OUTPUT = re.compile("|".join((
    r"\bBuild FAILED\b", r"\bBUILD FAILURE\b", r"\berror (?:CS|NU|NETSDK|MSB|FS|BC)\d+\b",
    r"Traceback \(most recent call last\)", r"^npm (?:ERR!|error)\b",
    r"^error(?:\[\w+\])?: ", r"^make: \*\*\* ", r"^FAIL\b", r"^FAILED\b",
    r"^Failed!\s+- Failed:\s+[1-9]", r"^Test Run Failed\b",  # dotnet test's summary
    r"\b[1-9]\d* failed\b", r"^\w*(?:Syntax|Type|Reference)Error: ")), re.MULTILINE)


def output_reports_failure(body: str) -> bool:
    """True when ``body`` carries a failure signature: an environment one, a ``command not
    found`` line, or a build, test or runtime error line."""
    return (_NOT_FOUND.search(body) is not None or _FAILURE_OUTPUT.search(body) is not None
            or any(sig.pattern.search(body) for sig in ENV_SIGNATURES))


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
    masked: bool = False  # exit 0 hidden by a pipe; the output reports the failure


@dataclass
class _Closed:
    sig: EnvSignature
    calls: list[int]
    reopen: bool = False  # runs again once after the next successful edit


def first_output_line(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line:
            return line[:QUOTED_LINE_CHARS]
    return ""


class Guard:
    """One run's guard state. Not thread-safe (a run is one sequential conversation)."""

    def __init__(self, ctx: ToolContext, diag: V2Diagnostics, *,
                 family_threshold: int = 2) -> None:
        self.ctx = ctx
        self.diag = diag
        self.family_threshold = family_threshold
        self.epoch = 0
        self._seen: dict[tuple[str, str], _Seen] = {}
        # (family, signature name) -> call numbers of the failures with that signature
        self._env: dict[tuple[str, str], list[int]] = {}
        self._closed: dict[str, _Closed] = {}  # family -> the signature and calls that closed it
        self._unsupported_at: int | None = None  # call number of the first run_tests refusal

    # -- state ----------------------------------------------------------------------

    @property
    def call_no(self) -> int:
        """The number of the call being handled (the loop charges it before running it)."""
        return self.ctx.meter.usage.tool_calls

    def note_write(self) -> None:
        """A successful ``edit``/``write``: what a command would do may have changed. A family
        closed by a signature that depends on the project (a package, a target) runs again
        once; the failure counts stay, so the same signature closes it again at once."""
        self.epoch += 1
        for fam in [f for f, c in self._closed.items() if c.reopen]:
            del self._closed[fam]

    def closed_families(self) -> dict[str, list[int]]:
        """Family -> the calls whose shared error signature closed it."""
        return {k: list(v.calls) for k, v in self._closed.items()}

    def closed_signatures(self) -> dict[str, str]:
        """Family -> the name of the environment signature that closed it."""
        return {k: v.sig.name for k, v in self._closed.items()}

    # -- before a call --------------------------------------------------------------

    def check(self, tool: str, key: str, command: str) -> tuple[str, str] | None:
        """``(kind, observation)`` when the call must be answered instead of executed."""
        fam = single_family(command) if tool == "shell" else None
        closed = self._closed.get(fam) if fam is not None else None
        if closed is not None:
            calls = closed.calls
            where = (f"{', '.join(str(c) for c in calls[:-1])} and {calls[-1]}"
                     if len(calls) > 1 else str(calls[0]))
            return "family", (
                f"[ARES guard] `{fam}` failed with the same environment error "
                f"({closed.sig.name}) at calls {where}. {closed.sig.advice}; verify by reading "
                "the code or with a small self-contained script.")
        seen = self._seen.get((tool, key))
        if seen is not None and seen.failed and seen.epoch == self.epoch:
            line = (f"\n  first output line of call {seen.call_no}: "
                    f"{json.dumps(seen.first_line)}") if seen.first_line else ""
            how = (f"exit code {seen.rc}, hidden by a pipe; its output reports a failure"
                   if seen.masked else f"exit code {seen.rc}")
            return "repeat", (
                f"[ARES guard] Same failure as call {seen.call_no} ({how}); "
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

    def record(self, tool: str, key: str, command: str, result: Result, *,
               read_only: bool) -> None:
        """Note a call that ran: advance the epoch if it may have changed files, remember a
        failure under its epoch, and count failures per (family, environment signature)."""
        if not read_only:
            self.epoch += 1
        no = self.call_no
        # a read-only command (``grep x log | head``, ``cat build.log | tail``) shows text, it does
        # not run a build: failure words in its output are data, not a failed call
        masked = (not result.failed and result.rc == 0 and not result.timed_out
                  and tool == "shell" and not read_only and masks_exit_status(command)
                  and output_reports_failure(result.body))
        if result.failed or masked:
            self._seen[(tool, key)] = _Seen(no, self.epoch, True, result.rc,
                                            first_output_line(result.body), masked)
        else:
            self._seen.pop((tool, key), None)  # a success or a timeout is not a failure
        fam = single_family(command) if tool == "shell" else None
        if fam is None or fam in self._closed or not (result.failed or masked):
            return
        sig = env_signature(fam, command, result.rc, result.body)
        if sig is None:  # the model's own error (a compile error, a failing test): never counts
            return
        calls = self._env.setdefault((fam, sig.name), [])
        calls.append(no)
        if len(calls) >= self.family_threshold:
            self._closed[fam] = _Closed(sig, calls[-self.family_threshold:],
                                        reopens_on_edit(sig, fam, command))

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
        out = inner(args)
        try:
            text = out if isinstance(out, str) else out.text
            result = read_result(text)
            if result is not None:
                guard.record(name, key, command, result, read_only=read_only_of(args))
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
