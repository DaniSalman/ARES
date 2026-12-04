"""The arm registry (task 5.2).

Every system under test is a :class:`~ares.eval.blue.protocol.BlueSystem`,
registered here by name and built from an :class:`ArmContext` (the same model,
sandbox and settings for every arm in a comparison; spec "Uniform arm
protocol"). Registered here: the real ARES arms ``ares-blue-single``,
``ares-blue-phased``, ``ares-blue-sweep`` and ``ares-blue-sample``
(``explore-blue-architectures`` task 5.2) and the model-free stub
``ares-blue-stub``, and the baseline ``baseline-harness`` (mini-swe-agent, task
5.1a; ``settings["baseline_completion"]`` replaces ``litellm.completion`` in tests).

A real arm is built from the context's model and temperature and from its
``settings``:

- ``blue_configs``: ``{arm name: BlueConfig or YAML path}`` (default: the arm with
  ``comment_policy`` from ``settings["comment_policy"]``, else ``raw``);
- ``llm_factory``: ``(model_name, temperature) -> LLMBackend`` (default:
  ``ChatLiteLLMBackend``);
- ``retest_for``: ``RemediationTask -> RetestTool`` (``run_eval`` provides it when
  ``retest`` is on); ``trace_dir``; ``git_runner`` (the sample ranker's
  ``git apply``).

:func:`config_identity` names the configuration a run used (arm, comment
policy and a short hash of the whole ``BlueConfig``), so re-screens of one arm
under different policies can be told apart in the run records.

The frozen champion ``ares-blue`` (``confirmatory.CHAMPION``) is registered from
``configs/blue/ares-blue.yaml`` only when that file exists; it runs the frozen
config's arm under the name ``ares-blue`` (M2-fix V4).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ares.eval.blue.protocol import (
    SHARED_TEMPERATURE,
    BlueSystem,
    RemediationResult,
    RemediationTask,
)
from ares.eval.blue.sandbox import Sandbox

if TYPE_CHECKING:
    from ares.blue.config import BlueConfig, V2Config, V21Config, V22Config

# the v2 arms (openspec add-blue-v2-budget-efficiency): registered and selectable by name, built
# from a V2Config; NOT champion candidates (select.ARM_ORDER does not list them)
V2_ARMS = ("ares-blue-v2", "ares-blue-v2-sweep")
# Blue v2.1 (2026-11-30): the v2 arms plus the general fixes of the round-3 diagnosis, as arms of
# their own so the round-3 arms stay as they were; built from a V21Config (configs/blue/v21/)
V21_ARMS = ("ares-blue-v21", "ares-blue-v21-sweep")
# Blue v2.2 (2026-12-04): v2 plus four general fixes of a paid-run diagnosis (role text, a narrowed
# same-flaw sweep, one lexical search before the graph-first gate, a root-cause nudge), as arms of
# their own; built from a V22Config (configs/blue/v22/)
V22_ARMS = ("ares-blue-v22", "ares-blue-v22-sweep")
FROZEN_REAL_ARMS = ("ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                    "ares-blue-sample")
REAL_ARMS = (*FROZEN_REAL_ARMS, *V2_ARMS, *V21_ARMS, *V22_ARMS)
# The frozen champion (explore design §5 step 5): registered from this file, and only
# when it exists (it is written by task 6.3 before the eval freeze tag).
CHAMPION_NAME = "ares-blue"
CHAMPION_FILE = Path(__file__).resolve().parents[5] / "configs" / "blue" / "ares-blue.yaml"
_CHAMPION: dict[str, BlueConfig] = {}


@dataclass(frozen=True)
class ArmContext:
    """What every arm in one comparison is built from (identical across arms)."""

    model_name: str = ""
    # Sampling temperature, identical for every arm (set from RunConfig.temperature;
    # pre-registered shared value 0.7).
    temperature: float = SHARED_TEMPERATURE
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


def blue_config(name: str, settings: dict[str, Any]) -> BlueConfig:
    """The ``BlueConfig`` for arm ``name`` from the context settings (see the module doc)."""
    from ares.blue.config import BlueConfig, load_config

    given = (settings.get("blue_configs") or {}).get(name)
    if given is None:
        config = BlueConfig.model_validate(
            {"arm": name, "comment_policy": settings.get("comment_policy", "raw")})
    elif isinstance(given, BlueConfig):
        config = given
    else:
        loaded = load_config(Path(given))
        if not isinstance(loaded, BlueConfig):
            raise ValueError(f"{given}: a v2 config cannot configure the frozen arm {name!r}")
        config = loaded
    if config.arm != name:
        raise ValueError(f"the BlueConfig given for {name!r} is for {config.arm!r}")
    return config


def v2_config(name: str, settings: dict[str, Any]) -> V2Config | V21Config | V22Config:
    """The ``V2Config`` for the v2 arm ``name`` (``settings["blue_configs"]`` or the defaults,
    with ``comment_policy`` from ``settings["comment_policy"]``, else ``raw``); a ``V21Config``
    for a v2.1 arm, a ``V22Config`` for a v2.2 arm."""
    from ares.blue.config import (
        V2Config,
        V21Config,
        V22Config,
        load_v2_config,
        load_v21_config,
        load_v22_config,
    )

    cls: type[V2Config] = V22Config if name in V22_ARMS else (
        V21Config if name in V21_ARMS else V2Config)
    loader = load_v22_config if name in V22_ARMS else (
        load_v21_config if name in V21_ARMS else load_v2_config)
    given = (settings.get("blue_configs") or {}).get(name)
    if given is None:
        config = cls.model_validate(
            {"arm": name, "comment_policy": settings.get("comment_policy", "raw")})
    elif isinstance(given, cls):
        config = given
    else:
        config = loader(Path(given))
    if config.arm != name:
        raise ValueError(f"the V2Config given for {name!r} is for {config.arm!r}")
    return config


def _digest(config: BlueConfig | V2Config | V21Config | V22Config) -> str:
    return hashlib.sha256(config.model_dump_json().encode()).hexdigest()[:8]


def config_identity(name: str, settings: dict[str, Any]) -> str | None:
    """``<arm>/<comment_policy>@<8-hex hash of the BlueConfig>`` for a real arm,
    ``ares-blue=<that of the frozen config>`` for the champion, else None."""
    if name == CHAMPION_NAME and name in _CHAMPION:
        c = _CHAMPION[name]
        return f"{CHAMPION_NAME}={c.arm}/{c.comment_policy}@{_digest(c)}"
    if name in V2_ARMS or name in V21_ARMS or name in V22_ARMS:
        v2 = v2_config(name, settings)
        return f"{name}/{v2.comment_policy}@{_digest(v2)}"
    if name not in REAL_ARMS:
        return None
    config = blue_config(name, settings)
    return f"{name}/{config.comment_policy}@{_digest(config)}"


@dataclass
class _Named:
    """An arm reported under another name (the champion runs as ``ares-blue``)."""

    name: str
    inner: BlueSystem

    def remediate(self, task: RemediationTask) -> RemediationResult:
        return self.inner.remediate(task)


def _real_arm(name: str, fixed: BlueConfig | None = None) -> ArmFactory:
    def factory(ctx: ArmContext) -> BlueSystem:
        from ares.blue.arms import ArmDeps, build_arm
        from ares.blue.loop import LLMBackend

        settings = ctx.settings
        make = settings.get("llm_factory")

        def llm_factory() -> LLMBackend:
            if make is not None:
                backend: LLMBackend = make(ctx.model_name, ctx.temperature)
                return backend
            from ares.blue.llm_litellm import ChatLiteLLMBackend

            return ChatLiteLLMBackend(ctx.model_name, ctx.temperature)

        trace_dir = settings.get("trace_dir")
        deps = ArmDeps(llm_factory=llm_factory, sandbox_for=ctx.sandbox_for,
                       ranker_sandbox_for=settings.get("ranker_sandbox_for"),
                       retest_for=settings.get("retest_for"),
                       trace_dir=Path(trace_dir) if trace_dir is not None else None)
        if name in V2_ARMS or name in V21_ARMS or name in V22_ARMS:
            from ares.blue.arms.v2_build import build_v2_arm

            return build_v2_arm(v2_config(name, settings), deps)
        config = fixed if fixed is not None else blue_config(name, settings)
        arm = build_arm(config, deps, git_runner=settings.get("git_runner"))
        return arm if fixed is None else _Named(name, arm)

    return factory


def register_champion(path: Path = CHAMPION_FILE) -> bool:
    """Register ``ares-blue`` from the frozen champion config, if ``path`` exists."""
    if not path.is_file():
        return False
    from ares.blue.config import BlueConfig, load_config

    config = load_config(path)
    if not isinstance(config, BlueConfig):
        raise ValueError(f"{path}: the champion config must be a frozen-arm BlueConfig")
    _CHAMPION[CHAMPION_NAME] = config
    register(CHAMPION_NAME, _real_arm(CHAMPION_NAME, config), replace=True)
    return True


def _baseline(ctx: ArmContext) -> BlueSystem:
    from ares.eval.blue.arms.baseline import BaselineHarness

    trace_dir = ctx.settings.get("trace_dir")
    return BaselineHarness(ctx.model_name, ctx.temperature, ctx.sandbox_for,
                           completion=ctx.settings.get("baseline_completion"),
                           trace_dir=Path(trace_dir) if trace_dir is not None else None)


def _register_builtin() -> None:
    from ares.eval.blue.arms.ares_single import NAME, AresBlueSingleStub
    from ares.eval.blue.arms.baseline import NAME as BASELINE

    register(NAME, lambda ctx: AresBlueSingleStub(sandbox_for=ctx.sandbox_for))
    register(BASELINE, _baseline)  # mini-swe-agent (the [baseline] extra), imported lazily
    for name in REAL_ARMS:
        register(name, _real_arm(name))
    register_champion()


_register_builtin()
