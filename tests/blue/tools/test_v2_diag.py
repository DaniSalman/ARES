"""The v2 diagnostics collector and note (task 1.3): shape, counters, no schema change."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from ares.blue.arms.base import artefact_note
from ares.blue.tools.v2_diag import GRAPH_QUERY_KINDS, LIMIT_KINDS, V2Diagnostics
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Budget, RemediationResult, RemediationTask, RunRecord

SNAPSHOT = REPO_ROOT / "tests" / "blue" / "fixtures" / "protocol_schema_snapshot.json"


def _body(note: str) -> dict:  # type: ignore[type-arg]
    head, _, rest = note.partition("\n")
    assert head == "[ARES v2 diagnostics]"
    return json.loads(rest)


def test_a_fresh_collector_has_the_documented_shape() -> None:
    data = _body(V2Diagnostics().note())
    assert set(data) == {"guard", "noop_edits_rejected", "read_many", "graph", "repo_map",
                         "limit_stop", "tuning"}
    assert data["tuning"]["context"]["compactions"] == 0
    assert data["tuning"]["finish"] == {"refusals": 0, "files_stripped": 0,
                                        "skip_markers_refused": 0}
    assert data["tuning"]["graph_gate"] == {"refusals": 0}
    assert data["tuning"]["progress_nudge"] == {"nudges": 0}
    assert data["guard"] == {"repeat": 0, "family": 0, "run_tests_unsupported": 0,
                             "internal_errors": 0}
    assert data["read_many"] == {"calls": 0, "items": 0}
    assert data["graph"]["queries"] == dict.fromkeys(GRAPH_QUERY_KINDS, 0)
    assert data["graph"]["status"] == "off" and data["limit_stop"] is None
    assert data["repo_map"] is False


def test_the_sweep_arm_adds_its_four_fields() -> None:
    data = _body(V2Diagnostics(sweep=True).note())
    assert data["phase_exit_rejections"] == 0 and data["sweep_queries"] == 0
    assert data["auto_triaged"] == 0
    assert data["resolved_elsewhere"] == {"accepted": 0, "refused": 0}


def test_counters_count_and_the_note_reports_them() -> None:
    d = V2Diagnostics(sweep=True)
    d.guard_hit("repeat")
    d.guard_hit("repeat")
    d.guard_hit("family")
    d.guard_hit("run_tests_unsupported")
    d.guard_error()
    d.noop_edits_rejected += 1
    d.read_many(3)
    d.read_many(2)
    d.graph_query("siblings")
    d.graph_query("find")
    d.graph_query("find")
    d.set_graph({"status": "ok", "graph_digest": "abc", "nodes": {"route": 2}})
    d.repo_map = True
    d.set_limit_stop("time")
    d.phase_exit_rejections = 2
    d.sweep_queries, d.auto_triaged = 4, 1
    d.resolved_accepted, d.resolved_refused = 1, 3
    data = _body(d.note())
    assert data["guard"] == {"repeat": 2, "family": 1, "run_tests_unsupported": 1,
                             "internal_errors": 1}
    assert data["noop_edits_rejected"] == 1
    assert data["read_many"] == {"calls": 2, "items": 5}
    assert data["graph"]["queries"]["find"] == 2 and data["graph"]["queries"]["siblings"] == 1
    assert data["graph"]["graph_digest"] == "abc" and data["graph"]["nodes"] == {"route": 2}
    assert data["repo_map"] is True and data["limit_stop"] == "time"
    assert data["resolved_elsewhere"] == {"accepted": 1, "refused": 3}


def test_the_note_has_the_same_format_as_the_other_harness_notes() -> None:
    d = V2Diagnostics()
    assert d.note() == artefact_note("v2 diagnostics", d.as_dict())


def test_unknown_kinds_are_refused() -> None:
    d = V2Diagnostics()
    for call, arg in ((d.guard_hit, "nope"), (d.graph_query, "nope"), (d.set_limit_stop, "x")):
        with pytest.raises(ValueError):
            call(arg)
    for kind in LIMIT_KINDS:
        d.set_limit_stop(kind)
    d.set_limit_stop(None)


def test_span_attributes_carry_the_same_facts_flat() -> None:
    d = V2Diagnostics(sweep=True)
    d.guard_hit("repeat")
    d.graph_query("outline")
    d.set_graph({"status": "partial", "extractors": {"python": "ast"}})
    attrs = d.span_attributes()
    assert attrs["ares.v2.guard.repeat"] == 1
    assert attrs["ares.v2.graph.status"] == "partial"
    assert attrs["ares.v2.graph.extractors.python"] == "ast"
    assert attrs["ares.v2.graph.queries.outline"] == 1
    assert attrs["ares.v2.limit_stop"] == "" and attrs["ares.v2.resolved_elsewhere.accepted"] == 0
    assert all(k.startswith("ares.v2.") for k in attrs)
    assert all(isinstance(v, str | int | float | bool) for v in attrs.values())


def _schema(model: type) -> dict:  # type: ignore[type-arg]
    text = json.dumps(model.model_json_schema(), sort_keys=True, separators=(",", ":"))  # type: ignore[attr-defined]
    return {"fields": sorted(model.model_fields), "schema_sha256": hashlib.sha256(  # type: ignore[attr-defined]
        text.encode()).hexdigest()}


@pytest.mark.parametrize("model", [RemediationResult, RunRecord, RemediationTask, Budget])
def test_no_protocol_model_gained_or_lost_a_field(model: type) -> None:  # type: ignore[type-arg]
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert _schema(model) == snap[model.__name__]


def test_the_note_travels_in_harness_notes_not_in_the_result_schema() -> None:
    result = RemediationResult(diff="", harness_notes=(V2Diagnostics().note(),))
    assert "v2 diagnostics" in result.harness_notes[0]
    assert "v2" not in " ".join(RemediationResult.model_fields)
    assert Path(SNAPSHOT).is_file()
