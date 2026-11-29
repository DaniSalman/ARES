"""Builds the v2 arms from a :class:`~ares.blue.config.V2Config` (task 1.4).

``build_v2_arm`` is the single construction point the arm registry
(``ares.eval.blue.arms``) calls, so ``ares eval blue --arms ares-blue-v2`` reaches it. Until
tasks 5.1 and 5.4 land, the arms it returns raise ``NotBuiltError`` on ``remediate``: they
exist so the names are registered and selectable and the registry tests can pin them.
"""

from __future__ import annotations

from dataclasses import replace

from ares.blue.arms.base import ArmDeps
from ares.blue.config import V2Config
from ares.eval.blue.protocol import BlueSystem, RemediationResult, RemediationTask


class NotBuiltError(NotImplementedError):
    """A v2 arm that is registered but not implemented yet."""


class _NotBuilt:
    def __init__(self, name: str, task: str) -> None:
        self.name = name
        self._task = task

    def remediate(self, task: RemediationTask) -> RemediationResult:
        raise NotBuiltError(f"{self.name}: not built (openspec add-blue-v2-budget-efficiency "
                            f"task {self._task})")


def build_v2_arm(config: V2Config, deps: ArmDeps) -> BlueSystem:
    """The v2 arm ``config.arm`` with ``config.comment_policy`` and its knobs."""
    deps = replace(deps, comment_policy=config.comment_policy)
    del deps  # the stubs use no deps; the real arms (tasks 5.1, 5.4) do
    if config.arm == "ares-blue-v2":
        return _NotBuilt(config.arm, "5.1")
    return _NotBuilt(config.arm, "5.4")
