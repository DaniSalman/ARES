"""The frozen champion (eval task 6.3) is exactly the configuration the dev screen chose."""

from __future__ import annotations

import json

from ares.eval.blue.arms import CHAMPION_FILE, CHAMPION_NAME, config_identity, register_champion
from ares.eval.blue.cases import REPO_ROOT

JUSTIFICATION = REPO_ROOT / "configs" / "blue" / "champion-justification.json"


def test_the_frozen_champion_is_the_screened_configuration() -> None:
    assert register_champion(CHAMPION_FILE)
    just = json.loads(JUSTIFICATION.read_text())
    ident = config_identity(CHAMPION_NAME, {})
    assert ident == f"{CHAMPION_NAME}={just['champion']['config']}"
    assert just["champion"]["arm"] == "ares-blue-single"
    assert "raw@" in just["champion"]["config"]  # comment policy fixed at raw


def test_the_justification_is_complete_and_portable() -> None:
    just = json.loads(JUSTIFICATION.read_text())
    assert just["planned_cases"] == ["owasp-001", "owasp-003", "owasp-006", "owasp-009"]
    assert "planned_arms=['ares-blue-single', 'ares-blue-phased', 'ares-blue-sweep']" in \
        just["call"]
    assert isinstance(just["commit"], str) and len(just["commit"]) == 40  # one commit
    assert len(just["inputs"]) == 3 and all(len(i["sha256"]) == 64 and i["n_records"] == 12
                                            for i in just["inputs"])
    assert just["excluded"] == []
    assert "/Users/" not in JUSTIFICATION.read_text()  # repo-relative paths only
