"""The ARES Blue arms (explore-blue-architectures section 4).

Each arm is a :class:`~ares.eval.blue.protocol.BlueSystem` built from
:class:`~ares.blue.arms.base.ArmDeps`. Only this layer differs between
architectures; the loop, prompts and tools are shared (design §1).
:func:`build_arm` builds the arm a :class:`~ares.blue.config.BlueConfig` names
(the comment policy and the arm's own knobs come from the config).
"""

from __future__ import annotations

from dataclasses import replace

from ares.blue.arms.base import ArmDeps
from ares.blue.arms.phased import PhasedArm
from ares.blue.arms.sample import SampleArm
from ares.blue.arms.single import SingleArm
from ares.blue.arms.sweep import SweepArm
from ares.blue.config import BlueConfig
from ares.eval.blue.protocol import BlueSystem
from ares.tooling.runner import GuardedRunner

ArmSystem = SingleArm | PhasedArm | SweepArm | SampleArm


def build_arm(config: BlueConfig, deps: ArmDeps,
              git_runner: GuardedRunner | None = None) -> BlueSystem:
    """The arm ``config.arm``, with ``config.comment_policy`` and its knobs."""
    deps = replace(deps, comment_policy=config.comment_policy)
    arm: ArmSystem
    if config.arm == "ares-blue-single":
        arm = SingleArm(deps)
    elif config.arm == "ares-blue-phased":
        arm = PhasedArm(deps, max_loopbacks=config.max_loopbacks)
    elif config.arm == "ares-blue-sweep":
        arm = SweepArm(deps, max_loopbacks=config.max_loopbacks)
    else:
        arm = SampleArm(deps, n=config.sample_n, reserve=config.ranker_reserve,
                        git_runner=git_runner)
    return arm


__all__ = ["ArmDeps", "PhasedArm", "SampleArm", "SingleArm", "SweepArm", "build_arm"]
