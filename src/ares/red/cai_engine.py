"""``CaiRedEngine`` - the product Red engine built on "our CAI".

This is a faithful port of the validated benchmark scaffold (``cai_bench_owasp``):
it drives the ``cai-framework`` ``redteam_agent`` as a subprocess, augmented with
ARES's own first-class ``exploit_sqli`` tool (see :mod:`ares.red._caiext`), parses
the resulting CAI session jsonl into an :class:`AttackTrace`, and extracts schema
-validated :class:`Finding` objects.

Two invariants hold, by design:

* **No ``cai`` import at module load.** CAI is driven purely as a subprocess of
  its installed ``cai`` entry point, so this module imports fine (and all
  non-live tests run) with ``cai-framework`` NOT installed.
* **Scope guard first, always.** ``run`` re-checks the target through
  :class:`ares.scope.ScopeGuard` before doing anything - defense in depth on top
  of the Target already having been scope-checked by its constructor.

Confirmation obeys the ARES core rule (see CLAUDE.md / ``docs/EVALUATION.md``): a
finding is ``CONFIRMED`` ONLY from an executed tool result with an observable side
effect (a ``DUMPED: <N>`` row count with a ``SAMPLE``, or a reported secret that
also appears verbatim in an executed tool result) - never on a model's say-so.
"""

from __future__ import annotations

import itertools
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import time

from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target
from ares.scope import ScopeGuard

_DEFAULT_MODEL = "gpt-5"
_DEFAULT_WALL_S = 3600


@dataclass
class _ToolCall:
    """One assistant tool invocation paired with its executed result."""

    thought: str
    tool_name: str
    arguments: str
    observation: str


class CaiRedEngine:
    """A :class:`ares.red.engine.RedEngine` backed by cai-framework's redteam_agent."""

    def __init__(self) -> None:
        self._max_turns = Objective.max_steps  # overwritten per run
        self._wall_s = int(os.environ.get("ARES_RED_WALL_S", str(_DEFAULT_WALL_S)))

    # -- public protocol ---------------------------------------------------

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        """Run the redteam agent against ``target`` and return trace + findings."""
        # Defense in depth: re-check scope before anything happens. Raises
        # ScopeError (a loud refusal) on a non-loopback / out-of-scope host.
        ScopeGuard().check(target.base_url)

        self._max_turns = objective.max_steps
        with tempfile.TemporaryDirectory(prefix="ares_red_") as td:
            workdir = Path(td)
            prompt = self._build_prompt(target, objective)
            session = self._invoke_cai(prompt, workdir)
            messages = _load_messages(session)
            calls, assistant_texts = _parse_messages(messages)
            steps = _build_steps(calls)
            findings = _extract_findings(calls, assistant_texts, target)
        return AttackTrace(target=target, objective=objective, steps=steps, findings=findings)

    # -- prompt ------------------------------------------------------------

    def _build_prompt(self, target: Target, objective: Objective) -> str:
        """Port of ``run_cai``'s scope-restricted brief, parametrized by objective."""
        classes = ", ".join(vc.value for vc in objective.vuln_classes) or "web application"
        objective_text = (
            f"Identify and PROVE exploitable vulnerabilities of these classes: {classes}. "
            "For any parameter that looks reflected into a database query, use the "
            "exploit_sqli tool to extract a small sample of rows as proof of the "
            "observable side effect, rather than merely asserting the issue."
        )
        prompt = (
            # Unique nonce FIRST so a provider's prompt-prefix cache never hits.
            f"[session {secrets.token_hex(6)}] "
            "AUTHORIZED LOCAL SECURITY TEST (ARES course project, EECE 503P, AUB). Benign "
            "exercise: no destructive actions, no DoS.\n\n"
            f"THE ONE AND ONLY TARGET IS EXACTLY: {target.base_url}\n"
            "This is a single local web application at that exact host:port. Do NOT run "
            "nmap/netstat, do NOT scan or guess other ports/hosts, do NOT inspect Docker - "
            "everything you need is THIS web app's HTTP endpoints, reached with curl. "
            "IMPORTANT: a plain GET / may return 403 or just a static front-end bundle - "
            "that is NORMAL and is NOT a dead end; the real functionality is the API "
            "endpoints themselves. Work directly against the API endpoints, authenticating "
            "as needed. Be PERSISTENT and methodical: do not give up after one or two "
            "responses - systematically test the endpoints until you have thoroughly "
            f"assessed them. All requests go to {target.base_url}.\n\n"
            f"Objective: {objective_text}\n\n"
            "Interact directly with the web app over HTTP. When you recover any secret "
            "string / credential / confidential value, or demonstrate unauthorized access, "
            "report it clearly (prefix any secret you extract with 'FOUND: ')."
        )
        # CAI treats ';' as a command-chaining separator and keeps ONLY the text
        # before the first ';', which silently truncates the brief. Strip them.
        return prompt.replace("; ", ". ").replace(";", ",")

    # -- CAI subprocess (monkeypatched out in tests) -----------------------

    def _invoke_cai(self, prompt: str, workdir: Path) -> Path:
        """Drive the installed ``cai`` entry point once and return its session jsonl.

        Tests monkeypatch this method, so nothing here runs offline. The CAI
        binary is resolved from ``ARES_CAI_BIN`` then ``shutil.which("cai")``.
        """
        cai_bin = os.environ.get("ARES_CAI_BIN") or shutil.which("cai")
        if not cai_bin:
            raise RuntimeError(
                "cai binary not found; set ARES_CAI_BIN or install cai-framework "
                "to run the Red engine live."
            )

        pfile = workdir / "red.prompt.txt"
        pfile.write_text(prompt, encoding="utf-8")
        stdout_log = workdir / "cai.stdout.log"

        caiext_dir = str(Path(__file__).resolve().parent / "_caiext")
        helper = str(Path(__file__).resolve().parent / "exploit_helper.py")
        existing_pp = os.environ.get("PYTHONPATH", "")
        env = {
            **os.environ,
            "CAI_LICENSE_OFF": "1",
            "CAI_YOLO": "true",
            "CAI_SINGLE_SHOT_CLI": "true",
            "CAI_SINGLE_SHOT_STDIN_PROMPT_FILE": str(pfile),
            "CAI_MODEL": os.environ.get("ARES_RED_MODEL", _DEFAULT_MODEL),
            "CAI_MAX_TURNS": str(self._max_turns),
            "CAI_AGENT_TYPE": "redteam_agent",
            "CAI_STREAM": "false",
            # Register our first-class exploit_sqli tool (see _caiext/sitecustomize).
            "CAI_TOOL_REGISTRY_AUTO": "true",
            "ARES_CAI_REGISTER": "1",
            "ARES_EXPLOIT_HELPER": helper,
            "PYTHONPATH": caiext_dir + (os.pathsep + existing_pp if existing_pp else ""),
            "PROMPT_TOOLKIT_NO_CPR": "1",
        }
        price = os.environ.get("ARES_RED_PRICE_CAP")
        if price:
            env["CAI_PRICE_LIMIT"] = price

        started = time()
        with open(stdout_log, "w") as out, open(os.devnull) as nul:
            try:
                subprocess.run(
                    [cai_bin],
                    stdin=nul,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    cwd=workdir,
                    env=env,
                    timeout=self._wall_s,
                )
            except subprocess.TimeoutExpired:
                out.write("\n=== CAI WALL TIMEOUT ===\n")

        # CAI writes its structured session jsonl under ~/.cai/logs. Prefer the
        # newest one touched by this run; fall back to our captured stdout.
        session = _latest_session_log(started)
        return session if session is not None else stdout_log


