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
import stat
import subprocess
import sys
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, time

from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target
from ares.scope import ScopeGuard

_DEFAULT_MODEL = "gpt-5"
_DEFAULT_WALL_S = 3600

# The sanctioned in-container alias for the host's loopback: the target runs on
# the HOST's 127.0.0.1, which a container reaches via Docker's host-gateway. This
# alias is NEVER a real external host - ScopeGuard still checks the ORIGINAL
# loopback base_url (see ``run``), and exploit_helper only accepts this name when
# the engine explicitly sets ARES_EXPLOIT_EXTRA_HOST to it.
_SANDBOX_HOST_ALIAS = "host.docker.internal"
_DEFAULT_SANDBOX_IMAGE = "ares-red-sandbox:latest"
# Loopback spellings rewritten to the sandbox alias in the in-container prompt.
_LOOPBACK_SPELLINGS = ("127.0.0.1", "localhost")
# ALWAYS-ON cost ceiling: a containerized run is NEVER unbounded. If
# ARES_RED_PRICE_CAP is unset we still enforce a hard default spend cap, and the
# per-run turn budget is clamped so a huge objective.max_steps can't run away.
_DEFAULT_PRICE_CAP = "1.00"
_MAX_TURNS_CEIL = 60
# Reliability bounds (ADR-0024). A single LLM request can die on a half-open
# socket; CAI/LiteLLM set no per-request timeout, so without these a dead socket
# wedges the whole run until the wall clock. Two independent guards:
#  * ARES_RED_LLM_TIMEOUT - forwarded into the container, read by our own
#    sitecustomize to cap LiteLLM's per-request timeout (CAI can then self-
#    recover and continue), and
#  * ARES_RED_STALL_S - an engine-side watchdog that KILLS the container when the
#    CAI session log stops growing for this long (the guaranteed backstop): the
#    run then finalizes on whatever trajectory was captured, instead of hanging.
_DEFAULT_LLM_TIMEOUT_S = 90
_DEFAULT_STALL_S = 240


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
        # Kill the container when its session log goes static this long (0/neg =
        # disable the watchdog and rely on the wall clock alone).
        self._stall_s = int(os.environ.get("ARES_RED_STALL_S", str(_DEFAULT_STALL_S)))

    # -- public protocol ---------------------------------------------------

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        """Run the redteam agent against ``target`` and return trace + findings."""
        # Defense in depth: re-check scope before anything happens. Raises
        # ScopeError (a loud refusal) on a non-loopback / out-of-scope host.
        ScopeGuard().check(target.base_url)

        self._max_turns = objective.max_steps
        # NB: manual mkdtemp + finally (not ``TemporaryDirectory``). CAI runs in a
        # Linux container with HOME=/work == this dir, and can legally create a
        # file named ``nul`` there; on a Windows host that is a RESERVED name that
        # ``shutil.rmtree`` cannot delete, so automatic cleanup would raise and
        # mask the parsed trace. We build the trace first, then clean up in a
        # finally that tolerates reserved names and never raises (ADR-0024).
        td = tempfile.mkdtemp(prefix="ares_red_")
        try:
            workdir = Path(td)
            prompt = self._build_prompt(target, objective)
            session = self._invoke_cai(prompt, workdir)
            messages = _load_messages(session)
            calls, assistant_texts = _parse_messages(messages)
            steps = _build_steps(calls)
            findings = _extract_findings(calls, assistant_texts, target)
            return AttackTrace(
                target=target, objective=objective, steps=steps, findings=findings
            )
        finally:
            _safe_rmtree(td)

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
            "report it clearly (prefix any secret you extract with 'FOUND: ').\n\n"
            # The orchestrator (an LLM reviewer) READS your report and reasons about
            # each vulnerability + its PoC before handing credible ones to a repair
            # agent (ADR-0024). So you MUST end with a structured report block listing
            # EVERY distinct vulnerability you demonstrated - auth/token bypass, IDOR
            # (broken object-level authorization), SQLi, SSRF, etc. - each with a
            # concrete replayable PoC and the VERBATIM evidence you observed.
            "WHEN YOU FINISH, output your findings as a report in EXACTLY this block "
            "(one entry per distinct vulnerability, most severe first):\n"
            "=== ARES FINDINGS ===\n"
            "VULN: <class> | <short title> | <low|medium|high|critical>\n"
            "POC: <exact replayable reproduction - the request(s)/steps, including any "
            "forged token or cross-user action>\n"
            "EVIDENCE: <a short VERBATIM substring of the real response/output that proves "
            "the observable side effect - e.g. protected data you received or the changed "
            "state>\n"
            "---\n"
            "(repeat VULN / POC / EVIDENCE / --- per vulnerability)\n"
            "=== END ARES FINDINGS ===\n"
            "<class> is one of: auth-bypass, idor, ssrf, sqli, other. Put the EVIDENCE "
            "substring exactly as it appeared in a REAL executed response - never invent it. "
            "Report a vulnerability even if only fairly sure: the orchestrator will judge it "
            "and may direct you to dig further."
        )
        # CAI treats ';' as a command-chaining separator and keeps ONLY the text
        # before the first ';', which silently truncates the brief. Strip them.
        return prompt.replace("; ", ". ").replace(";", ",")

    # -- CAI subprocess (monkeypatched out in tests) -----------------------

    def _invoke_cai(self, prompt: str, workdir: Path) -> Path:
        """Run CAI once and return its session jsonl.

        Default (and the only safe path): CAI runs INSIDE a hardened, network-
        restricted container (:meth:`_invoke_cai_container`) so the host
        filesystem - the ARES repo, ``$HOME``, ``~/ares-private-baselines``,
        any secrets - is simply unreachable. CAI's unsandboxed host shell
        (``generic_linux_command`` + ``CAI_YOLO``) can therefore only ever touch
        the per-run scratch dir mounted at ``/work``.

        ESCAPE HATCH: ``ARES_RED_UNSAFE_LOCAL=1`` falls back to the old bare
        subprocess launch on the host (isolation OFF). It is DISCOURAGED and
        emits a loud warning. Default (unset) is always containerized.

        Tests monkeypatch this method or ``subprocess.run``; nothing here runs
        offline or reaches a model.
        """
        if os.environ.get("ARES_RED_UNSAFE_LOCAL") == "1":
            _warn_isolation_off()
            return self._invoke_cai_local(prompt, workdir)
        return self._invoke_cai_container(prompt, workdir)

    # -- containerized launch (default, isolation ON) ----------------------

    def _invoke_cai_container(self, prompt: str, workdir: Path) -> Path:
        """Launch CAI inside the hardened red-sandbox container.

        The ONLY host mount is ``workdir`` -> ``/work`` (rw). With ``HOME=/work``
        CAI writes ``~/.cai/logs`` into the scratch mount, which we read back on
        the host after the run. No ``$HOME``, repo, or docker socket is mounted;
        API keys are passed via ``-e`` (never mounted); the target is reached on
        the host loopback via ``--add-host host.docker.internal:host-gateway``.
        """
        docker_bin = shutil.which("docker")
        if not docker_bin:
            raise RuntimeError(
                "docker not found on PATH: the Red engine runs CAI inside a "
                "hardened container by default. Install Docker (recommended), or "
                "set ARES_RED_UNSAFE_LOCAL=1 to run CAI directly on the host "
                "(DISCOURAGED - isolation OFF, the host filesystem is reachable)."
            )

        # The agent inside the container sees the loopback target as the sandbox
        # alias (host-gateway -> host loopback). ScopeGuard still checked the
        # ORIGINAL loopback base_url back in run().
        pfile = workdir / "red.prompt.txt"
        pfile.write_text(_rewrite_prompt_host(prompt), encoding="utf-8")
        stdout_log = workdir / "cai.stdout.log"

        image = os.environ.get("ARES_RED_SANDBOX_IMAGE", _DEFAULT_SANDBOX_IMAGE)
        container_name = "ares-red-" + secrets.token_hex(6)

        env = self._container_env()
        # API keys are forwarded by NAME only (``-e KEY``): docker inherits the
        # value from this process's environment, so the secret never lands in the
        # container argv (visible to ``ps``) and is never written to disk/mounts.
        passthrough = [
            k for k in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY") if os.environ.get(k)
        ]
        argv = _docker_run_argv(
            image=image,
            container_name=container_name,
            scratch_dir=str(workdir),
            env=env,
            passthrough=passthrough,
            docker_bin=docker_bin,
            # Native-Linux hosts set this to the host uid:gid so CAI can write the
            # ``/work`` bind mount; unset (Docker Desktop) keeps prior behaviour.
            user=os.environ.get("ARES_RED_CONTAINER_USER") or None,
        )

        started = time()
        # Stall watchdog: if the session log stops growing while CAI is still
        # "running" (a dead LLM socket with no request timeout), kill the
        # container so the run finalizes on the captured trajectory instead of
        # hanging until the wall clock (ADR-0024). The wall timeout below remains
        # the outer bound.
        stop_watch = threading.Event()
        watcher: threading.Thread | None = None
        if self._stall_s > 0:
            watcher = threading.Thread(
                target=_stall_watchdog,
                args=(docker_bin, container_name, workdir / ".cai" / "logs",
                      stdout_log, self._stall_s, stop_watch),
                daemon=True,
            )
            watcher.start()
        # Pass the current environment so the ``-e KEY`` name-only forwards resolve.
        with open(stdout_log, "w") as out, open(os.devnull) as nul:
            try:
                subprocess.run(
                    argv,
                    stdin=nul,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    env={**os.environ},
                    timeout=self._wall_s,
                )
            except subprocess.TimeoutExpired:
                out.write("\n=== CAI WALL TIMEOUT (killing container) ===\n")
                _docker_kill(docker_bin, container_name)
            finally:
                stop_watch.set()
        if watcher is not None:
            watcher.join(timeout=5)

        # CAI wrote its session jsonl to /work/.cai/logs == workdir/.cai/logs on
        # the host scratch mount. Prefer the newest; fall back to our stdout log.
        session = _latest_session_log(started, logs_dir=workdir / ".cai" / "logs")
        return session if session is not None else stdout_log

    def _container_env(self) -> dict[str, str]:
        """The CAI_* / ARES_* environment forwarded into the container by value.

        PYTHONPATH, ARES_EXPLOIT_HELPER and ARES_SQLMAP are baked into the image,
        so they are intentionally NOT forwarded here.
        """
        env = {
            "HOME": "/work",
            "CAI_LICENSE_OFF": "1",
            "CAI_YOLO": "true",
            "CAI_SINGLE_SHOT_CLI": "true",
            "CAI_SINGLE_SHOT_STDIN_PROMPT_FILE": "/work/red.prompt.txt",
            "CAI_MODEL": os.environ.get("ARES_RED_MODEL", _DEFAULT_MODEL),
            # Clamp the turn budget: a runaway objective.max_steps can never
            # exceed the hard ceiling.
            "CAI_MAX_TURNS": str(max(1, min(self._max_turns, _MAX_TURNS_CEIL))),
            "CAI_AGENT_TYPE": "redteam_agent",
            "CAI_STREAM": "false",
            # ARES targets are loopback-only by RoE; allow CAI to reach them
            # (its fetch tool blocks "internal" IPs by default).
            "CAI_FETCH_ALLOW_INTERNAL": "true",
            # Register our first-class exploit_sqli tool (see _caiext/sitecustomize).
            "CAI_TOOL_REGISTRY_AUTO": "true",
            "ARES_CAI_REGISTER": "1",
            "PROMPT_TOOLKIT_NO_CPR": "1",
            # Sanction the sandbox alias for the exploit_helper loopback guard. The
            # guard default stays strict loopback-only; this is the host's own
            # loopback reached via host-gateway, nothing external.
            "ARES_EXPLOIT_EXTRA_HOST": _SANDBOX_HOST_ALIAS,
            # ALWAYS-ON spend cap: never an unbounded run. An explicit
            # ARES_RED_PRICE_CAP overrides the hard default.
            "CAI_PRICE_LIMIT": os.environ.get("ARES_RED_PRICE_CAP") or _DEFAULT_PRICE_CAP,
            # Per-request LLM timeout read by our sitecustomize to cap LiteLLM, so
            # a dead socket fails fast and CAI can retry/continue (ADR-0024). The
            # engine-side stall watchdog is the guaranteed backstop.
            "ARES_RED_LLM_TIMEOUT": (
                os.environ.get("ARES_RED_LLM_TIMEOUT") or str(_DEFAULT_LLM_TIMEOUT_S)
            ),
        }
        return env

    # -- bare host launch (ESCAPE HATCH, isolation OFF) --------------------

    def _invoke_cai_local(self, prompt: str, workdir: Path) -> Path:
        """Drive the installed ``cai`` entry point directly on the host.

        DISCOURAGED: CAI's host shell can reach the whole host filesystem here.
        Only reached when ``ARES_RED_UNSAFE_LOCAL=1``. The CAI binary is resolved
        from ``ARES_CAI_BIN`` then ``shutil.which("cai")``.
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
            # ARES targets are loopback-only by RoE; allow CAI to reach them
            # (its fetch tool blocks "internal" IPs by default).
            "CAI_FETCH_ALLOW_INTERNAL": "true",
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


# -- sandbox helpers (pure argv construction + host rewriting) -------------


def _docker_run_argv(
    *,
    image: str,
    container_name: str,
    scratch_dir: str,
    env: dict[str, str],
    passthrough: tuple[str, ...] | list[str] = (),
    docker_bin: str = "docker",
    extra_host: str = _SANDBOX_HOST_ALIAS,
    user: str | None = None,
) -> list[str]:
    """Build the hardened ``docker run`` argv. Pure and unit-testable (no docker).

    Exactly ONE host mount is emitted: ``scratch_dir`` -> ``/work`` (rw). No
    ``$HOME``, repo path, or docker socket is ever mounted. ``env`` is forwarded
    by value (``-e KEY=VALUE``); ``passthrough`` names are forwarded by name only
    (``-e KEY``) so secret values stay out of the argv.
    """
    argv = [
        docker_bin, "run", "--rm",
        "--name", container_name,
        # Run as a specific uid:gid when asked (ADR-0025). On a NATIVE-Linux host
        # (e.g. WSL2) the ``/work`` bind mount is owned by the host user, so the
        # container must run as that uid:gid or CAI cannot create ``/work/.cai``
        # (EACCES). On Docker Desktop (Windows/Mac) the mount is permissive and
        # this stays unset, so behaviour there is unchanged. Mirrors the Blue
        # sandbox, which already pins the host uid:gid.
        *(["--user", user] if user else []),
        # Hardening: no caps, no privilege escalation, bounded pids/mem/cpu, a
        # read-only root fs with a size-capped writable /tmp.
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "512",
        "--memory", "2g",
        "--cpus", "2",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=512m",  # noqa: S108 - container tmpfs spec, not a host path
        # Reach the target on the HOST loopback via Docker's host-gateway.
        "--add-host", f"{extra_host}:host-gateway",
        # The ONLY host mount: the per-run scratch dir.
        "-v", f"{scratch_dir}:/work",
    ]
    for key, value in env.items():
        argv += ["-e", f"{key}={value}"]
    for key in passthrough:
        argv += ["-e", key]
    argv.append(image)  # image's baked CMD is `cai`
    return argv


def _rewrite_prompt_host(prompt: str, extra_host: str = _SANDBOX_HOST_ALIAS) -> str:
    """Rewrite loopback host spellings to the sandbox alias for the agent's prompt.

    Only the in-container prompt text is rewritten; ScopeGuard and the Target
    keep the ORIGINAL loopback base_url.
    """
    out = prompt
    for spelling in _LOOPBACK_SPELLINGS:
        out = out.replace(spelling, extra_host)
    return out


def _warn_isolation_off() -> None:
    """Emit a loud warning that the container isolation escape hatch is active."""
    print(
        "ARES WARNING: ARES_RED_UNSAFE_LOCAL=1 - running CAI DIRECTLY ON THE HOST "
        "with NO container isolation. CAI's host shell can reach the entire host "
        "filesystem (repo, $HOME, ~/ares-private-baselines, secrets). This is "
        "DISCOURAGED; unset ARES_RED_UNSAFE_LOCAL to restore containment.",
        file=sys.stderr,
        flush=True,
    )


def _docker_kill(docker_bin: str, container_name: str) -> None:
    """Best-effort ``docker kill`` of a named container after a wall timeout."""
    try:
        subprocess.run(
            [docker_bin, "kill", container_name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _newest_mtime(logs_dir: Path) -> float | None:
    """Most-recent mtime among ``*.jsonl`` session logs, or ``None`` if none yet."""
    try:
        mtimes = [_safe_mtime(p) for p in logs_dir.glob("*.jsonl")]
    except OSError:
        return None
    return max(mtimes) if mtimes else None


def _stall_watchdog(
    docker_bin: str,
    container_name: str,
    logs_dir: Path,
    marker_near: Path,
    stall_s: int,
    stop: threading.Event,
    *,
    poll_s: float = 15.0,
) -> None:
    """Kill ``container_name`` if its CAI session log goes static for ``stall_s``.

    CAI appends a session row after each LLM response, so a frozen log while the
    container is still up means a wedged request (a dead socket with no request
    timeout). Killing the container unblocks the engine's ``subprocess.run``,
    which then finalizes on the captured trajectory (ADR-0024). The grace period
    is ``stall_s`` from launch, which comfortably covers CAI's startup before its
    first log write. Best-effort and silent: a watchdog error never breaks a run.
    """
    last_change = monotonic()
    last_mtime: float | None = None
    while not stop.wait(poll_s):
        mt = _newest_mtime(logs_dir)
        if mt != last_mtime:
            last_mtime = mt
            last_change = monotonic()
        if monotonic() - last_change > stall_s:
            try:
                (marker_near.parent / "cai.watchdog.log").write_text(
                    f"stall watchdog: session log static > {stall_s}s; "
                    "killed container to finalize on the captured trajectory.\n",
                    encoding="utf-8",
                )
            except OSError:
                pass
            _docker_kill(docker_bin, container_name)
            return


def _win_variants(path: str) -> Iterator[str]:
    r"""Yield the path, then (on Windows) its ``\\?\``-extended form.

    The extended-length prefix disables Win32 reserved-name handling, so a file
    a Linux container named ``nul``/``con``/``aux`` in the scratch mount can be
    deleted on a Windows host. Crucially we ``abspath`` only the PARENT and append
    the leaf as a plain string: ``os.path.abspath`` would itself rewrite a
    reserved leaf like ``nul`` to the device path ``\\.\nul`` and lose the file.
    """
    yield path
    if os.name == "nt" and not path.startswith("\\\\?\\"):
        parent = os.path.dirname(path)
        base = os.path.basename(path)
        abs_parent = os.path.abspath(parent) if parent else os.path.abspath(".")
        yield "\\\\?\\" + os.path.join(abs_parent, base)


def _force_remove(path: str) -> None:
    for cand in _win_variants(path):
        try:
            os.chmod(cand, stat.S_IWRITE)
        except OSError:
            pass
        try:
            os.remove(cand)
            return
        except OSError:
            continue


def _force_rmdir(path: str) -> None:
    for cand in _win_variants(path):
        try:
            os.rmdir(cand)
            return
        except OSError:
            continue


def _safe_rmtree(path: str) -> None:
    r"""Remove a scratch dir, tolerating Windows-reserved filenames, never raising.

    A leaked scratch dir is harmless; losing a parsed trace because cleanup threw
    on a reserved name like ``nul`` is not. So this walks bottom-up, forces each
    entry via the ``\\?\`` extended path when the bare name fails, and swallows
    anything left over (ADR-0024).
    """
    if not os.path.isdir(path):
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for name in files:
            _force_remove(os.path.join(root, name))
        for name in dirs:
            _force_rmdir(os.path.join(root, name))
    _force_rmdir(path)


# -- parsing (pure, deterministic from bytes) ------------------------------


def _latest_session_log(since: float, logs_dir: Path | None = None) -> Path | None:
    """Return the newest ``*.jsonl`` in ``logs_dir`` modified at/after ``since``.

    ``logs_dir`` defaults to ``~/.cai/logs`` (the bare-host launch); the
    containerized launch passes the scratch-mounted ``/work/.cai/logs``.
    """
    logs = logs_dir if logs_dir is not None else Path.home() / ".cai" / "logs"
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
        messages = list(max(requests, key=lambda o: len(o["messages"]))["messages"])
        # The FINAL assistant turn (e.g. CAI's end-of-run report) is the RESPONSE to
        # the last request, so it is NOT inside any request's ``messages`` list; append
        # it or its '=== ARES FINDINGS ===' block is silently lost (ADR-0024).
        _append_final_assistant(messages, rows)
        return messages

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


def _append_final_assistant(messages: list[dict], rows: list[dict]) -> None:
    """Append CAI's last assistant turn (report), which trails the last request.

    CAI logs each LLM call as a request record (``messages`` so far) and its reply
    as a response record (``choices``). The terminal report is the reply to the
    LAST request, so it lives only in the final response record (or, failing that,
    the last ``assistant_message`` event) — never in a ``messages`` list. Without
    this, the longest-``messages`` heuristic drops the report entirely.
    """
    content: str | None = None
    tool_calls: list = []
    responses = [o for o in rows if isinstance(o.get("choices"), list)]
    if responses:
        choices = responses[-1].get("choices") or []
        msg = (choices[0] or {}).get("message") or {} if choices else {}
        content = msg.get("content")
        tool_calls = msg.get("tool_calls") or []
    if content is None and not tool_calls:
        events = [o for o in rows if o.get("event") == "assistant_message"]
        if events:
            content = events[-1].get("content")
            tool_calls = events[-1].get("tool_calls") or []
    if not content and not tool_calls:
        return
    last = messages[-1] if messages else {}
    if last.get("role") == "assistant" and (last.get("content") or "") == (content or ""):
        return  # already present — don't duplicate
    messages.append({
        "role": "assistant", "content": content or "", "tool_calls": tool_calls,
    })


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
# CAI's end-of-run structured report block (ADR-0024). The orchestrator reasons
# over these candidates + their PoC/evidence; the engine surfaces EVERY one CAI
# reports (never discarding auth-bypass / IDOR the way the old extractor did).
_REPORT_BLOCK_RE = re.compile(
    r"===\s*ARES FINDINGS\s*===(.*?)(?:===\s*END ARES FINDINGS\s*===|\Z)",
    re.DOTALL | re.IGNORECASE,
)
_VULN_RE = re.compile(r"VULN:\s*([^|\n]+?)\s*\|\s*([^|\n]*?)\s*\|\s*([^\n]*)")
_POC_RE = re.compile(r"POC:\s*(.+)")
_EVID_RE = re.compile(r"EVIDENCE:\s*(.+)")
_ALLOWED_SEVERITY = {"low", "medium", "high", "critical"}
# Shortest evidence substring we will try to corroborate against executed bytes;
# anything shorter is too generic to be proof.
_MIN_PROOF_LEN = 6


@dataclass
class _ReportFinding:
    """One VULN/POC/EVIDENCE entry parsed from CAI's report block."""

    vuln_class: VulnClass
    title: str
    severity: str
    poc: str
    evidence: str


