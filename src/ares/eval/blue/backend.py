"""Execution backends and the provenance rule (spec "Scope-guarded evaluation execution").

Code derived from an arm's diff (the patched build, its PoC runs, the arm's
emitted tests, a ``retest`` of the arm's workspace) is untrusted: it may run ONLY
on a :class:`SandboxBackend`. The :class:`HostBackend` is allowed only for
team-authored artefacts: the pristine vulnerable source, the empty diff, the
reference fix, and oracle self-validation.

The rule is structural. Every oracle entry point takes a ``provenance``
(``arm`` | ``reference``), and :func:`require_backend` raises
:class:`ProvenanceError` before anything is spawned when ``provenance="arm"``
meets a backend that is not a :class:`SandboxBackend` subclass.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ares.tooling.runner import GuardedRunner

Provenance = Literal["arm", "reference"]
PROVENANCES: tuple[str, ...] = ("arm", "reference")


class ProvenanceError(RuntimeError):
    """Arm-derived code was about to run outside the sandbox."""


class ExecutionBackend(ABC):
    """Where oracle processes run. ``runner`` spawns them (always scope-checked)."""

    kind: str
    runner: GuardedRunner

    def prepare(self, assets: Sequence[Path]) -> None:  # noqa: B027 - optional hook
        """Start a fresh execution environment that can see only ``assets`` (plus the
        work root). The host has nothing to reset (team-authored artefacts only)."""


@dataclass
class HostBackend(ExecutionBackend):
    """The evaluator host. Team-authored artefacts only (see module docstring)."""

    runner: GuardedRunner
    kind: str = "host"


class SandboxBackend(ExecutionBackend):
    """Base class of every sandbox backend; only its subclasses may run arm code.

    The container backend (task 3.8) subclasses it. Its ``runner`` executes
    inside the arm sandbox (``--network none``, protected paths read-only).
    """

    kind = "sandbox"

    def __init__(self, runner: GuardedRunner) -> None:
        self.runner = runner

    @abstractmethod
    def describe(self) -> str:
        """A one-line description recorded with the run (runtime, image)."""


class ComposeBackend(SandboxBackend):
    """Marker base of the multi-container (compose) sandbox backend.

    Change ``add-compose-sandbox-backend``: ``arm`` provenance on a compose case
    is accepted ONLY by a subclass of this class
    (:class:`~ares.eval.blue.compose.ComposeSandboxBackend`). Its ``runner`` is the
    host runner (restricted to the container runtime, ``git apply`` and the
    case's team-authored oracles), because arm-derived code runs inside the
    compose stack, not in the runner; so the single-container executor must
    never be given one for ``arm`` provenance.
    """

    kind = "compose-sandbox"


def require_backend(provenance: Provenance, backend: ExecutionBackend, *,
                    compose: bool = False) -> None:
    """Raise :class:`ProvenanceError` unless ``backend`` may run ``provenance`` code.

    ``compose`` says whether the caller runs a multi-container (compose) case:

    - ``arm`` on a compose case needs a :class:`ComposeBackend`; every other
      backend (host, single-container sandbox, test doubles) is refused;
    - ``arm`` on a single-container case needs a :class:`SandboxBackend` that is
      NOT a :class:`ComposeBackend` (whose runner is the host's).
    """
    if provenance not in PROVENANCES:
        raise ValueError(f"unknown provenance {provenance!r}")
    if provenance != "arm":
        return
    if compose:
        if not isinstance(backend, ComposeBackend):
            raise ProvenanceError(
                "arm-derived code of a compose case may run only on the compose sandbox "
                f"backend, not {backend.kind!r} (nothing was started)")
        return
    if not isinstance(backend, SandboxBackend):
        raise ProvenanceError(
            f"arm-derived code may run only on a sandbox backend, not {backend.kind!r} "
            "(nothing was started)"
        )
    if isinstance(backend, ComposeBackend):
        raise ProvenanceError(
            "the compose sandbox backend runs only compose cases; a single-container "
            "case's arm-derived code would run on its host runner (nothing was started)")
