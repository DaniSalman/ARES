"""Builds the v2 arms from a :class:`~ares.blue.config.V2Config` (tasks 1.4, 5.1, 5.4).

``build_v2_arm`` is the single construction point the arm registry (``ares.eval.blue.arms``)
calls, so ``ares eval blue --arms ares-blue-v2`` reaches it.
"""

from __future__ import annotations

from dataclasses import replace

from ares.blue.arms.base import ArmDeps
from ares.blue.config import V2Config, V21Config, V22Config
from ares.eval.blue.protocol import BlueSystem


def build_v2_arm(config: V2Config, deps: ArmDeps) -> BlueSystem:
    """The v2 arm ``config.arm`` with ``config.comment_policy`` and its knobs."""
    deps = replace(deps, comment_policy=config.comment_policy)
    if isinstance(config, V21Config):
        if config.arm == "ares-blue-v21":
            from ares.blue.arms.v21 import V21Arm

            return V21Arm(deps, config)
        from ares.blue.arms.v21_sweep import V21SweepArm

        return V21SweepArm(deps, config)
    if isinstance(config, V22Config):
        if config.arm == "ares-blue-v22":
            from ares.blue.arms.v22 import V22Arm

            return V22Arm(deps, config)
        from ares.blue.arms.v22_sweep import V22SweepArm

        return V22SweepArm(deps, config)
    if config.arm == "ares-blue-v2":
        from ares.blue.arms.v2 import V2Arm

        return V2Arm(deps, config)
    from ares.blue.arms.v2_sweep import V2SweepArm

    return V2SweepArm(deps, config)