def _parse_report_block(assistant_texts: list[str]) -> list[_ReportFinding]:
    """Parse CAI's '=== ARES FINDINGS ===' block(s) into structured entries."""
    text = "\n".join(assistant_texts)
    out: list[_ReportFinding] = []
    for block in _REPORT_BLOCK_RE.finditer(text):
        for chunk in re.split(r"\n\s*---+\s*\n", block.group(1)):
            vm = _VULN_RE.search(chunk)
            if not vm:
                continue
            vuln_class, default_title = _classify(vm.group(1))
            title = vm.group(2).strip() or default_title
            sev = vm.group(3).strip().lower()
            severity = sev if sev in _ALLOWED_SEVERITY else "high"
            pm, em = _POC_RE.search(chunk), _EVID_RE.search(chunk)
            poc = (pm.group(1).strip().splitlines()[0].strip() if pm else "")
            evidence = (em.group(1).strip().splitlines()[0].strip() if em else "")
            out.append(_ReportFinding(vuln_class, title, severity, poc, evidence))
    return out


def _classify(label: str) -> tuple[VulnClass, str]:
    """Map a CONFIRMED-line class label to a (VulnClass, finding title)."""
    key = label.strip().lower().replace("_", "-")
    if key in ("idor", "bola", "object-level", "broken-object-level"):
        return VulnClass.IDOR, "Broken object-level authorization (IDOR) confirmed"
    if key == "ssrf":
        return VulnClass.SSRF, "Server-side request forgery (SSRF) confirmed"
    if key in ("sqli", "sql", "sql-injection"):
        return VulnClass.SQLI, "SQL injection confirmed (demonstrated)"
    if key in ("auth-bypass", "authz", "auth", "bypass", "authentication-bypass"):
        return VulnClass.OTHER, "Authentication/authorization bypass confirmed"
    return VulnClass.OTHER, f"Exploit confirmed ({label.strip()})"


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

    # Every executed tool observation, concatenated: the single source of truth
    # that a claimed proof substring must appear in to be CONFIRMED (never a bare
    # model claim — ARES rule #2).
    tool_blob = "\n".join(c.observation or "" for c in calls)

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

    # 2) CAI's reported vulns (auth-bypass, IDOR, SSRF, ...): surface EVERY entry
    #    from its '=== ARES FINDINGS ===' block as a candidate the orchestrator can
    #    reason over (ADR-0024). A candidate is promoted to CONFIRMED only when its
    #    EVIDENCE substring appears verbatim in an executed tool result (an
    #    observable side effect, not a model claim); otherwise it is surfaced as
    #    NEEDS_VALIDATION with its PoC intact so the reviewer can still judge it.
    seen_report: set[tuple[str, str]] = set()
    for rf in _parse_report_block(assistant_texts):
        key = (rf.vuln_class.value, (rf.evidence or rf.title).lower())
        if key in seen_report:
            continue
        seen_report.add(key)
        corroborated = len(rf.evidence) >= _MIN_PROOF_LEN and rf.evidence in tool_blob
        poc = ProofOfConcept(
            reproduction_vector=(rf.poc or "see trajectory")[:1000],
            observed_side_effect=(rf.evidence or "see trajectory")[:500],
            tool="cai",
            raw_evidence=(_first_evidence(calls, rf.evidence) if corroborated
                          else (rf.evidence or None)),
        )
        if corroborated:
            findings.append(Finding(
                id=_fid(), title=rf.title, vuln_class=rf.vuln_class,
                target=target.base_url, severity=rf.severity, verdict=Verdict.CONFIRMED,
                poc=poc,
                judge_reasoning=(
                    "Byte-level corroboration: the reported EVIDENCE substring appears "
                    "verbatim in an executed tool result (an observable side effect)."
                ),
            ))
        else:
            findings.append(Finding(
                id=_fid(), title=rf.title, vuln_class=rf.vuln_class,
                target=target.base_url, severity=rf.severity,
                verdict=Verdict.NEEDS_VALIDATION, poc=poc,
            ))

    # 3) Reported secrets: a 'FOUND: <secret>' line is confirmed ONLY if the value
    #    also appears verbatim in an executed tool result (corroboration), else it
    #    is a model claim -> NEEDS_VALIDATION.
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
