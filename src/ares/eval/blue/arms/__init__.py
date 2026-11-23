"""The arm registry (task 5.2).

Every system under test is a :class:`~ares.eval.blue.protocol.BlueSystem`,
registered here by name and built from an :class:`ArmContext` (the same model,
sandbox and settings for every arm in a comparison; spec "Uniform arm
protocol"). The stub ``ares-blue-single`` is registered here; the real ARES arms
are registered by ``explore-blue-architectures`` task 5.2, and the baseline by
task 5.1a.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ares.eval.blue.protocol import BlueSystem
from ares.eval.blue.sandbox import Sandbox


@dataclass(frozen=True)
class ArmContext:
    """What every arm in one comparison is built from (identical across arms)."""

    model_name: str = ""
    # Sampling temperature, identical for every arm (set from RunConfig.temperature).
    # The default 0.0 is provisional: the final value is a pending team decision.
    temperature: float = 0.0
    sandbox_for: Callable[[Path], Sandbox] | None = None  # workspace -> started sandbox
    settings: dict[str, Any] = field(default_factory=dict)


ArmFactory = Callable[[ArmContext], BlueSystem]
_REGISTRY: dict[str, ArmFactory] = {}


class UnknownArmError(KeyError):
    """No arm is registered under that name."""


def register(name: str, factory: ArmFactory, *, replace: bool = False) -> None:
    """Register an arm factory; a name is registered once unless ``replace`` is set."""
    if name in _REGISTRY and not replace:
        raise ValueError(f"arm {name!r} is already registered")
    _REGISTRY[name] = factory


def arm_names() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))


def get_arm(name: str, context: ArmContext | None = None) -> BlueSystem:
    """Build the arm ``name``; its ``name`` attribute must match the registry name."""
    try:
        factory = _REGISTRY[name]
    except KeyError as exc:
        raise UnknownArmError(f"unknown arm {name!r}; registered: {arm_names()}") from exc
    arm = factory(context or ArmContext())
    if not isinstance(arm, BlueSystem) or arm.name != name:
        raise TypeError(f"factory for {name!r} did not build a BlueSystem named {name!r}")
    return arm


def _register_builtin() -> None:
    from ares.eval.blue.arms.ares_single import NAME, AresBlueSingleStub

    register(NAME, lambda ctx: AresBlueSingleStub(sandbox_for=ctx.sandbox_for))


_register_builtin()