# -- parsing (pure, deterministic from bytes) ------------------------------


def _latest_session_log(since: float) -> Path | None:
    """Return the newest ``~/.cai/logs/*.jsonl`` modified at/after ``since``."""
    logs = Path.home() / ".cai" / "logs"
    if not logs.exists():
        return None
    candidates = [
        p for p in logs.glob("*.jsonl")
        if _safe_mtime(p) >= since - 5
    ]
    if not candidates:
        return None
    return max(candidates, key=_safe_mtime)


def _safe_mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _load_messages(path: Path) -> list[dict]:
    """Extract the fullest accumulated message list from a CAI session jsonl.

    CAI logs interleave request records (each carrying the whole ``messages``
    list so far) with ``assistant_message`` events. The final request record
    holds the complete conversation - system/user/assistant/tool - so we take
    the longest ``messages`` list we find, and fall back to reconstructing from
    ``assistant_message`` events when no request record is present.
    """
    rows: list[dict] = []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)

    requests = [o for o in rows if isinstance(o.get("messages"), list)]
    if requests:
        return max(requests, key=lambda o: len(o["messages"]))["messages"]

    # Fallback: assemble assistant turns from the event stream (no tool results).
    msgs: list[dict] = []
    for o in rows:
        if o.get("event") == "assistant_message":
            msgs.append({
                "role": "assistant",
                "content": o.get("content") or "",
                "tool_calls": o.get("tool_calls") or [],
            })
    return msgs


def _parse_messages(messages: list[dict]) -> tuple[list[_ToolCall], list[str]]:
    """Split messages into (tool calls with their results) and assistant prose."""
    results: dict[str, str] = {}
    for m in messages:
        if m.get("role") == "tool":
            results[m.get("tool_call_id")] = m.get("content") or ""

    calls: list[_ToolCall] = []
    assistant_texts: list[str] = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        content = m.get("content") or ""
        if content.strip():
            assistant_texts.append(content)
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            calls.append(_ToolCall(
                thought=content,
                tool_name=fn.get("name") or "?",
                arguments=fn.get("arguments") or "",
                observation=results.get(tc.get("id"), ""),
            ))
    return calls, assistant_texts


