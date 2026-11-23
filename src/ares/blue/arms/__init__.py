"""The ARES Blue arms (explore-blue-architectures section 4).

Each arm is a :class:`~ares.eval.blue.protocol.BlueSystem` built from
:class:`~ares.blue.arms.base.ArmDeps`. Only this layer differs between
architectures; the loop, prompts and tools are shared (design §1).
"""

from __future__ import annotations

from ares.blue.arms.base import ArmDeps
from ares.blue.arms.phased import PhasedArm
from ares.blue.arms.sample import SampleArm
from ares.blue.arms.single import SingleArm
from ares.blue.arms.sweep import SweepArm

__all__ = ["ArmDeps", "PhasedArm", "SampleArm", "SingleArm", "SweepArm"]
