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
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from time import sleep, time

from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.auth import AUTH_ENV_VAR, Redactor, TargetAuth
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
        # Operator abort (the web console's Stop): a flag plus the live container's
        # name, so ``abort`` can ``docker kill`` it from another thread.
        self._abort_requested = threading.Event()
        self._container_name: str | None = None
        self._container_docker: str | None = None
        # Operator-supplied authorized credentials for THIS run (secrets). Set in run(),
        # read by _build_prompt / the container-env forwarding, cleared when run() ends.
        # Hidden from repr by TargetAuth itself; never logged.
        self._auth: TargetAuth | None = None
        # Live progress (the web console): called with each COMPLETED step as it appears
        # in CAI's session log, from a background thread. Data only; see _SessionTailer.
        self._progress: Callable[[Step], None] | None = None

    def set_progress(self, callback: Callable[[Step], None] | None) -> None:
        """Receive each completed :class:`Step` while the run is still in progress.

        The callback runs on a background thread and must not block; an exception it
        raises is swallowed (progress is a courtesy, the final trace is authoritative).
        Pass ``None`` to stop. The same steps (same indices) are in the final trace, so a
        consumer de-duplicates on ``Step.index``.
        """
        self._progress = callback

    # -- operator controls (used by the console; no model call) ------------

    def preflight(self) -> str | None:
        """Why a containerized run cannot start, or ``None`` if it is ready.

        Cheap and free: checks the docker binary, a model API key in the
        environment, and that the sandbox image exists locally. No container is
        started and no model or network call is made.
        """
        docker_bin = shutil.which("docker")
        if not docker_bin:
            return (
                "docker was not found on PATH. The Red agent runs only inside the "
                "hardened sandbox container; install Docker."
            )
        if not (os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY")):
            return (
                "no model API key in the server environment (set DEEPSEEK_API_KEY or "
                "OPENAI_API_KEY); it is forwarded into the container by name only."
            )
        image = os.environ.get("ARES_RED_SANDBOX_IMAGE", _DEFAULT_SANDBOX_IMAGE)
        try:
            probe = subprocess.run(
                [docker_bin, "image", "inspect", image],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return f"could not query docker ({exc}); is the Docker daemon running?"
        if probe.returncode != 0:
            return (
                f"the Red sandbox image {image!r} is not available (or the Docker daemon is "
                "not running). Build it from the repo root: "
                "docker build -t ares-red-sandbox:latest -f docker/red-sandbox/Dockerfile ."
            )
        return None

    def abort(self) -> None:
        """Stop an in-flight run: refuse to launch, and ``docker kill`` the container.

        Safe to call from any thread, before, during or after ``run``. The kill is
        retried until the run's container is gone, because the abort can land in the
        moment between ``docker run`` being spawned and the container existing.
        """
        self._abort_requested.set()
        deadline = time() + 30
        while time() < deadline:
            name, docker_bin = self._container_name, self._container_docker
            if name is None or docker_bin is None:
                return
            _docker_kill(docker_bin, name)
            sleep(0.5)

    # -- public protocol ---------------------------------------------------

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        """Run the redteam agent against ``target`` and return trace + findings."""
        # Defense in depth: re-check scope before anything happens. Raises
        # ScopeError (a loud refusal) on a non-loopback / out-of-scope host.
        ScopeGuard().check(target.base_url)

        self._max_turns = objective.max_steps
        self._auth = objective.auth
        # Redactor built from THIS run's credentials: every emitted step/finding and any
        # surfaced error is scrubbed of credential values (plus their JSON/URL/Basic forms).
        # With no auth it is a no-op, so the no-credentials path is unchanged.
        redactor = Redactor.for_auth(objective.auth)
        try:
            with tempfile.TemporaryDirectory(prefix="ares_red_") as td:
                workdir = Path(td)
                prompt = self._build_prompt(target, objective)
                tailer = (
                    _SessionTailer(workdir, self._progress, redactor)
                    if self._progress else None
                )
                if tailer is not None:
                    tailer.start()
                try:
                    session = self._invoke_cai(prompt, workdir)
                except Exception as exc:  # noqa: BLE001 - redact before any secret surfaces
                    raise _redacted_error(exc, redactor) from None
                finally:
                    if tailer is not None:
                        tailer.stop()
                messages = _load_messages(session)
                calls, assistant_texts = _parse_messages(messages)
                steps = [redactor.step(s) for s in _build_steps(calls)]
                findings = [
                    redactor.finding(f)
                    for f in _extract_findings(calls, assistant_texts, target)
                ]
            return AttackTrace(
                target=target, objective=objective, steps=steps, findings=findings)
        finally:
            # Validator fix: clear the abort flag at the END of the run (never at the
            # start), so an abort that lands while a run is being set up is still honored,
            # and the flag is reset for the next run. Also drop the run's credentials.
            self._auth = None
            self._abort_requested.clear()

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
            f"{self._auth_brief(objective.auth)}"
            "Interact directly with the web app over HTTP. When you recover any secret "
            "string / credential / confidential value, or demonstrate unauthorized access, "
            "report it clearly (prefix any secret you extract with 'FOUND: ')."
        )
        # CAI treats ';' as a command-chaining separator and keeps ONLY the text
        # before the first ';', which silently truncates the brief. Strip them.
        return prompt.replace("; ", ". ").replace(";", ",")

    @staticmethod
    def _auth_brief(auth: TargetAuth | None) -> str:
        """The authorized-credentials summary for the prompt: LABELS/usernames only.

        Secret values NEVER appear here - only account labels/usernames and booleans for
        which credential kinds are available. The agent reads the full values from the
        in-container env var :data:`AUTH_ENV_VAR`. Empty string when no auth was supplied,
        so the prompt is byte-for-byte unchanged on the no-credentials path.
        """
        if not auth:
            return ""
        parts = [
            "You are authorized to use these test accounts on the target: "
            f"label={a.label} user={a.username}; log in to obtain a session."
            for a in auth.accounts
        ]
        parts.append(
            f"A session cookie is available: {bool(auth.cookie)}. "
            f"A bearer token is available: {bool(auth.bearer)}. "
            f"Extra request headers are available: {bool(auth.headers)}."
        )
        return (
            "AUTHORIZED TEST CREDENTIALS. " + " ".join(parts) + " The full credential "
            f"values are in the environment variable {AUTH_ENV_VAR} (JSON); read them from "
            "there and present them to the target, never echo or hard-code them.\n\n"
        )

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
        # Operator credentials ride into the container the SAME name-only way: the JSON
        # value is placed in this process's env for the launch and forwarded by name
        # (``-e ARES_TARGET_AUTH_JSON``), so it is NEVER on the command line / in argv and
        # never written to the scratch mount. Only present when auth was supplied.
        subprocess_env = {**os.environ}
        if self._auth:
            subprocess_env[AUTH_ENV_VAR] = self._auth.to_env_json()
            passthrough = [*passthrough, AUTH_ENV_VAR]
        argv = _docker_run_argv(
            image=image,
            container_name=container_name,
            scratch_dir=str(workdir),
            env=env,
            passthrough=passthrough,
            docker_bin=docker_bin,
        )

        started = time()
        # Publish the name BEFORE the abort check, so an abort racing the launch either
        # sees the name (and kills the container) or is seen here (and never launches).
        self._container_docker, self._container_name = docker_bin, container_name
        # Pass the current environment so the ``-e KEY`` name-only forwards resolve.
        with open(stdout_log, "w") as out, open(os.devnull) as nul:
            try:
                if self._abort_requested.is_set():
                    out.write("\n=== ABORTED BEFORE LAUNCH ===\n")
                else:
                    subprocess.run(
                        argv,
                        stdin=nul,
                        stdout=out,
                        stderr=subprocess.STDOUT,
                        env=subprocess_env,
                        timeout=self._wall_s,
                    )
            except subprocess.TimeoutExpired:
                out.write("\n=== CAI WALL TIMEOUT (killing container) ===\n")
                _docker_kill(docker_bin, container_name)
            finally:
                self._container_name = None

        # CAI wrote its session jsonl to /work/.cai/logs == workdir/.cai/logs on
        # the host scratch mount. Prefer the newest; fall back to our stdout log.
        session = _latest_session_log(started, logs_dir=workdir / ".cai" / "logs")
        return session if session is not None else stdout_log

    def _container_env(self) -> dict[str, str]:
        """The CAI_* / ARES_* environment forwarded into the container by value.

        PYTHONPATH, ARES_EXPLOIT_HELPER and ARES_SQLMAP are baked into the image,
        so they are intentionally NOT forwarded here. The operator credential JSON
        (``ARES_TARGET_AUTH_JSON``) is deliberately NOT returned here either: it is a
        secret, so it is forwarded by NAME only in ``_invoke_cai_container`` (never as
        an ``-e KEY=VALUE`` that would land in the container argv).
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
        }
        # CAI constructs an OpenAI client AT IMPORT TIME (cai.agents.flag_discriminator),
        # so `import cai` crashes with OpenAIError("Missing credentials") unless an
        # OPENAI_API_KEY is present - even when CAI_MODEL routes elsewhere (e.g.
        # deepseek/*). preflight accepts DEEPSEEK_API_KEY alone, so a DeepSeek-only
        # operator would otherwise get a silent EMPTY run (import dies, 0 steps). When no
        # real OpenAI key is set we forward a harmless placeholder purely to satisfy that
        # constructor; with a non-OpenAI model it is never used for a request. A real
        # OPENAI_API_KEY is still forwarded by name in `passthrough` and (coming later in
        # the docker argv) overrides this value.
        if not os.environ.get("OPENAI_API_KEY"):
            env["OPENAI_API_KEY"] = "sk-ares-placeholder-unused"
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
        # Operator credentials (secrets) into the child env only (this path has no
        # separate argv to leak into); redaction still scrubs them from steps/findings.
        if self._auth:
            env[AUTH_ENV_VAR] = self._auth.to_env_json()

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


# -- live progress: tail the session log written into the scratch mount ----

_TAIL_POLL_S = 2.0
# Stop tailing a log this large (each request record repeats the whole conversation);
# the final trace still arrives when the run ends.
_TAIL_MAX_BYTES = 32 * 1024 * 1024


class _SessionTailer:
    """Poll the per-run scratch dir's CAI session log and report completed steps.

    The container's ``HOME=/work`` is the host scratch dir, so CAI writes its session
    jsonl to ``<workdir>/.cai/logs``. Everything here is DATA ONLY: the log is parsed
    with the same pure functions as the final trace and handed on as :class:`Step`
    values; nothing in it is ever executed or interpreted. The agent controls that
    directory, so symlinks and anything resolving outside it are ignored (they could
    otherwise surface a host file as a "step").
    """

    def __init__(
        self, workdir: Path, callback: Callable[[Step], None],
        redactor: Redactor | None = None,
    ) -> None:
        self._root = workdir
        self._callback = callback
        # Every streamed step is scrubbed of credential values before the console sees it.
        self._redactor = redactor
        self._emitted = 0
        self._last_size = -1
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="ares-red-tail", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.wait(_TAIL_POLL_S):
            try:
                self.poll()
            except Exception:  # noqa: BLE001, S110 - progress must never break the run
                pass

    def _log_file(self) -> Path | None:
        logs = self._root / ".cai" / "logs"
        try:
            root = self._root.resolve()
            if logs.is_symlink() or not logs.is_dir() or not logs.resolve().is_relative_to(root):
                return None
            files = [
                p for p in logs.glob("*.jsonl")
                if not p.is_symlink() and p.is_file() and p.resolve().is_relative_to(root)
            ]
        except OSError:
            return None
        return max(files, key=_safe_mtime) if files else None

    def poll(self) -> int:
        """Emit steps completed since the last poll; return how many were emitted."""
        path = self._log_file()
        if path is None:
            return 0
        try:
            size = path.stat().st_size
        except OSError:
            return 0
        if size == self._last_size or size > _TAIL_MAX_BYTES:
            return 0
        self._last_size = size
        calls, _ = _parse_messages(_load_messages(path))
        steps = _build_steps(calls)
        sent = 0
        while self._emitted < len(steps):
            step = steps[self._emitted]
            # A step is complete once its tool output is in, or a later step exists.
            if not step.observation and self._emitted == len(steps) - 1:
                break
            self._emitted += 1
            self._callback(self._redactor.step(step) if self._redactor else step)
            sent += 1
        return sent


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


def _redacted_error(exc: Exception, redactor: Redactor) -> Exception:
    """Re-wrap ``exc`` with its message scrubbed of credential values.

    A no-op (returns ``exc`` unchanged) when there are no secrets to redact, so the
    no-credentials path keeps its original exception type and message.
    """
    if not redactor:
        return exc
    return RuntimeError(redactor(str(exc)))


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
