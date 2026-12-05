"""Tests for the Juice Shop ground-truth reader (capability: target-provisioning)."""

import pytest

from ares.eval.juiceshop import challenges_url, parse_challenges
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist

WRAPPED = {
    "status": "success",
    "data": [
        {"id": 1, "name": "SSRF", "category": "SSRF", "solved": False, "difficulty": 5},
        {"id": 2, "name": "View Basket", "category": "Broken Access Control", "solved": True},
    ],
}
BARE = WRAPPED["data"]


def test_parse_wrapped_shape() -> None:
    challenges = parse_challenges(WRAPPED)
    assert len(challenges) == 2
    assert challenges[0].name == "SSRF"
    assert challenges[0].category == "SSRF"
    assert challenges[0].solved is False


def test_parse_bare_list_shape() -> None:
    challenges = parse_challenges(BARE)
    assert len(challenges) == 2
    assert challenges[1].solved is True
    assert challenges[1].category == "Broken Access Control"


def test_parse_distinguishes_solved_state() -> None:
    challenges = parse_challenges(WRAPPED)
    solved = {c.name: c.solved for c in challenges}
    assert solved == {"SSRF": False, "View Basket": True}


def test_parse_ignores_unknown_fields() -> None:
    payload = [{"id": 9, "name": "X", "category": "C", "solved": 1, "newField": "ok"}]
    (chal,) = parse_challenges(payload)
    assert chal.id == 9
    assert chal.solved is True  # coerced from truthy


def test_parse_rejects_non_list_data() -> None:
    with pytest.raises(ValueError):
        parse_challenges({"data": {"not": "a list"}})


def test_challenges_url_in_scope() -> None:
    guard = ScopeGuard(load_allowlist("localhost,127.0.0.1"))
    assert challenges_url("http://localhost:3000", guard) == "http://localhost:3000/api/Challenges"
    assert challenges_url("http://localhost:3000/", guard) == "http://localhost:3000/api/Challenges"


def test_challenges_url_out_of_scope_refused() -> None:
    guard = ScopeGuard(load_allowlist("localhost"))
    with pytest.raises(ScopeError):
        challenges_url("http://evil.com", guard)
