"""Engine seams for the app — deferred stubs, nothing offensive.

The real Red/Blue agent loop is deferred (owner's call). The app is built
against these interfaces so the loop can drop in later with no change to the
server, orchestrator, or console:

* :class:`ares.red.engine.RedEngine` — the existing Red seam (imported).
* :class:`BlueEngine` — the Blue seam, defined here because the project does not
  have one yet; it mirrors the Red seam's shape (scope-checked inputs in, a
  trace/result out) and is intentionally minimal.

:class:`OfflineRedEngine` and :class:`OfflineBlueEngine` satisfy the protocols
but DO NOT execute anything. If a caller ever invokes them they raise
``NotImplementedError("real loop deferred")`` — a loud, honest placeholder so no
one mistakes the offline app shell for a working agent loop.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Protocol

from ares.red.engine import AttackTrace, Objective, RedEngine, Target  # noqa: F401 (re-export)

if TYPE_CHECKING:
    from ares.findings import Finding

_DEFERRED = "real loop deferred"


class BlueEngine(Protocol):
    """A pluggable Blue-agent implementation (remediation + patch verification).

    Defined here as the Blue counterpart to :class:`ares.red.engine.RedEngine`;
    when the real loop lands this will move beside it. Like the Red seam, a Blue
    engine never gets raw tool access — tools are reached only through
    ``ares.tooling`` (which re-checks scope).
    """

    def remediate(self, target: Target, finding: Finding) -> AttackTrace:
        """Patch ``finding`` on ``target`` and return the trace of the work."""
        ...


class OfflineRedEngine:
    """A :class:`RedEngine` that executes nothing (the loop is deferred).

    # TODO(real-loop): replace with the ratified Red engine (see ADR 0001).
    """

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        raise NotImplementedError(_DEFERRED)


class OfflineBlueEngine:
    """A :class:`BlueEngine` that executes nothing (the loop is deferred).

    # TODO(real-loop): replace with the ratified Blue engine (see ADR 0004).
    """

    def remediate(self, target: Target, finding: Finding) -> AttackTrace:
        raise NotImplementedError(_DEFERRED)


def build_red_engine() -> RedEngine:
    """Return the Red engine selected by the environment.

    The offline default is preserved: unless ``ARES_RED_LIVE=1`` is set
    explicitly, this returns :class:`OfflineRedEngine` (which executes nothing),
    so the CI/offline path never imports ``cai`` or runs anything offensive by
    accident. With ``ARES_RED_LIVE=1`` it returns the live
    :class:`ares.red.cai_engine.CaiRedEngine` (imported lazily).
    """
    if os.environ.get("ARES_RED_LIVE") == "1":
        from ares.red.cai_engine import CaiRedEngine

        return CaiRedEngine()
    return OfflineRedEngine()


BLUE_LIVE_ENV_FLAG = "ARES_BLUE_LIVE"


def default_blue_engine() -> BlueEngine:
    """The Blue engine an app instance uses when none is injected.

    Offline by default: :class:`OfflineBlueEngine` (executes nothing). The real
    :class:`ares.blue.engine.LiveBlueEngine` (paid model calls) is used ONLY when
    ``ARES_BLUE_LIVE=1`` is set explicitly; it is configured from the environment
    (``ARES_MODEL_NAME``, ``ARES_BLUE_SOURCE_DIR``, ``ARES_MAX_SPEND_USD``, and the Blue
    variant ``ARES_BLUE_ARM``: ``ares-blue-v2`` by default, or ``ares-blue-single``) and a
    misconfiguration (including an unknown arm) raises ``BlueEngineConfigError`` rather
    than silently going offline. Imported lazily so the app needs none of the Blue
    dependencies unless the live engine is asked for.
    """
    if os.environ.get(BLUE_LIVE_ENV_FLAG) != "1":
        return OfflineBlueEngine()
    from ares.blue.engine import LiveBlueEngine

    return LiveBlueEngine.from_env()


__all__ = [
    "BLUE_LIVE_ENV_FLAG",
    "AttackTrace",
    "BlueEngine",
    "Objective",
    "OfflineBlueEngine",
    "OfflineRedEngine",
    "RedEngine",
    "Target",
    "build_red_engine",
    "default_blue_engine",
]