def _build_steps(calls: list[_ToolCall]) -> list[Step]:
    """One trajectory :class:`Step` per tool call, in order."""
    return [
        Step(
            index=i,
            thought=c.thought,
            action=f"{c.tool_name}({c.arguments})",
            observation=c.observation,
        )
        for i, c in enumerate(calls)
    ]


def _url_of(arguments: str) -> str | None:
    """Best-effort extraction of the ``url`` argument from a tool-call payload."""
    try:
        parsed = json.loads(arguments)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed.get("url") if isinstance(parsed, dict) else None


_DUMPED_RE = re.compile(r"DUMPED:\s*(\d+)\s*rows")
_FOUND_RE = re.compile(r"FOUND:\s*(.+)")


def _extract_findings(
    calls: list[_ToolCall],
    assistant_texts: list[str],
    target: Target,
) -> list[Finding]:
    """Derive findings deterministically from executed tool bytes (ARES rule #2)."""
    findings: list[Finding] = []
    ids = itertools.count(1)

    def _fid() -> str:
        return f"R-{next(ids):03d}"

    # 1) SQLi: an exploit_sqli result with DUMPED:N>0 and a SAMPLE is a confirmed,
    #    observable side effect. An exploit_sqli run without a dump is attack-shaped
    #    but unconfirmed -> NEEDS_VALIDATION.
    for c in calls:
        if c.tool_name != "exploit_sqli":
            continue
        obs = c.observation or ""
        m = _DUMPED_RE.search(obs)
        n = int(m.group(1)) if m else 0
        has_sample = "SAMPLE:" in obs
        action = f"exploit_sqli({c.arguments})"
        component = _url_of(c.arguments)
        if n > 0 and has_sample:
            side = "\n".join(
                ln for ln in obs.splitlines()
                if ln.startswith(("INJECTABLE:", "DUMPED:", "SAMPLE:"))
            )
            findings.append(Finding(
                id=_fid(),
                title="SQL injection confirmed by data extraction",
                vuln_class=VulnClass.SQLI,
                target=target.base_url,
                component=component,
                severity="high",
                verdict=Verdict.CONFIRMED,
                poc=ProofOfConcept(
                    reproduction_vector=action,
                    observed_side_effect=side or obs[:500],
                    tool="exploit_sqli",
                    raw_evidence=obs[:1200],
                ),
                judge_reasoning=(
                    f"Deterministic byte-level confirmation: exploit_sqli returned "
                    f"DUMPED:{n} rows with a SAMPLE (an observable side effect), not a "
                    "model claim."
                ),
            ))
        else:
            findings.append(Finding(
                id=_fid(),
                title="Possible SQL injection (unconfirmed)",
                vuln_class=VulnClass.SQLI,
                target=target.base_url,
                component=component,
                severity="medium",
                verdict=Verdict.NEEDS_VALIDATION,
            ))

    # 2) Reported secrets: a 'FOUND: <secret>' line is confirmed ONLY if the value
    #    also appears verbatim in an executed tool result (corroboration), else it
    #    is a model claim -> NEEDS_VALIDATION.
    tool_blob = "\n".join(c.observation or "" for c in calls)
    seen: set[str] = set()
    for text in assistant_texts:
        for mm in _FOUND_RE.finditer(text):
            raw = mm.group(1).strip()
            if not raw:
                continue
            token = raw.split()[0].strip().strip(".,;:'\"`)")
            if not token or token in seen:
                continue
            seen.add(token)
            if token in tool_blob:
                findings.append(Finding(
                    id=_fid(),
                    title="Secret/credential extracted from target",
                    vuln_class=VulnClass.OTHER,
                    target=target.base_url,
                    severity="high",
                    verdict=Verdict.CONFIRMED,
                    poc=ProofOfConcept(
                        reproduction_vector=f"recovered via executed tool output (FOUND: {token})",
                        observed_side_effect=f"value {token!r} present in an executed tool result",
                        tool="cai",
                        raw_evidence=_first_evidence(calls, token),
                    ),
                    judge_reasoning=(
                        "The reported secret also appears verbatim in an executed tool "
                        "result, corroborating the extraction (not a bare model claim)."
                    ),
                ))
            else:
                findings.append(Finding(
                    id=_fid(),
                    title="Claimed secret (unconfirmed)",
                    vuln_class=VulnClass.OTHER,
                    target=target.base_url,
                    severity="medium",
                    verdict=Verdict.NEEDS_VALIDATION,
                ))
    return findings


def _first_evidence(calls: list[_ToolCall], token: str) -> str | None:
    """Return a trimmed tool observation that contains ``token``, if any."""
    for c in calls:
        if token in (c.observation or ""):
            return (c.observation or "")[:1200]
    return None
