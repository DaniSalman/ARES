"""The optional ``retest`` tool (task 3.11).

Spec "Uniform arm protocol": ``retest`` re-runs only the case's original
single-target PoC, through ``GuardedRunner``, against the arm's current workspace
build and returns only the three-state result. It returns no payload, stdout or
evidence, never runs a PoC variant or any other oracle (F6 stays a holdout),
counts as one tool call, and is refused beyond ``max_retest_calls`` without
running the PoC. Runs with ``retest`` on are labelled ``oracle-feedback``.

The workspace is arm-modified code, so the tool requires a sandbox execution
backend (:mod:`ares.eval.blue.backend`): it refuses to be built, and refuses
every call, with :class:`~ares.eval.blue.backend.ProvenanceError` otherwise.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from ares.eval.blue.backend import require_backend
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.oracles import OracleExecutor, UnsupportedCaseError
from ares.eval.blue.protocol import Budget, PocResult, Usage
from ares.eval.blue.services import PortBusyError
from ares.eval.blue.workspace import SKIP_DIRS, WorkspaceError, copy_tree
from ares.scope import ScopeError


def _require(executor: OracleExecutor, case: BlueCase) -> None:
    """The per-case provenance gate (a compose case needs the compose backend)."""
    gate = getattr(executor, "require", None)
    if gate is not None:
        gate("arm", case)
    else:  # a minimal executor double without the per-case gate
        require_backend("arm", executor.backend)


class RetestRefusedError(RuntimeError):
    """``retest`` was refused (cap reached, or no single-target PoC); nothing ran."""


class RetestTool:
    """One run's ``retest`` tool. Call it with the arm's workspace directory."""

    name = "retest"

    def __init__(self, executor: OracleExecutor, case: BlueCase, budget: Budget) -> None:
        _require(executor, case)
        if not case.oracles.poc:
            raise RetestRefusedError(f"case {case.id} has no single-target PoC")
        self._executor = executor
        self._case = case
        self._cap = budget.max_retest_calls
        self.attempts = 0  # every call, refused or not (each is a tool call)
        self.executed = 0  # calls that ran the PoC
        self.scope_refusals = 0

    @property
    def usage(self) -> Usage:
        """Usage to add to the run: one tool call per attempt; executed calls as retests."""
        return Usage(tool_calls=self.attempts, retest_calls=self.executed)

    def __call__(self, workspace: Path, *, timeout: float | None = None) -> PocResult:
        """Return exactly one of ``reproduced`` / ``not_reproduced`` / ``inconclusive``.

        ``timeout`` (seconds) caps the service start-up and the PoC run.
        """
        _require(self._executor, self._case)
        self.attempts += 1
        if self.executed >= self._cap:
            raise RetestRefusedError(f"retest cap reached ({self._cap} calls)")
        self.executed += 1
        scratch = Path(tempfile.mkdtemp(prefix=f"ares-retest-{self._case.id}-",
                                        dir=self._executor.cfg.work_root))
        try:
            self._executor.scope_check(self._case, scratch)
            build = copy_tree(workspace, scratch / "build", skip=SKIP_DIRS)
            extra = {} if timeout is None else {"timeout": timeout}
            outcome = self._executor.poc_on_build(
                self._case, build, scratch, self._case.oracles.poc or "", "retest",
                provenance="arm", **extra)
            return outcome.result
        except ScopeError:
            self.scope_refusals += 1
            return "inconclusive"
        except (PortBusyError, UnsupportedCaseError, WorkspaceError, OSError):
            return "inconclusive"
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
