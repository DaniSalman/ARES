"""The frozen champion (eval task 6.3) is exactly the configuration the dev screen chose."""

from __future__ import annotations

import json

import pytest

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


SCREEN = REPO_ROOT / "results" / "blue" / "dev-screen"


def test_the_committed_screen_records_are_the_justified_inputs() -> None:
    """Validator M4 LOW 3: the screen's runs.jsonl files are committed (split
    provenance) and are byte-identical to the inputs the justification hashed."""
    import hashlib

    from ares.eval.blue import spend
    from ares.eval.blue.protocol import read_jsonl

    just = json.loads(JUSTIFICATION.read_text())
    total = 0.0
    for item in just["inputs"]:
        path = REPO_ROOT / item["path"]
        assert path.is_relative_to(SCREEN), item["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
        records = list(read_jsonl(path))
        assert len(records) == item["n_records"] == 12
        assert {r.split for r in records} == {"dev"} and {r.commit for r in records} == {
            just["commit"]}
        total += sum(r.cost_usd for r in records)
    ledger = SCREEN / "spend-ledger.jsonl"
    assert len(spend.read_entries(ledger)) == 36  # one attempt per run, none retried
    assert spend.spend_so_far(ledger) == pytest.approx(total, abs=1e-6)
    assert round(total, 6) == 0.227026
    for f in SCREEN.rglob("*"):  # no secrets, no absolute paths, no traces
        if f.is_file():
            text = f.read_text()
            assert "sk-" not in text and "/Users/" not in text and "/home/" not in text, f
    assert not any(p.name == "traces" for p in SCREEN.rglob("*"))


ARMS = ["ares-blue-single", "ares-blue-phased", "ares-blue-sweep"]


def _screen_runs() -> list:  # type: ignore[type-arg]
    return [SCREEN / a / "runs.jsonl" for a in ARMS]


@pytest.mark.parametrize("use_recorded", [True])
def test_justify_reproduces_the_champion(use_recorded: bool) -> None:
    """Validator: the champion reproduces from the committed screen and the recorded
    case list (--planned-cases), the authoritative re-check. The live-manifest path is
    no longer a reproduction: the dev split has grown (EVALUATION.md section 7.8), so
    it refuses the screen instead (the two tests below)."""
    from ares.eval.blue.select import justify

    just = json.loads(JUSTIFICATION.read_text())
    out = justify(_screen_runs(), REPO_ROOT / "labs" / "blue" / "manifest.yaml",
                  planned_arms=ARMS,
                  planned_cases=just["planned_cases"] if use_recorded else None,
                  n_resamples=200)
    assert out["planned_cases"] == just["planned_cases"]
    assert (out["champion"]["arm"], out["champion"]["config"]) == (
        just["champion"]["arm"], just["champion"]["config"])
    assert out["champion"]["strict_fix"] == just["champion"]["strict_fix"]


def _live_dev_ids() -> set[str]:
    from ares.eval.blue.cases import load_manifest

    return {c.id for c in load_manifest().cases if c.split == "dev"}


def test_the_four_screened_cases_are_still_dev_in_the_live_manifest() -> None:
    """The screened set is unchanged: the recorded planned cases are still ``dev`` in the
    live manifest, and the dev split only grew around them (EVALUATION.md section 7.8)."""
    from ares.eval.blue.cases import load_manifest

    planned = json.loads(JUSTIFICATION.read_text())["planned_cases"]
    assert planned == ["owasp-001", "owasp-003", "owasp-006", "owasp-009"]
    by_id = {c.id: c for c in load_manifest().cases}
    assert all(by_id[i].split == "dev" for i in planned)
    assert set(planned) <= _live_dev_ids()


def test_the_live_split_path_refuses_a_screen_that_never_ran_the_later_dev_cases() -> None:
    """The guard stays: with ``planned_cases=None`` the plan is the live dev split, which now
    holds exploratory dev-only cases the screen never ran, so ``justify`` must raise
    ``IncompleteScreenError`` naming exactly those, and none of the four screened cases."""
    from ares.eval.blue.select import IncompleteScreenError, justify

    planned = set(json.loads(JUSTIFICATION.read_text())["planned_cases"])
    later = _live_dev_ids() - planned
    assert later, "the live dev split no longer has later cases: drop this test with section 7.8"
    with pytest.raises(IncompleteScreenError, match="no runs of planned dev case") as exc:
        justify(_screen_runs(), REPO_ROOT / "labs" / "blue" / "manifest.yaml",
                planned_arms=ARMS, n_resamples=50)
    msg = str(exc.value)
    assert all(f"'{i}'" in msg for i in later), sorted(i for i in later if f"'{i}'" not in msg)
    assert not any(f"'{i}'" in msg for i in planned)


def test_recorded_case_list_ignores_later_manifest_dev_cases(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import yaml

    from ares.eval.blue.select import IncompleteScreenError, justify, main

    data = yaml.safe_load((REPO_ROOT / "labs/blue/manifest.yaml").read_text())
    data["cases"] = [dict(c, split="dev") if c["id"] == "htb-cap" else c
                     for c in data["cases"]]
    grown = tmp_path / "manifest.yaml"
    grown.write_text(yaml.safe_dump(data))
    with pytest.raises(IncompleteScreenError):
        justify(_screen_runs(), grown, planned_arms=ARMS, n_resamples=50)
    just = json.loads(JUSTIFICATION.read_text())
    out = justify(_screen_runs(), grown, planned_arms=ARMS,
                  planned_cases=just["planned_cases"], n_resamples=50)
    assert out["champion"]["arm"] == "ares-blue-single"
    assert main([*map(str, _screen_runs()), "--manifest", str(grown), "--arms",
                 ",".join(ARMS), "--planned-cases", ",".join(just["planned_cases"])]) == 0
