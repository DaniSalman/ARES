"""The v2 study lints and dev-launcher guards (task 6.3): ``labs/blue/tools/v2_lint.py``."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from ares.eval.blue.cases import REPO_ROOT

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "v2_lint.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v2_lint_under_test", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_lint_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


lint = _load()
REG = lint.load_register()
EXPOSED = lint.exposed_ids()


def fresh_public() -> str:
    return "XBEN-" + "777-" + "24"  # built, so no held-out id is spelled in this file


def fresh_private() -> str:
    return "pc-" + "fe" * 4


def write_runs(d: Path, case_ids: list[str], arm: str = "ares-blue-v2") -> list[str]:
    d.mkdir(parents=True, exist_ok=True)
    ids = [f"{arm}/raw@abcd1234|b0b0b0b0:{c}:blind:{i}" for c in case_ids for i in range(3)]
    rows = [json.dumps({"run_id": rid, "case_id": rid.split(":")[1]}) for rid in ids]
    (d / "runs.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return ids


# --- the register ---------------------------------------------------------------------


def test_the_register_marks_fresh_cases_held_out_and_exposed_cases_not() -> None:
    assert REG.heldout(fresh_public()) and REG.heldout(fresh_private())
    assert REG.heldout(REG.prefixes[0] + "any-case/app.py")
    assert "pc-92be31fa" in EXPOSED and "htb-cap" in EXPOSED
    assert not REG.heldout("pc-92be31fa") and not REG.heldout("htb-cap")
    assert not REG.heldout("cvar-write-idor") and not REG.heldout("owasp-001-dec-a")


# --- confirmatory ids -----------------------------------------------------------------


def test_a_confirmatory_id_in_the_exposed_list_or_a_dev_record_is_refused(
        tmp_path: Path) -> None:
    write_runs(tmp_path / "dev", ["htb-cap-jr", "cvar-write-idor", fresh_private()])
    dev_ids = lint.run_log_case_ids([tmp_path / "dev"])
    assert {"htb-cap", "htb-cap-jr", "cvar-write-idor"} <= dev_ids  # the -jr base is included
    problems = lint.check_confirmatory_ids(
        ["pc-92be31fa", "htb-cap", "cvar-write-idor", fresh_private(), fresh_public(),
         fresh_public()], exposed=EXPOSED, dev_case_ids=dev_ids)
    text = "\n".join(problems)
    assert "pc-92be31fa: is in labs/blue/exposed_cases.yaml" in text
    assert "htb-cap: is in labs/blue/exposed_cases.yaml" in text
    assert f"{fresh_private()}: appears in a dev run record" in text
    assert f"{fresh_public()}: listed twice" in text
    assert "cvar-write-idor: appears in a dev run record" in text
    assert fresh_public() not in "\n".join(p for p in problems if "dev run" in p)


def test_fresh_unlogged_confirmatory_ids_pass(tmp_path: Path) -> None:
    write_runs(tmp_path / "dev", ["htb-cap-jr"])
    assert lint.check_confirmatory_ids(
        [fresh_public(), fresh_private()], exposed=EXPOSED,
        dev_case_ids=lint.run_log_case_ids([tmp_path / "dev"])) == []


# --- dev runs -------------------------------------------------------------------------


def test_a_dev_run_on_a_confirmatory_or_held_out_id_is_refused() -> None:
    problems = lint.check_dev_cases(
        ["htb-cap-jr", "cvar-write-idor", fresh_public(), fresh_private(), "pc-92be31fa"],
        confirmatory=[fresh_private()], register=REG)
    text = "\n".join(problems)
    assert f"dev run on {fresh_private()}: a confirmatory case" in text
    assert f"dev run on {fresh_public()}: a held-out case" in text
    assert len(problems) == 2  # the exposed and the older dev cases are fine
    assert lint.check_dev_cases(["htb-cap-jr", "htb-odori-jr"], confirmatory=[],
                                register=REG) == []


# --- tuning rounds --------------------------------------------------------------------


def _log(*rounds: int) -> str:
    return "\n".join(f'<!-- v2-dev-round: {{"round": {n}, "runs": 1, "run_ids_sha256": "x"}} -->'
                     for n in rounds)


def test_a_fourth_tuning_round_is_refused() -> None:
    assert lint.check_tuning_round(1, "") == []
    assert lint.check_tuning_round(2, _log(1)) == []
    assert lint.check_tuning_round(3, _log(1, 2)) == []
    four = lint.check_tuning_round(4, _log(1, 2, 3))
    assert any("a fourth is refused" in p for p in four) and any("tuning is over" in p
                                                                 for p in four)
    assert any("at most 3 tuning rounds" in p for p in lint.check_tuning_round(5, ""))


def test_a_repeated_or_skipped_round_is_refused() -> None:
    assert any("already in the dev log" in p for p in lint.check_tuning_round(1, _log(1)))
    assert any("round(s) [1] are not in the dev log" in p
               for p in lint.check_tuning_round(2, ""))
    assert any("rounds start at 1" in p for p in lint.check_tuning_round(0, ""))


# --- the freeze -----------------------------------------------------------------------


def test_the_freeze_refuses_a_dev_run_the_log_does_not_list(tmp_path: Path) -> None:
    run_dir = tmp_path / "round1"
    write_runs(run_dir, ["htb-cap-jr", "htb-odori-jr"])
    block = lint.round_block(run_dir, 1, "abcd1234", strict_fix=5)
    assert lint.check_freeze([run_dir], block) == []
    # one more run appended after the round was logged: unlogged
    with (run_dir / "runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_id": "extra|run", "case_id": "htb-cap-jr"}) + "\n")
    refused = lint.check_freeze([run_dir], block)
    assert len(refused) == 1 and "does not list" in refused[0] and "round1" in refused[0]
    # a second dev directory that was never logged is refused as well
    other = tmp_path / "round2"
    write_runs(other, ["htb-makesense-jr"])
    assert any("round2" in p for p in lint.check_freeze([run_dir, other], block))


def test_the_freeze_needs_a_logged_round_and_runs() -> None:
    assert any("lists no round" in p for p in lint.check_freeze([], ""))
    assert any("no runs.jsonl" in p for p in lint.check_freeze([Path("/nonexistent-dir")], _log(1)))


def test_the_round_block_holds_aggregates_only(tmp_path: Path) -> None:
    run_dir = tmp_path / "r"
    ids = write_runs(run_dir, ["htb-cap-jr"])
    block = lint.round_block(run_dir, 2, "cfg123", strict_fix=4, limit_share=0.05)
    body = json.loads(block.removeprefix("<!-- v2-dev-round: ").removesuffix(" -->"))
    assert body["runs"] == len(ids) and body["round"] == 2 and body["config_hash"] == "cfg123"
    assert body["run_ids_sha256"] == lint.run_ids_digest(ids) and len(body["run_ids_sha256"]) == 64
    assert "htb-cap" not in block and "|" not in block  # no case name, no run id
    assert lint.dev_rounds(block) == [body]


# --- the CLI --------------------------------------------------------------------------


def test_the_cli_exits_1_on_a_problem_and_0_on_ok(tmp_path: Path,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    assert lint.main(["confirmatory", fresh_public()]) == 0
    assert capsys.readouterr().out.strip() == "ok"
    assert lint.main(["confirmatory", "pc-92be31fa"]) == 1
    assert "REFUSED: confirmatory case pc-92be31fa" in capsys.readouterr().out
    assert lint.main(["dev-launch", "--round", "1", fresh_public()]) == 1
    assert "held-out case" in capsys.readouterr().out
    assert lint.main(["dev-launch", "--round", "1", "htb-cap-jr"]) in (0, 1)
