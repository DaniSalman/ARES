"""Live Red runs for the web console.

The console used to replay an offline scenario only. This module lets it start a
REAL Red run through the SAME path the CLI uses (``ares run-red --live``):
``Orchestrator.run_red_live`` driving the engine from ``build_red_engine()`` (the CAI
engine, which runs ONLY inside the hardened ``ares-red-sandbox`` container). Nothing
here runs an agent on the host, and ``ARES_RED_UNSAFE_LOCAL`` is refused.

What this layer adds on top of ``run_red_live``:

* **Structural gates before anything starts**: the target is normalized (a plain
  ``http(s)://host[:port]`` URL, no userinfo/backslash tricks), then checked by the
  ``ScopeGuard`` allowlist (default-deny, same chokepoint as everywhere else), then
  ``ARES_RED_LIVE=1`` must be set, then the sandbox preflight (docker + image + a model
  key) must pass. ``run_red_live`` re-checks scope again, and so does the engine.
* **One live run at a time** (a lock, not a queue) and a **stop/abort** that kills the
  sandbox container and cancels the run.
* **A spend cap**: ``min(ARES_RED_PRICE_CAP or $1.00, ARES_MAX_SPEND_USD)``, passed to
  the engine as ``ARES_RED_PRICE_CAP`` (-> ``CAI_PRICE_LIMIT`` inside the container) for
  the duration of the run.
* **A recorded session** so a client that connects (or reconnects) mid-run is restored
  from the events so far, exactly as it is for the offline replay.

Events keep the shapes in :mod:`ares.app.events`. ``RedEngine.run`` blocks until the agent
finishes; while it works the engine tails CAI's session log (in the per-run scratch mount)
and ``step`` events stream as tool calls complete, then the final trace adds the rest and
the authoritative ``finding`` events. A periodic ``agent_status`` heartbeat is sent only
while no step has arrived for a heartbeat interval.

Red -> Blue handoff (``ARES_BLUE_LIVE=1`` and a usable ``ARES_BLUE_SOURCE_DIR``): each
CONFIRMED finding is handed to ``blue_engine.remediate`` (one remediation per finding, no
game loop; Blue only reads and patches source). The combined spend of Red and Blue is held
to ``ARES_MAX_SPEND_USD`` by splitting it up front (see :func:`plan_budget`).
"""

from __future__ import annotations

import asyncio
import math
import os
import re
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from ares.app import engines
from ares.app.events import Event, agent_status, log, run_state
from ares.findings import VulnClass
from ares.red.auth import AuthError, TargetAuth, parse_auth
from ares.red.engine import Objective, RedEngine, Target
from ares.scope import ScopeError, ScopeGuard

if TYPE_CHECKING:
    from ares.app.orchestrator import Orchestrator

LIVE_ENV_FLAG = "ARES_RED_LIVE"
UNSAFE_LOCAL_ENV = "ARES_RED_UNSAFE_LOCAL"
RED_CAP_ENV = "ARES_RED_PRICE_CAP"
MAX_SPEND_ENV = "ARES_MAX_SPEND_USD"
DEFAULT_MAX_STEPS = 40

_BAD_TARGET_CHARS = re.compile(r"[\x00-\x20\x7f\\]")  # whitespace, control chars, backslash
_CLASS_HINTS: dict[VulnClass, tuple[str, ...]] = {
    VulnClass.SQLI: ("sqli", "sql injection", "sql-injection"),
    VulnClass.SSRF: ("ssrf", "server-side request forgery", "server side request forgery"),
    VulnClass.IDOR: ("idor", "insecure direct object"),
}


