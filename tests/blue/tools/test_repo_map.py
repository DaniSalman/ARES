"""The optional repo map (task 3.12): only what the report names AND the graph knows."""

from __future__ import annotations

from pathlib import Path

from v2fakes import graph_ctx, query_tool

from ares.blue.tools.repo_map import HEADER, MAX_BYTES, MAX_LINES, build_repo_map

REPORT = ("The PUT /api/docs/{id} endpoint lets any user change another user's document. "
          "DocService.Update does not check the owner, and DocRepository.Save writes it.")


def _graph(tmp_path: Path, fixture: str = "csharp"):  # type: ignore[no-untyped-def]
    return query_tool(graph_ctx(tmp_path, fixture=fixture))[1].graph


def test_only_identifiers_and_routes_present_in_both_the_report_and_the_graph(
        tmp_path: Path) -> None:
    text = build_repo_map(REPORT, _graph(tmp_path))
    assert text.startswith(HEADER)
    assert "route PUT /api/docs/{id} (Controllers/DocsController.cs:" in text
    assert "-> Update (Controllers/DocsController.cs:" in text  # the route's handler
    heads = [ln.split(" (")[0] for ln in text.splitlines()[1:] if not ln.startswith(" ")]
    assert "service Update" in heads and "repository Save" in heads  # named in the report
    assert "service DocService" in heads
    assert "GetPublic" not in text and "/health" not in text  # in the graph, not in the report
    assert "Ghost" not in build_repo_map(REPORT + " Ghost", _graph(tmp_path / "x"))


def test_neighbours_are_kind_and_location_only_and_at_most_five(tmp_path: Path) -> None:
    text = build_repo_map("Update", _graph(tmp_path))
    neigh = [ln for ln in text.splitlines() if ln.startswith("  ")]
    assert neigh and all(ln.split(": ")[1].count(" ") == 1 for ln in neigh)  # "kind path:line"
    assert all(ln.startswith(("  in ", "  out ")) for ln in neigh)
    src = "def hub():\n" + "".join(f"    f{i}()\n" for i in range(12)) + "".join(
        f"\n\ndef f{i}():\n    return {i}\n" for i in range(12))
    g = query_tool(graph_ctx(tmp_path / "h", {"hub.py": src}))[1].graph
    assert len([ln for ln in build_repo_map("hub", g).splitlines() if ln.startswith("  ")]) == 5


def test_the_map_is_capped_at_sixty_lines_and_three_kib(tmp_path: Path) -> None:
    src = "".join(f"def handler_{i:03d}_name():\n    return {i}\n\n\n" for i in range(300))
    g = query_tool(graph_ctx(tmp_path, {"many.py": src}))[1].graph
    report = " ".join(f"handler_{i:03d}_name" for i in range(300))
    text = build_repo_map(report, g)
    assert len(text.splitlines()) <= MAX_LINES and len(text.encode()) <= MAX_BYTES
    tiny = build_repo_map(report, g, max_lines=5, max_bytes=500)
    assert len(tiny.splitlines()) <= 5 and len(tiny.encode()) <= 500


def test_no_code_appears_in_the_map(tmp_path: Path) -> None:
    text = build_repo_map(REPORT, _graph(tmp_path))
    for code in ("return", "_service.", "public ", "{ get; set; }", "void ", "=>"):
        assert code not in text


def test_an_empty_map_when_the_report_names_nothing_indexed(tmp_path: Path) -> None:
    g = _graph(tmp_path)
    assert build_repo_map("The login page is slow on mobile.", g) == ""
    assert build_repo_map("", g) == ""


def test_an_unavailable_or_empty_graph_gives_an_empty_map(tmp_path: Path) -> None:
    from ares.blue.tools.code_graph.model import Graph

    assert build_repo_map(REPORT, Graph(status="unavailable:RuntimeError")) == ""
    assert build_repo_map(REPORT, Graph()) == ""


def test_the_map_is_deterministic(tmp_path: Path) -> None:
    g = _graph(tmp_path)
    assert build_repo_map(REPORT, g) == build_repo_map(REPORT, g)
