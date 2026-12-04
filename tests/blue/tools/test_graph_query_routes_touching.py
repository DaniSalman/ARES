"""``graph_query`` ``routes_touching`` (task 3.9): routes that reach an entity."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import graph_ctx, q, query_tool

from ares.blue.loop import ToolError

NOTES = {
    "models.py": ("from sqlalchemy.orm import declarative_base\nBase = declarative_base()\n\n\n"
                  "class Note(Base):\n    __tablename__ = 'notes'\n\n\n"
                  "class Other(Base):\n    __tablename__ = 'others'\n"),
    "schemas.py": "from pydantic import BaseModel\n\n\nclass NoteIn(BaseModel):\n    body: str\n",
    "repo.py": ("from .models import Note\n\n\ndef save_note(n):\n"
                "    session.add(n)\n    session.commit()\n    return Note\n\n\n"
                "def fetch_note(i):\n    return session.query(Note).get(i)\n"),
    "api.py": ("from .repo import save_note, fetch_note\nfrom .schemas import NoteIn\n\n\n"
               "@app.put('/notes/{i}')\ndef put_note(i: int, body: NoteIn):\n"
               "    return save_note(body)\n\n\n"
               "@app.get('/notes/{i}')\ndef get_note(i: int):\n    return fetch_note(i)\n\n\n"
               "@app.post('/notes')\ndef create_note(body: NoteIn):\n    return {'ok': 1}\n\n\n"
               "@app.get('/health')\ndef health():\n    return 'ok'\n"),
}


def _tool(tmp_path: Path):  # type: ignore[no-untyped-def]
    return query_tool(graph_ctx(tmp_path, NOTES))[0]


def test_a_route_reaching_the_entity_through_service_and_repository_is_listed_with_its_chain(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="routes_touching", entity="Note").text
    assert "api.py:5  route  PUT /notes/{i}" in out
    assert ("chain: PUT /notes/{i} -> put_note -> save_note -> save_note@db "
            "-[touches write]-> Note") in out
    assert ("chain: GET /notes/{i} -> get_note -> fetch_note -> fetch_note@db "
            "-[touches read]-> Note") in out


def test_a_route_reaching_it_only_through_a_dto_mapped_to_the_entity_is_listed_too(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path), kind="routes_touching", entity="Note").text
    assert "POST /notes" in out
    assert "chain: POST /notes -> create_note -[uses_dto]-> Note" in out


def test_an_unrelated_route_and_an_unrelated_entity_list_nothing(tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    out = q(tool, kind="routes_touching", entity="Note").text
    assert "/health" not in out and "routes reaching entity Note" in out
    other = q(tool, kind="routes_touching", entity="Other").text
    assert "(no rows)" in other and ": 0" in other.splitlines()[1]


def test_the_entity_may_be_named_by_id_and_unknown_or_non_entities_are_refused(
        tmp_path: Path) -> None:
    tool = _tool(tmp_path)
    assert "PUT /notes/{i}" in q(tool, kind="routes_touching", entity="models.py:Note").text
    with pytest.raises(ToolError, match="no node named 'put_note'"):
        q(tool, kind="routes_touching", entity="put_note")  # a handler is not an entity
    with pytest.raises(ToolError, match="needs entity"):
        q(tool, kind="routes_touching")


def test_csharp_chain_through_controller_service_and_repository(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="csharp"))[0]
    out = q(tool, kind="routes_touching", entity="Doc").text
    assert ("chain: PUT /api/docs/{id} -> Update -> Update -> Save -[touches write]-> Doc"
            in out)
    assert "GET /api/docs/public/{id}" in out  # the anonymous route reaches it too
