"""The ONE place v2 reaches the target: an adapter over the committed v1 action bodies.

Design D3 (openspec ``add-v2-planner-engine``): v2 reuses v1's scope-checked HTTP exchange,
the ``GuardedRunner`` shell path and the confirmer-backed finding submission UNCHANGED, so
there is a single security-critical implementation and both benchmark arms act identically.
Every target-touching call passes the scope guard before any connection is made (rule 1);
only the confirmer can mark a finding ``confirmed`` (rule 2). When ADR-0020 lands, its
preflight/strict identity resolution is swapped in here and nowhere else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ares.findings import Finding, ReplayIdentity, Verdict
from ares.red.confirm import confirm
from ares.red.engine import Target
from ares.red.graph.redaction import redact_graph_text
from ares.red.http_tool import Exchange, http_exchange
from ares.red.sdk_engine import _emit_finding_body, _identity_by_label, _run_command_body
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

__all__ = ["ActionResult", "TargetActions", "V1Actions"]


@dataclass(frozen=True)
class ActionResult:
    """``status`` is ``ok`` / ``refused`` (scope or RoE) / ``error`` (infrastructure)."""

    status: str
    text: str
    exchange: Exchange | None = None


class TargetActions:
    """Interface the worker uses; tests substitute a fake."""

    def http(self, method: str, url: str, identity: str = "") -> ActionResult:
        raise NotImplementedError

    def command(self, command: str, target: str) -> ActionResult:
        raise NotImplementedError

    def emit_finding(self, collector: list[Finding], **kwargs: str) -> Finding:
        raise NotImplementedError


class V1Actions(TargetActions):
    def __init__(
        self,
        target: Target,
        identities: list[ReplayIdentity],
        runner: GuardedRunner,
        confirmer: Callable[[Finding, Target], Verdict] = confirm,
    ) -> None:
        self.target = target
        self.identities = identities
        self.runner = runner
        self.confirmer = confirmer

    def http(self, method: str, url: str, identity: str = "") -> ActionResult:
        ident = _identity_by_label(identity, self.identities) if identity else None
        try:
            exchange = http_exchange(method, url, ident)
        except ScopeError as exc:
            return ActionResult("refused", f"REFUSED (out of scope): {exc}")
        except ValueError as exc:  # a forbidden (write) method — RoE §4
            return ActionResult("refused", f"REFUSED: {exc}")
        except Exception as exc:  # noqa: BLE001 - network failure is infrastructure, not evidence
            return ActionResult("error", f"ERROR (request failed): {type(exc).__name__}")
        return ActionResult("ok", redact_graph_text(exchange.summary()), exchange)

    def command(self, command: str, target: str) -> ActionResult:
        try:
            out = _run_command_body(self.runner, command, target)
        except Exception as exc:  # noqa: BLE001 - spawn failure is infrastructure
            return ActionResult("error", f"ERROR (command failed): {type(exc).__name__}")
        status = "refused" if out.startswith("REFUSED") else "ok"
        return ActionResult(status, redact_graph_text(out))

    def emit_finding(self, collector: list[Finding], **kwargs: str) -> Finding:
        _emit_finding_body(
            self.target, self.identities, self.confirmer, collector, **kwargs  # type: ignore[arg-type]
        )
        return collector[-1]
