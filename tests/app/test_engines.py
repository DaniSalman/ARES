"""The deferred engine stubs satisfy the interfaces but execute nothing."""

from __future__ import annotations

import pytest

from ares.app.engines import (
    BlueEngine,
    OfflineBlueEngine,
    OfflineRedEngine,
    RedEngine,
)
from ares.findings import Finding, Verdict, VulnClass
from ares.red.engine import Objective, Target


def test_offline_engines_implement_their_protocols() -> None:
    red: RedEngine = OfflineRedEngine()
    blue: BlueEngine = OfflineBlueEngine()
    assert hasattr(red, "run") and hasattr(blue, "remediate")


def test_calling_the_offline_engines_raises_deferred() -> None:
    target = Target(base_url="http://127.0.0.1:3000", host="127.0.0.1")
    with pytest.raises(NotImplementedError, match="real loop deferred"):
        OfflineRedEngine().run(target, Objective(vuln_classes=(VulnClass.SSRF,)))
    finding = Finding(
        id="F-1", title="t", vuln_class=VulnClass.SSRF,
        target="http://127.0.0.1:3000", verdict=Verdict.NEEDS_VALIDATION,
    )
    with pytest.raises(NotImplementedError, match="real loop deferred"):
        OfflineBlueEngine().remediate(target, finding)
