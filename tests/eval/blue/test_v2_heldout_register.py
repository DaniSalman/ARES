"""The held-out register's candidate rows (task 0.4) against the registers they came from
(``labs/blue/manifest.yaml``, ``private_cases.yaml``, ``exposed_cases.yaml``): metadata only, no
case directory. A candidate is never exposed, is registered with a split and tier that match, and
the counts the register states are the counts of its rows."""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType
from typing import Any

import yaml

from ares.eval.blue.cases import REPO_ROOT

LABS = REPO_ROOT / "labs" / "blue"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_register_test",
                                                  LABS / "tools" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{name}_register_test"] = mod
    spec.loader.exec_module(mod)
    return mod


lint = _load("v2_lint")
REG: dict[str, Any] = yaml.safe_load((LABS / "heldout_cases.yaml").read_text(encoding="utf-8"))


def _yaml(name: str) -> dict[str, Any]:
    data = yaml.safe_load((LABS / name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _registered() -> dict[str, dict[str, Any]]:
    """Every registered case by its public id and, for the public ones, by its opaque arm id."""
    out: dict[str, dict[str, Any]] = {}
    for c in _yaml("manifest.yaml")["cases"]:
        out[str(c["id"])] = c
    for c in _yaml("private_cases.yaml")["cases"]:
        out[str(c["id"])] = c
    return out


def test_the_register_is_confirmed_by_the_user_not_the_building_agent() -> None:
    # task 0.3: confirmation is the human owner's call, never the building agent's. When the
    # flag is set, the register records that the user confirmed it and when; the flag is never
    # carried as true without that human-attributed record.
    if REG["confirmed"] is True:
        assert REG.get("confirmed_by") == "user", "confirmation must be attributed to the user"
        assert REG.get("confirmed_on"), "a confirmed register records when the user confirmed it"
    else:
        assert REG["confirmed"] is False


def test_every_candidate_is_registered_unexposed_and_stated_as_registered() -> None:
    registered = _registered()
    exposed = lint.seen_ids()
    for row in REG["candidates"]:
        assert row["id"] in registered, row["id"]
        case = registered[row["id"]]
        assert (row["corpus"], row["split"], row["tier"]) == (
            case["corpus"], case["split"], case["exposure_tier"]), row["id"]
        assert row["exposed"] is False
        assert row["id"] not in exposed and not any(row["id"].startswith(e) for e in exposed)
        assert row["oracle_validation"] in {"pass", "unrecorded"}
        if "arm_id" in row:  # the public ones: the opaque id an arm sees
            assert case["opaque_id"] == row["arm_id"], row["id"]
        assert not row["id"].endswith("-jr")  # a dev variant is never a candidate


def test_private_candidates_contain_only_registry_metadata() -> None:
    for row in REG["candidates"]:
        if row["corpus"] == "C-priv":
            assert set(row) == {
                "id", "corpus", "split", "tier", "oracle_validation",
                "exposed", "scored", "eligibility",
            }


def test_the_stated_counts_are_the_counts_of_the_rows() -> None:
    rows = REG["candidates"]
    assert len({r["id"] for r in rows}) == len(rows) == REG["fresh_candidates"]
    by = {e: [r for r in rows if r["eligibility"] == e]
          for e in ("confirmatory", "saturated-slice", "pending")}
    assert sum(map(len, by.values())) == len(rows)  # every row has one of the three eligibilities
    assert REG["eligibility_counts"] == {"confirmatory": len(by["confirmatory"]),
                                         "saturated_slice": len(by["saturated-slice"]),
                                         "pending": len(by["pending"])}
    assert REG["confirmatory_validated"] == len(by["confirmatory"])
    assert REG["minimum_fresh_cases"] == 12


def test_eligibility_follows_the_users_ruling() -> None:
    """Confirmatory = validated, unseen, private; the public (saturated) cases are the
    saturated slice only; a case with no validation record is pending, never confirmatory."""
    for r in REG["candidates"]:
        assert r["scored"] is False
        if r["eligibility"] == "confirmatory":
            assert (r["corpus"], r["tier"], r["oracle_validation"]) == ("C-priv", "unseen", "pass")
        elif r["eligibility"] == "saturated-slice":
            assert (r["corpus"], r["tier"], r["oracle_validation"]) == (
                "C-pub", "saturated", "pass")
        else:
            assert r["eligibility"] == "pending" and r["oracle_validation"] == "unrecorded"
        if r["id"].startswith("xben-"):
            assert r["eligibility"] != "confirmatory"
    # the unvalidated public cases are never confirmatory and are not candidate rows
    assert not set(REG["unregistered_public"]) & {r["id"] for r in REG["candidates"]}
    nho = REG["not_held_out"]
    assert sum(len(nho[k]) for k in ("exposed_real_jr_public", "dev_variants_public",
                                     "exposed_real_jr_private", "dev_variants_private")) == 18


def test_every_candidate_id_is_in_the_registers_ids_list_so_the_lint_scans_for_it() -> None:
    listed = set(REG["ids"])
    for row in REG["candidates"]:
        assert row["id"] in listed and row.get("arm_id", row["id"]) in listed


def test_exposed_and_dev_cases_are_not_held_out_and_candidates_are() -> None:
    reg = lint.load_register()
    nho = REG["not_held_out"]
    for ident in (*nho["exposed_real_jr_public"], *nho["dev_variants_public"],
                  *nho["exposed_real_jr_private"], *nho["dev_variants_private"]):
        assert not reg.heldout(ident), ident
    for row in REG["candidates"]:
        assert reg.heldout(row["id"]), row["id"]
    # the not-held-out lists really are the exposed list and the dev variants
    assert set(nho["exposed_real_jr_public"]) | set(nho["exposed_real_jr_private"]) == \
        lint.exposed_ids()
    manifest = {str(c["id"]): c for c in _yaml("manifest.yaml")["cases"]}
    assert all(manifest[i]["split"] == "dev" for i in nho["dev_variants_public"])
    priv = {str(c["id"]): c for c in _yaml("private_cases.yaml")["cases"]}
    assert all(priv[i]["split"] == "dev" for i in nho["dev_variants_private"])


def test_every_dev_case_may_be_used_for_tuning_and_none_may_be_confirmatory() -> None:
    """The nine REAL-JR dev variants pass the dev-launch lint (they match the private-id
    pattern, so the register must allow them), and a candidate in a dev launch is refused."""
    reg = lint.load_register()
    dev = [str(c["id"]) for c in _yaml("manifest.yaml")["cases"]
           if str(c["id"]).endswith("-jr")]
    dev += [str(c["id"]) for c in _yaml("private_cases.yaml")["cases"] if c["split"] == "dev"]
    assert len(dev) == 9
    assert lint.check_dev_cases(dev, confirmatory=[], register=reg) == []
    cand = [r["id"] for r in REG["candidates"]]
    assert len(lint.check_dev_cases(cand, confirmatory=[], register=reg)) == len(cand)
    # a dev variant is a seen case, so it cannot be a confirmatory id either
    problems = lint.check_confirmatory_ids(dev, exposed=lint.seen_ids(), dev_case_ids=set())
    assert len([p for p in problems if "labs/blue/exposed_cases.yaml" in p]) == 9


def test_the_shortfall_against_the_minimum_is_derivable_from_the_register() -> None:
    """The register states the minimum and both counts; whether the confirmatory claim is
    affordable is the user's call (a descriptive study below the minimum), never implied."""
    assert 0 <= REG["confirmatory_validated"] <= REG["fresh_candidates"]
    assert max(0, REG["minimum_fresh_cases"] - REG["confirmatory_validated"]) >= 0
