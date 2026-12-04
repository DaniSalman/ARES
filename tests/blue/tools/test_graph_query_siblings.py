"""``graph_query`` ``siblings`` (task 3.11): routes of the same shape, with the differences."""

from __future__ import annotations

from pathlib import Path

from v2fakes import fixture_files, graph_ctx, q, query_tool

from ares.blue.tools.code_graph import queries


def _rows(text: str) -> list[str]:
    return [ln for ln in text.splitlines()[1:] if "  route  " in ln
            and not ln.startswith("routes shaped like")]


def _tool(tmp_path: Path, files=None):  # type: ignore[no-untyped-def]
    return query_tool(graph_ctx(tmp_path, files or fixture_files("siblings")))[0]


def test_the_odd_one_out_lists_the_missing_guard_as_a_difference(tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="siblings", route="PUT /files/<int:item_id>").text
    rows = _rows(out)
    assert len(rows) == 5  # the five that check ownership
    assert all("shares 5/7: method, params, chain, body_dto, callees" in r for r in rows)
    assert out.count("differs: guard ownership: absent on PUT /files/<int:item_id>, "
                     "present here") == 5


def test_a_route_with_the_check_lists_the_one_without_and_the_four_alike(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="siblings", route="PUT /notes/<int:item_id>").text
    rows = _rows(out)
    assert len(rows) == 5
    alike = [r for r in rows if "shares 6/7" in r]
    assert len(alike) == 4 and all("guards" in r for r in alike)
    odd = next(r for r in rows if "/files/" in r)
    assert "shares 5/7" in odd
    assert "differs: guard ownership: present on PUT /notes/<int:item_id>, absent here" in out


def test_ordering_is_by_shared_features_then_path(tmp_path: Path) -> None:
    rows = _rows(q(_tool(tmp_path), kind="siblings", route="PUT /notes/<int:item_id>").text)
    shares = [int(r.split("shares ")[1].split("/")[0]) for r in rows]
    assert shares == sorted(shares, reverse=True)
    lines = [int(r.split(":")[1].split()[0]) for r in rows[:4]]
    assert lines == sorted(lines)  # equal shares: by path, then line


def test_a_read_route_is_not_a_sibling_of_a_write_route(tmp_path: Path) -> None:
    files = fixture_files("siblings")
    files["routes.py"] += ('\n\n@bp.route("/notes/<int:item_id>", methods=["GET"])\n'
                           "@login_required\ndef get_note(item_id):\n"
                           "    item = session.query(Note).get(item_id)\n"
                           "    return jsonify(item.title)\n")
    tool = _tool(tmp_path, files)
    put = q(tool, kind="siblings", route="PUT /notes/<int:item_id>").text
    assert "GET /notes" not in put
    get = q(tool, kind="siblings", route="GET /notes/<int:item_id>").text
    assert "(no rows)" in get


def test_a_route_with_no_data_access_in_common_has_no_siblings(tmp_path: Path) -> None:
    src = ("@app.put('/a/<int:i>')\ndef a(i):\n    session.add(i)\n    return 1\n\n\n"
           "@app.put('/b/<int:i>')\ndef b(i):\n    cache.invalidate(i)\n    return 1\n")
    tool = _tool(tmp_path, {"app.py": src})
    assert "(no rows)" in q(tool, kind="siblings", route="PUT /a/<int:i>").text


def test_the_shape_has_the_documented_features(tmp_path: Path) -> None:
    ctx = graph_ctx(tmp_path, fixture="siblings")
    cg = query_tool(ctx)[1]
    route = next(n for n in cg.graph.nodes.values() if n.name == "PUT /files/<int:item_id>")
    shape = queries.route_shape(cg.graph, route)
    assert shape.method == "write" and shape.params == ("item_id",)
    assert shape.chain == ("handler", "repository") and ("File", "write") in shape.touches
    assert {"query", "get", "commit"} <= shape.callees
    assert shape.guards == frozenset({"authn"})  # login_required, and no ownership check
    assert queries.FEATURES == ("method", "params", "chain", "touches", "body_dto", "callees",
                                "guards")


def test_a_sibling_found_only_by_siblings_is_a_shown_target(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="siblings", route="PUT /files/<int:item_id>")
    shown = {(d["path"], d["line"]) for d in out.data}
    assert ("routes.py", 10) in shown and ("routes.py", 21) in shown
