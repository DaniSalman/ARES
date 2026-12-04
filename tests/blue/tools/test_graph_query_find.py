"""``graph_query`` ``find`` (task 3.8): nodes by last identifier segment, kind and path."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from v2fakes import graph_ctx, q, query_tool

from ares.blue.loop import ToolError


def _tool(tmp_path: Path, fixture: str = "csharp"):  # type: ignore[no-untyped-def]
    return query_tool(graph_ctx(tmp_path, fixture=fixture))[0]


def test_by_name_the_last_identifier_segment(tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="find", name="Update").text
    rows = [ln for ln in out.splitlines()[1:]]
    assert any("DocService.cs:" in r and "service  Update" in r for r in rows)
    assert any("DocsController.cs:" in r and "handler  Update" in r for r in rows)
    assert not any("DocRepository" in r for r in rows)  # Save/Find are other names


def test_a_dotted_name_also_filters_the_qualifier(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="find", name="DocService.Update").text
    assert out.count("Update") == 1 and "service  Update" in out
    assert "(no rows)" in q(tool, kind="find", name="NoSuchClass.Update").text


def test_by_node_kind_and_path(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    routes = q(tool, kind="find", node_kind="route").text
    assert routes.count("  route  ") == 6
    in_dir = q(tool, kind="find", path="Controllers").text
    assert in_dir.count("Controllers/DocsController.cs:") == len(in_dir.splitlines()) - 1
    one = q(tool, kind="find", path="Program.cs", node_kind="route").text
    assert one.count("  route  ") == 3
    globbed = q(tool, kind="find", path="*.cs", node_kind="entity").text
    assert "Models/Doc.cs:" in globbed and "entity  Doc" in globbed


def test_a_route_is_found_by_part_of_its_template(tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="find", name="/api/docs/public").text
    assert "GET /api/docs/public/{id}" in out and out.count("  route  ") == 1


def test_rows_show_confidence_note_and_guard_kind(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    assert re.search(r"handler  GetPublic  \((lexical|syntactic)\) anonymous",
                     q(tool, kind="find", name="GetPublic").text)
    assert "guard [authz]  RequireAuthorization" in q(tool, kind="find", node_kind="guard").text


def test_unknown_node_kind_and_empty_filters_are_refused(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    with pytest.raises(ToolError, match="node_kind must be one of"):
        q(tool, kind="find", node_kind="vulnerability")
    with pytest.raises(ToolError, match="at least one of"):
        q(tool, kind="find")
