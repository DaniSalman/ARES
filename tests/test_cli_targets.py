"""CLI target resolution for `run-red` (lab001 + juice-shop), no live server needed.

These drive the CLI with a model that immediately stops (no tool call), so no command
reaches any target and no network is used — they exercise target resolution, identity
parsing, and that the run seeds the knowledge graph.
"""

import json

import pytest

import ares.cli as cli
from ares.red.graph import Store
from ares.red.graph.types import NodeKind
from ares.red.model import ModelReply


class _StopClient:
    def complete(self, messages, tools):  # noqa: ARG002 - fake ignores inputs
        return ModelReply(text="stop", tool_call=None)


def test_parse_identities_wraps_bearer() -> None:
    ids = cli._parse_identities(["alice=tokA", "bob=Bearer tokB"])
    assert ids[0].label == "alice"
    assert ids[0].header_value == "Bearer tokA"
    assert ids[1].header_value == "Bearer tokB"  # already-prefixed token kept as-is


def test_parse_identities_rejects_malformed() -> None:
    with pytest.raises(ValueError, match="label=token"):
        cli._parse_identities(["noequals"])


def test_run_red_unknown_target_errors(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_build_client", lambda: _StopClient())
    rc = cli.main(
        ["run-red", "--target", "nope", "--engine", "sdk",
         "--trace", str(tmp_path / "t.jsonl"), "--out", str(tmp_path / "f.json")]
    )
    assert rc == 2


def test_run_red_juice_shop_resolves_and_seeds_graph(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_build_client", lambda: _StopClient())
    graph = tmp_path / "run.db"
    rc = cli.main(
        [
            "run-red", "--target", "juice-shop", "--engine", "sdk",
            "--base-url", "http://127.0.0.1:3000",
            "--identity", "alice=jwtA", "--identity", "bob=jwtB",
            "--graph", str(graph),
            "--trace", str(tmp_path / "t.jsonl"), "--out", str(tmp_path / "f.json"),
            "--max-steps", "2",
        ]
    )
    assert rc == 0
    # The model stopped immediately, so no findings — but the run seeded the graph.
    assert json.loads((tmp_path / "f.json").read_text(encoding="utf-8")) == []
    with Store(str(graph)) as store:
        task_ids = [
            r[0] for r in store._conn.execute("SELECT DISTINCT task_id FROM exploration_nodes")
        ]
        assert task_ids
        goals = store.nodes_by_kind(task_ids[0], NodeKind.GOAL)
        facts = store.nodes_by_kind(task_ids[0], NodeKind.FACT)
        assert any("127.0.0.1:3000" in (g["label"] or "") for g in goals)
        assert any(f["state"] == "origin" for f in facts)  # the grounding seed
