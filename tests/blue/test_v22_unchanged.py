"""Blue v2.2 (2026-12-04) changes nothing the v2 and v2.1 arms, the frozen arms and the frozen v2
pins rest on. Every v2.2 change is additive: new constants, new keyword arguments whose defaults are
the old behaviour, new config classes and new arm names. The pins below were taken from the code
BEFORE the v2.2 change; ``test_frozen_pins.py``, ``test_v2_frozen.py`` and ``test_arm_v21.py`` check
the rest. No model."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from bluefakes import calls
from v2kit import SUBMIT as SUBMIT_V2
from v2kit import make_deps, siblings_task, v2cfg

from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V2Config, V21Config, V22Config
from ares.blue.loop import FakeLLM
from ares.blue.prompts import ROLE_V2, ROLE_V21, ROLE_V22
from ares.blue.tools.graph_first import MESSAGE
from ares.blue.tools.progress_nudge import NOTE
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.arms import config_identity
from ares.eval.blue.cases import REPO_ROOT


def _h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def test_the_v2_and_v21_roles_the_gate_message_and_the_nudge_note_are_unchanged() -> None:
    assert _h(ROLE_V2) == "7e6ca256cfae30df"
    assert _h(ROLE_V21) == "4e66fba7d239b73b"
    assert _h(MESSAGE) == "0a85a65fa213f0f7"
    assert _h(NOTE) == "3a32ef3587a7756d"
    assert _h(ROLE_V22) not in {_h(ROLE_V2), _h(ROLE_V21)}


def test_the_v2_and_v21_config_identities_are_unchanged() -> None:
    assert config_identity("ares-blue-v2", {}) == "ares-blue-v2/raw@0c3d3f9d"
    assert config_identity("ares-blue-v2-sweep", {}) == "ares-blue-v2-sweep/raw@901cfbe2"
    assert config_identity("ares-blue-v21", {}) == "ares-blue-v21/raw@334a5503"
    assert config_identity("ares-blue-v21-sweep", {}) == "ares-blue-v21-sweep/raw@033e6d94"


def test_the_v2_config_classes_gained_no_field_and_v22_is_a_sibling_of_v21() -> None:
    assert set(V22Config.model_fields) - set(V2Config.model_fields) == {
        "graph_first_lexical", "nudge_style"}
    for key in ("graph_first_lexical", "nudge_style"):
        assert key not in V2Config.model_fields and key not in V21Config.model_fields
    assert V2Config.model_fields["no_progress_nudge"].default == 30
    assert V21Config.model_fields["no_progress_nudge"].default == 30
    assert V22Config.model_fields["no_progress_nudge"].default == 40
    assert issubclass(V22Config, V2Config) and not issubclass(V22Config, V21Config)
    assert not issubclass(V21Config, V22Config)


def test_the_shipped_v2_and_v21_config_files_match_their_frozen_hashes() -> None:
    frozen = json.loads((REPO_ROOT / "configs/blue/v2/frozen.json").read_text())
    for arm, entry in frozen["arms"].items():
        digest = hashlib.sha256((REPO_ROOT / entry["config"]).read_bytes()).hexdigest()
        assert digest == entry["config_sha256"], arm
    assert (REPO_ROOT / "configs/blue/v22").is_dir()  # the v2.2 files are new files, beside them


def test_a_round_3_diagnostics_note_has_no_v22_block_and_the_old_gate_counters() -> None:
    diag = V2Diagnostics()
    assert diag.v22 is None and "v22" not in diag.as_dict()
    assert diag.graph_gate == {"refusals": 0} and diag.progress_nudge == {"nudges": 0}


def test_a_v2_arm_run_is_the_round_3_run(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg()).remediate(task)
    system = llm.calls[0][0][0]["content"]
    assert ROLE_V2 in system and ROLE_V22 not in system and "legitimate caller" in system
    note = json.loads(next(n for n in res.harness_notes if n.startswith(
        "[ARES v2 diagnostics]")).split("\n", 1)[1])
    assert "v22" not in note and note["tuning"]["graph_gate"] == {"refusals": 0}
    assert note["tuning"]["progress_nudge"] == {"nudges": 0}
