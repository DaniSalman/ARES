"""``graph_query`` ``neighbors`` (task 3.8): adjacent nodes along chosen edge kinds."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from v2fakes import graph_ctx, q, query_tool

from ares.blue.loop import ToolError


def _tool(tmp_path: Path, fixture: str = "csharp"):  # type: ignore[no-untyped-def]
    return query_tool(graph_ctx(tmp_path, fixture=fixture))[0]


def test_a_routes_neighbours_are_its_handler_guards_and_callees(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="neighbors", node="PUT /api/docs/{id}", depth=2).text
    assert out.splitlines()[1].startswith("neighbors of Controllers/DocsController.cs:")
    assert "d1 out routes_to  Controllers/DocsController.cs:" in out and "handler  Update" in out
    assert "d2 out calls  Services/DocService.cs:" in out and "service  Update" in out
    assert "<- Controllers/DocsController.cs:24" in out  # the evidence, path:line
    assert "(" in out and ("syntactic" in out or "lexical" in out)


def test_direction_in_over_calls_is_who_calls_this(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="neighbors", node="DocService.Get", edge_kinds=["calls"],
            direction="in").text
    rows = [ln for ln in out.splitlines() if ln.startswith("d1 in calls")]
    assert {r.split("  ")[1].split(":")[0] for r in rows} == {"Controllers/DocsController.cs"}
    assert len(rows) == 2  # Get and GetPublic
    both = q(tool, kind="neighbors", node="DocService.Get", edge_kinds=["calls"],
             direction="both").text
    assert "d1 in calls" in both and "d1 out calls" in both


def test_edge_kind_filter_and_the_touches_operation(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="neighbors", node="DocRepository.Save", edge_kinds=["touches"]).text
    assert "d1 out touches (write)  Models/Doc.cs:" in out and "entity  Doc" in out
    assert "calls" not in "\n".join(out.splitlines()[2:])


def test_depth_is_bounded_and_deeper_reaches_further(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    one = q(tool, kind="neighbors", node="DocsController.Update", edge_kinds=["calls"]).text
    three = q(tool, kind="neighbors", node="DocsController.Update", edge_kinds=["calls"],
              depth=3).text
    assert "DocRepository.Save" not in one and "d3 out calls" in three
    assert "repository  Save" in three
    for bad in (0, 4):
        with pytest.raises(ValidationError):
            tool.parse({"kind": "neighbors", "node": "x", "depth": bad})
    with pytest.raises(ValidationError):
        tool.parse({"kind": "neighbors", "node": "x", "direction": "sideways"})


def test_the_cut_says_how_many_were_omitted(tmp_path: Path) -> None:
    src = "def hub():\n" + "".join(f"    f{i}()\n" for i in range(40)) + "".join(
        f"\n\ndef f{i}():\n    return {i}\n" for i in range(40))
    tool = _tool(tmp_path, fixture="app")
    tool = query_tool(graph_ctx(tmp_path / "x", {"hub.py": src}))[0]
    out = q(tool, kind="neighbors", node="hub", max_rows=10)
    assert out.text.endswith("[30 more]") and out.text.count("d1 out calls") == 10


def test_node_by_id_unknown_node_and_missing_node_are_handled(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    by_id = q(tool, kind="neighbors",
              node="Services/DocService.cs:DocService.Update", edge_kinds=["calls"]).text
    assert "repository  Save" in by_id
    with pytest.raises(ToolError, match="no node named 'Nope'"):
        q(tool, kind="neighbors", node="Nope")
    with pytest.raises(ToolError, match="needs node"):
        q(tool, kind="neighbors")


def test_a_node_in_a_protected_path_is_marked(tmp_path: Path) -> None:
    from ares.eval.blue.protocol import ProtectedPath

    ctx = graph_ctx(tmp_path, fixture="csharp", protected=(ProtectedPath(path="Models"),))
    tool = query_tool(ctx)[0]
    out = q(tool, kind="neighbors", node="DocRepository.Find", edge_kinds=["touches"]).text
    assert "entity  Doc" in out and "[protected]" in out