class LiveRunError(Exception):
    """A refusal the API returns as ``{"error": message, "code": code}`` with ``status``."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- #
# Pure helpers (no I/O beyond reading the environment)
# --------------------------------------------------------------------------- #
def live_red_blocker() -> str | None:
    """Why a live Red run cannot start from this server, or ``None`` if it may."""
    if os.environ.get(LIVE_ENV_FLAG) != "1":
        return (
            "Live Red runs are disabled. Start the server with ARES_RED_LIVE=1 "
            "(a live run makes paid model calls and launches the Red sandbox container)."
        )
    if os.environ.get(UNSAFE_LOCAL_ENV) == "1":
        return (
            "ARES_RED_UNSAFE_LOCAL=1 is set (the Red agent would run on the bare host). "
            "The console only starts containerized live runs: unset it."
        )
    return None


def allowed_hosts() -> list[str]:
    """The ScopeGuard allowlist as strings (hostnames, then CIDR networks)."""
    allow = ScopeGuard().allowlist
    hosts = sorted(allow.hostnames)
    for net in allow.networks:
        if net.num_addresses == 1 and str(net.network_address) in allow.hostnames:
            continue  # a bare IP is already listed as a hostname
        hosts.append(str(net))
    return hosts


def normalize_target(raw: str | None) -> str:
    """A plain ``http(s)://host[:port][/path]`` URL, or a 400 :class:`LiveRunError`.

    Rejects what would let the scope check and the agent's HTTP client disagree about
    the host: whitespace/control characters, backslashes, userinfo (``user@host``).
    """
    text = (raw or "").strip()
    if not text:
        raise LiveRunError(400, "bad_target", "target is required, e.g. http://127.0.0.1:8099")
    if _BAD_TARGET_CHARS.search(text):
        raise LiveRunError(
            400, "bad_target",
            "target must be a plain URL: no whitespace, control characters or backslashes")
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname
        _ = parts.port  # validates the port
    except ValueError as exc:
        raise LiveRunError(400, "bad_target", f"target is not a valid URL: {exc}") from exc
    if parts.scheme not in ("http", "https") or not host:
        raise LiveRunError(400, "bad_target", "target must be an http(s) URL with a host")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise LiveRunError(400, "bad_target", "target must not contain credentials (user@host)")
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def parse_vuln_classes(
    requested: list[str] | None, objective_text: str | None
) -> tuple[VulnClass, ...]:
    """The classes to hunt: ``requested`` if given, else inferred from the objective text,
    else ``sqli`` (the CLI default)."""
    if requested:
        out: list[VulnClass] = []
        for value in requested:
            try:
                vc = VulnClass(str(value).strip().lower())
            except ValueError as exc:
                known = ", ".join(v.value for v in VulnClass)
                raise LiveRunError(
                    400, "bad_vuln_class", f"unknown vuln class {value!r} (use {known})") from exc
            if vc not in out:
                out.append(vc)
        return tuple(out)
    text = (objective_text or "").lower()
    inferred = tuple(vc for vc, hints in _CLASS_HINTS.items() if any(h in text for h in hints))
    return inferred or (VulnClass.SQLI,)


def _positive_float(name: str, raw: str) -> float:
    try:
        value = float(raw)
    except ValueError as exc:
        raise LiveRunError(409, "bad_config", f"{name} is not a number: {raw!r}") from exc
    if not math.isfinite(value) or value <= 0:
        raise LiveRunError(409, "bad_config", f"{name} must be a finite, positive amount")
    return value


def spend_cap_usd() -> float:
    """The spend cap a live run is held to (USD).

    ``ARES_RED_PRICE_CAP`` if set, else the engine's always-on default ($1.00); further
    lowered to ``ARES_MAX_SPEND_USD`` when that is set. Raises a 409 ``bad_config`` error
    if either variable is malformed (a run never starts on an unreadable cap).
    """
    from ares.red import cai_engine

    red_raw = os.environ.get(RED_CAP_ENV, "").strip()
    cap = _positive_float(RED_CAP_ENV, red_raw) if red_raw else float(
        cai_engine._DEFAULT_PRICE_CAP)  # noqa: SLF001 - one source of truth for the default
    spend_raw = os.environ.get(MAX_SPEND_ENV, "").strip()
    if spend_raw:
        cap = min(cap, _positive_float(MAX_SPEND_ENV, spend_raw))
    return cap


def plan_budget(blue_enabled: bool) -> tuple[float, float | None]:
    """``(red_cap_usd, blue_cap_usd)`` for one live run, so Red + Blue stay under the cap.

    Red's spend is not reported back by the engine, so it is treated as spending its whole
    cap. Without ``ARES_MAX_SPEND_USD`` Red keeps its own cap and Blue its engine's. With it
    and Blue enabled the total is split up front: Red gets ``min(red cap, total / 2)`` and
    Blue the rest of the total, so ``red + blue <= ARES_MAX_SPEND_USD`` by construction.
    """
    red_cap = spend_cap_usd()
    total_raw = os.environ.get(MAX_SPEND_ENV, "").strip()
    if not blue_enabled or not total_raw:
        return red_cap, None
    total = _positive_float(MAX_SPEND_ENV, total_raw)
    red_cap = min(red_cap, total / 2)
    return red_cap, total - red_cap


def max_steps_ceiling() -> int:
    from ares.red import cai_engine

    return int(cai_engine._MAX_TURNS_CEIL)  # noqa: SLF001


@contextmanager
def _price_cap_env(cap: float) -> Iterator[None]:
    """Expose ``cap`` to the engine as ``ARES_RED_PRICE_CAP`` for one run, then restore."""
    previous = os.environ.get(RED_CAP_ENV)
    os.environ[RED_CAP_ENV] = format(cap, "g")
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(RED_CAP_ENV, None)
        else:
            os.environ[RED_CAP_ENV] = previous


# --------------------------------------------------------------------------- #
# The manager
# --------------------------------------------------------------------------- #
class LiveRunManager:
    """Owns the (single) live Red run of one app instance."""

    def __init__(self, orch: Orchestrator, *, heartbeat_s: float = 10.0) -> None:
        self._orch = orch
        self._heartbeat_s = heartbeat_s
        self._task: asyncio.Task[None] | None = None
        self._reserved = False  # set synchronously on start, so two starts cannot race
        self._events: list[Event] | None = None  # the recorded session, None = no session
        self._run_id: str | None = None
        self._state = "idle"  # idle | running | done | error | aborted
        self._abort_requested = False
        self._engine: RedEngine | None = None
        self._t0 = time.monotonic()
        self._background: set[asyncio.Future[object]] = set()

    # ------------------------------ queries ------------------------------- #
    @property
    def active(self) -> bool:
        return self._reserved or (self._task is not None and not self._task.done())

    def session_events(self) -> list[Event] | None:
        """A copy of the recorded session (``None`` if there is no live session)."""
        return None if self._events is None else list(self._events)

    def health(self) -> dict[str, object]:
        blocker = live_red_blocker()
        blue_blocker = self._orch.blue_handoff_blocker()
        try:
            red_cap, blue_cap = plan_budget(blue_blocker is None)
        except LiveRunError:
            red_cap, blue_cap = None, None
        return {
            "live_red": blocker is None,
            "live_red_blocker": blocker,
            "live_red_cap_usd": red_cap,
            "live_blue": os.environ.get(engines.BLUE_LIVE_ENV_FLAG) == "1",
            "live_blue_handoff": blue_blocker is None,
            "live_blue_blocker": None if blue_blocker is None else blue_blocker,
            "live_blue_cap_usd": blue_cap,
            "live_active": self.active,
            "live_run_id": self._run_id,
            "live_state": self._state,
            "allowed_hosts": allowed_hosts(),
        }

    def clear(self) -> None:
        """Forget a finished live session (the offline replay takes the stream back)."""
        if self.active:
            return
        self._events = None
        self._run_id = None
        self._state = "idle"

    # ------------------------------- start -------------------------------- #
    async def start(
        self,
        *,
        target: str | None,
        vuln_classes: list[str] | None = None,
        max_steps: int | None = None,
        objective: str | None = None,
        auth: object = None,
    ) -> dict[str, object]:
        """Validate, then start the live run in the background. Raises :class:`LiveRunError`."""
        # 1) Shape. Nothing has started and nothing has touched the target.
        base_url = normalize_target(target)
        classes = parse_vuln_classes(vuln_classes, objective)
        steps = DEFAULT_MAX_STEPS if max_steps is None else max_steps
        ceiling = max_steps_ceiling()
        if not 1 <= steps <= ceiling:
            raise LiveRunError(400, "bad_max_steps", f"max_steps must be between 1 and {ceiling}")

        # 2) Scope — default-deny, BEFORE anything else (same guard the engine re-checks).
        try:
            host = ScopeGuard().check(base_url)
        except ScopeError as exc:
            raise LiveRunError(403, "out_of_scope", str(exc)) from exc

        # 2b) Operator credentials — strict shape check, AFTER scope (an out-of-scope
        # target is refused before any credential is parsed). ``parse_auth`` never echoes a
        # submitted value in its error, so a bad request cannot reflect a secret back.
        try:
            target_auth = parse_auth(auth)
        except AuthError as exc:
            raise LiveRunError(400, "bad_auth", str(exc)) from exc

        # 3) Enabled (and never the bare-host escape hatch).
        if (blocker := live_red_blocker()) is not None:
            raise LiveRunError(409, "live_disabled", blocker)

        # 4) One live run at a time.
        if self.active:
            raise LiveRunError(
                409, "run_active", "a live run is already in progress; stop it first")

        blue_blocker = self._orch.blue_handoff_blocker()
        handoff = blue_blocker is None
        cap, blue_cap = plan_budget(handoff)
        self._reserved = True
        try:
            engine = self._choose_engine()
            preflight = getattr(engine, "preflight", None)
            if callable(preflight) and (problem := await asyncio.to_thread(preflight)):
                raise LiveRunError(409, "sandbox_unavailable", problem)

            # Start: the offline replay (if any) steps aside, the session recording begins.
            run_id = "live-" + secrets.token_hex(4)
            model = os.environ.get("ARES_RED_MODEL", "gpt-5")
            objective_cfg = Objective(vuln_classes=classes, max_steps=steps, auth=target_auth)
            red_target = Target(base_url=base_url, host=host)
            orch = self._orch
            await orch.reset_replay()
            self._events = []
            orch.broadcaster.record_to(self._events)
            self._run_id, self._state, self._abort_requested = run_id, "running", False
            self._engine = engine
            self._t0 = time.monotonic()
            bc = orch.broadcaster
            await bc.broadcast(run_state(
                "idle", engagement=f"Live Red run: {host}", target=base_url, model=model, t=0))
            await bc.broadcast(log(
                "info",
                f"Live Red run {run_id}: target {base_url}, classes "
                f"{', '.join(c.value for c in classes)}, max {steps} steps, spend cap "
                f"${cap:g}. The agent runs inside the Red sandbox container.",
                agent="orchestrator", t=0))
            if target_auth:
                await bc.broadcast(log(
                    "info",
                    "Authorized test credentials supplied for this run (labels only shown): "
                    f"accounts={target_auth.labels() or '-'}, "
                    f"headers={target_auth.header_names() or '-'}, "
                    f"cookie={target_auth.cookie is not None}, "
                    f"bearer={target_auth.bearer is not None}. Values are passed to the "
                    "sandbox by name and never logged.", agent="orchestrator", t=0))
            live_blue = os.environ.get(engines.BLUE_LIVE_ENV_FLAG) == "1"
            if live_blue and not handoff:
                await bc.broadcast(log(
                    "warn",
                    f"ARES_BLUE_LIVE=1, but Blue will not run: {blue_blocker}. "
                    "Red findings will not be handed to Blue.", agent="orchestrator", t=0))
            elif handoff:
                await bc.broadcast(log(
                    "info",
                    "Blue handoff is on: each confirmed finding is passed to Blue once; Blue "
                    "only reads and patches source (no attacks)"
                    + (f", spend cap ${blue_cap:g}." if blue_cap is not None else "."),
                    agent="orchestrator", t=0))
            self._task = asyncio.create_task(
                self._run(engine, red_target, objective_cfg, cap, handoff, blue_cap))
        finally:
            self._reserved = False
        return {
            "run_id": run_id,
            "target": base_url,
            "host": host,
            "vuln_classes": [c.value for c in classes],
            "max_steps": steps,
            "price_cap_usd": cap,
            "model": model,
            "live_blue": live_blue,
            "blue_handoff": handoff,
            "blue_cap_usd": blue_cap,
            # ONLY labels + booleans ever leave the server; secret values never do.
            "auth": (target_auth or TargetAuth()).public(),
        }

    def _choose_engine(self) -> RedEngine:
        """The injected engine (tests), else exactly what the CLI uses."""
        orch = self._orch
        if orch.red_engine_injected:
            return orch.red_engine
        try:
            return engines.build_red_engine()
        except Exception as exc:  # noqa: BLE001 - surface as a clean refusal
            raise LiveRunError(
                409, "engine_unavailable", f"could not build the Red engine: {exc}") from exc

    # -------------------------------- run --------------------------------- #
    def _ms(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)

    async def _run(
        self, engine: RedEngine, target: Target, objective: Objective, cap: float,
        handoff: bool, blue_cap: float | None,
    ) -> None:
        orch = self._orch
        heartbeat = asyncio.create_task(self._heartbeat())
        try:
            with _price_cap_env(cap):
                orch.red_engine = engine
                await orch.run_red_live(
                    target, objective, hand_to_blue=handoff, blue_cap_usd=blue_cap)
            self._state = "done"
        except asyncio.CancelledError:
            if not self._abort_requested:
                raise  # not ours (event-loop shutdown): let it propagate
            await self._finish_aborted()
        except Exception:  # noqa: BLE001 - run_red_live already logged the error + idle state
            self._state = "error"
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
            orch.broadcaster.record_to(None)

    async def _finish_aborted(self) -> None:
        self._state = "aborted"
        bc, t = self._orch.broadcaster, self._ms()
        await bc.broadcast(log(
            "warn", "Live Red run aborted by the operator: the sandbox was stopped and the "
            "run's results were discarded.", agent="orchestrator", t=t))
        await bc.broadcast(agent_status("red", "idle", t=t))
        await bc.broadcast(run_state("idle", t=t))

    async def _heartbeat(self) -> None:
        """Tell the console the (blocking) agent is still working, if no step says so."""
        while True:
            await asyncio.sleep(self._heartbeat_s)
            if time.monotonic() - self._orch.last_step_at < self._heartbeat_s:
                continue  # a step arrived in this window: that is the sign of life
            elapsed = int(time.monotonic() - self._t0)
            await self._orch.broadcaster.broadcast(agent_status(
                "red", "tool", activity=f"Red agent working in the sandbox ({elapsed}s elapsed)",
                t=elapsed * 1000))

    # ------------------------------- abort -------------------------------- #
    async def abort(self) -> dict[str, object]:
        """Stop the live run: kill the sandbox, cancel the run. Raises 409 if none is active."""
        task = self._task
        if not self.active:
            raise LiveRunError(409, "no_live_run", "no live run is active")
        if task is None or task.done():
            raise LiveRunError(409, "run_starting", "the live run is still starting; try again")
        self._abort_requested = True
        await self._orch.broadcaster.broadcast(log(
            "warn", "Stop requested: stopping the Red sandbox.", agent="orchestrator",
            t=self._ms()))
        self._orch.stop_blue()  # no further Blue model call (an in-flight one finishes)
        engine_abort = getattr(self._engine, "abort", None)
        if callable(engine_abort):
            # Blocking (it retries `docker kill` until the container is gone): off-loop,
            # and not awaited, so the stop request returns promptly.
            fut = asyncio.get_running_loop().run_in_executor(None, engine_abort)
            self._background.add(fut)
            fut.add_done_callback(self._background.discard)
            fut.add_done_callback(lambda f: f.cancelled() or f.exception())
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        if self._state == "running":  # cancelled before _run ever started: finish it here
            await self._finish_aborted()
            self._orch.broadcaster.record_to(None)
        return {"run_id": self._run_id, "state": self._state}

    async def shutdown(self) -> None:
        """Server shutdown: never leave a paid sandbox container running."""
        if self.active and self._task is not None and not self._task.done():
            with suppress(LiveRunError):
                await self.abort()
