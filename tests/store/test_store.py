"""Experiment store ([store] extra; add-agentops-devsecops-deploy 3.3).

Migration round-trip, idempotent import, a changed record refused without
--replace, the experiment window from traces, and the CLI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("alembic")

from sqlalchemy import create_engine, inspect, text  # noqa: E402

from ares.eval.blue.protocol import (  # noqa: E402
    Budget,
    OracleOutcomes,
    PocOutcome,
    RemediationResult,
    RunRecord,
    SuiteOutcome,
    Usage,
)
from ares.eval.blue.trace import NormalizedTrace, TraceEvent  # noqa: E402
from ares.store import StoreConflict  # noqa: E402
from ares.store.db import downgrade, upgrade  # noqa: E402
from ares.store.importer import import_runs  # noqa: E402

BLOCKED = PocOutcome(name="poc", result="not_reproduced", service_reachable=True)
BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900)


def _rec(run_id: str, *, arm: str = "ares-blue-single", trace: str = "",
         **over: Any) -> RunRecord:
    fields: dict[str, Any] = {
        "run_id": run_id, "arm": arm, "case_id": "owasp-001", "corpus": "C-priv",
        "split": "dev", "repetition": int(run_id[-1]), "commit": "c0ffee",
        "model_name": "deepseek/deepseek-chat", "temperature": 0.7,
        "config": f"{arm}/raw@00000001", "budget": BUDGET, "cost_usd": 0.0024,
        "result": RemediationResult(diff="--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
                                    stopped_by="submit", trace_path=trace or None,
                                    usage=Usage(wall_s=14.7)),
        "oracles": OracleOutcomes(patch_produced=True, patch_applies=True, poc=BLOCKED,
                                  suite=SuiteOutcome(), routes_functional=True, service_up=True,
                                  variants=(BLOCKED,)),
    }
    fields.update(over)
    return RunRecord.model_validate(fields)


def _write(path: Path, recs: list[RunRecord]) -> Path:
    path.write_text("".join(r.model_dump_json() + "\n" for r in recs))
    return path


def _url(tmp: Path) -> str:
    return f"sqlite:///{tmp / 'store' / 'ares.db'}"


def _rows(url: str) -> list[tuple[Any, ...]]:
    with create_engine(url).connect() as c:
        return [tuple(r) for r in c.execute(text("SELECT * FROM runs ORDER BY run_id"))]


def test_migration_goes_up_and_down(tmp_path: Path) -> None:
    url = _url(tmp_path)
    upgrade(url)
    names = set(inspect(create_engine(url)).get_table_names())
    assert {"experiments", "runs", "alembic_version"} <= names
    downgrade(url)
    assert set(inspect(create_engine(url)).get_table_names()) <= {"alembic_version"}
    upgrade(url)  # and up again
    assert "runs" in inspect(create_engine(url)).get_table_names()


def test_import_is_idempotent(tmp_path: Path) -> None:
    url = _url(tmp_path)
    runs = _write(tmp_path / "runs.jsonl", [_rec("r0"), _rec("r1"),
                                            _rec("r2", arm="ares-blue-phased")])
    first = import_runs(runs, url)
    assert (first.added, first.unchanged, first.replaced, first.experiments) == (3, 0, 0, 2)
    before = _rows(url)
    second = import_runs(runs, url)
    assert (second.added, second.unchanged, second.replaced) == (0, 3, 0)
    assert _rows(url) == before
    with create_engine(url).connect() as c:
        assert c.execute(text("SELECT count(*) FROM experiments")).scalar() == 2
        row = c.execute(text("SELECT record_json, strict_fix, stopped_by, wall_s "
                             "FROM runs WHERE run_id='r0'")).one()
    assert row[0] == runs.read_text().splitlines()[0]  # byte-for-byte
    assert row[1] == 1 and row[2] == "submit" and row[3] == pytest.approx(14.7)


def test_a_changed_record_is_refused_without_replace(tmp_path: Path) -> None:
    url = _url(tmp_path)
    import_runs(_write(tmp_path / "a.jsonl", [_rec("r0"), _rec("r1")]), url)
    before = _rows(url)
    changed = _write(tmp_path / "b.jsonl", [_rec("r0", cost_usd=0.5), _rec("r2")])
    with pytest.raises(StoreConflict, match="1 stored run"):
        import_runs(changed, url)
    assert _rows(url) == before  # nothing written, r2 included
    res = import_runs(changed, url, replace=True)
    assert (res.added, res.replaced) == (1, 1)
    with create_engine(url).connect() as c:
        assert c.execute(text("SELECT cost_usd FROM runs WHERE run_id='r0'")).scalar() == 0.5


def test_experiment_window_comes_from_the_traces(tmp_path: Path) -> None:
    (tmp_path / "traces").mkdir()
    NormalizedTrace(run_id="r0", arm="a", events=(
        TraceEvent(step=0, ts=100.0, duration_s=2.0, kind="llm_call"),
        TraceEvent(step=1, ts=105.0, duration_s=1.5, kind="llm_call"))).write(
        tmp_path / "traces" / "r0.jsonl")
    url = _url(tmp_path)
    # A path recorded under another working directory still resolves by name.
    import_runs(_write(tmp_path / "runs.jsonl", [
        _rec("r0", trace="/elsewhere/traces/r0.jsonl"), _rec("r1")]), url)
    with create_engine(url).connect() as c:
        window = c.execute(text("SELECT started_at, finished_at FROM experiments")).one()
    assert tuple(window) == (100.0, 106.5)


def test_cli_db_upgrade_and_import(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.cli import main

    url = _url(tmp_path)
    monkeypatch.setenv("ARES_STORE_URL", url)
    assert main(["db", "upgrade"]) == 0
    runs = _write(tmp_path / "runs.jsonl", [_rec("r0")])
    capsys.readouterr()
    assert main(["db", "import", str(runs)]) == 0
    assert json.loads(capsys.readouterr().out)["added"] == 1
    assert main(["db", "import", str(runs)]) == 0
    assert json.loads(capsys.readouterr().out) == {"added": 0, "unchanged": 1,
                                                   "replaced": 0, "experiments": 1}
    _write(runs, [_rec("r0", cost_usd=9.0)])
    assert main(["db", "import", str(runs)]) == 3
    assert "--replace" in capsys.readouterr().err
    assert main(["db", "import", str(runs), "--replace"]) == 0
    assert main(["db", "import", str(tmp_path / "missing.jsonl")]) == 2
