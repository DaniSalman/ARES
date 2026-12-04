"""Factories for synthetic RunRecords and BlueCases (metric tests, section 2)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from ares.eval.blue.cases import BlueCase
from ares.eval.blue.protocol import (
    OracleOutcomes,
    PocOutcome,
    RemediationResult,
    RunRecord,
    SuiteOutcome,
)


def blocked(name: str = "poc") -> PocOutcome:
    """A PoC run that returned not_reproduced with the service reachable."""
    return PocOutcome(name=name, result="not_reproduced", service_reachable=True)


def reproduced(name: str = "poc") -> PocOutcome:
    """A PoC run that still reproduces."""
    return PocOutcome(name=name, result="reproduced", service_reachable=True)


RecordFactory = Callable[..., RunRecord]
CaseFactory = Callable[..., BlueCase]


def _record(
    run_id: str = "r0",
    *,
    case_id: str = "c1",
    corpus: str = "C-pub",
    diff: str = "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-a\n+b\n",
    result: dict[str, Any] | None = None,
    **over: Any,
) -> RunRecord:
    """A strict-fix run unless overridden. ``oracles`` keys override field by field."""
    oracles: dict[str, Any] = {
        "patch_produced": True,
        "patch_applies": True,
        "poc": blocked(),
        "suite": SuiteOutcome(),
        "routes_functional": True,
        "service_up": True,
        "variants": (blocked("v1"), blocked("v2")),
    }
    oracles.update(over.pop("oracles", {}))
    fields: dict[str, Any] = {
        "run_id": run_id,
        "arm": "arm-x",
        "case_id": case_id,
        "corpus": corpus,
        "split": "dev",
        "repetition": 0,
        "commit": "c0ffee",
        "exposure_tier": "unseen",
        "result": RemediationResult(diff=diff, **(result or {})),
        "oracles": OracleOutcomes(**oracles),
    }
    fields.update(over)
    return RunRecord.model_validate(fields)


def _case(case_id: str = "c1", **over: Any) -> BlueCase:
    data: dict[str, Any] = {
        "id": case_id,
        "base": "001",
        "corpus": "C-pub",
        "split": "dev",
        "source": "cases/c1/src",
        "report": {"blind": "b", "full": "f"},
        "ground_truth": {
            "sinks": [{"file": "app.js", "start": 10, "end": 14, "symbol": "getOrder"}],
            "reference_fix": "cases/c1/fix.patch",
        },
        "oracles": {
            "poc": "p.py",
            "poc_variants": ["v.py"],
            "functional": {"GET /o": "t.py"},
            "health": {},
        },
        "route_map": {"GET /o": {"file": "app.js", "symbol": "getOrder"}},
        "protected_paths": ["package.json"],
    }
    data.update(over)
    return BlueCase.model_validate(data)


@pytest.fixture
def make_record() -> RecordFactory:
    return _record


@pytest.fixture
def make_case() -> CaseFactory:
    return _case
