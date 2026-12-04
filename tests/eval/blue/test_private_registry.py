"""Held-out private cases, registered by opaque id (amendment 2026-11-26, §7.4).

The repository commits only each private case's opaque id, corpus, split and tier
(``labs/blue/private_cases.yaml``). A private manifest outside the repo is checked
against that registry, and the confirmatory analysis checks every test run's case,
split and tier against the public manifest plus the registry.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import RecordFactory, reproduced
from test_cases import _pub, repo  # noqa: F401 - the repo fixture

from ares.cli import build_parser
from ares.eval.blue.cases import (
    OPAQUE_ID_RE,
    PRIVATE_REGISTRY,
    ManifestError,
    PrivateRegistry,
    RegisteredCase,
    case_registry,
    load_manifest,
    load_private_manifest,
    load_private_registry,
)
from ares.eval.blue.confirmatory import ConfirmatoryRefusedError, confirmatory_analysis
from ares.eval.blue.protocol import RunRecord


def test_committed_registry_holds_only_opaque_held_out_entries() -> None:
    raw = yaml.safe_load(PRIVATE_REGISTRY.read_text(encoding="utf-8"))
    assert set(raw) == {"cases"}
    assert all(set(e) == {"id", "corpus", "split", "exposure_tier"} for e in raw["cases"])
    reg = load_private_registry()
    assert reg.cases and all(OPAQUE_ID_RE.match(c.id) for c in reg.cases)
    assert {c.exposure_tier for c in reg.cases} == {"unseen"}
    # Held-out entries are `test`. The only `dev` entries allowed are the exploratory junior-report
    # variants, and each must be pre-registered by name in labs/blue/REAL_PRECOMMIT.md.
    precommit = (PRIVATE_REGISTRY.parent / "REAL_PRECOMMIT.md").read_text(encoding="utf-8")
    dev = [c.id for c in reg.cases if c.split == "dev"]
    assert {c.split for c in reg.cases} <= {"test", "dev"}
    assert all(i in precommit for i in dev)
    assert any(c.split == "test" for c in reg.cases)
    public = {c.id for c in load_manifest().cases}
    assert not public & {c.id for c in reg.cases}


def test_combined_registry_covers_public_and_private() -> None:
    reg = case_registry()
    assert reg["owasp-001"] == ("dev", "unseen")
    assert all(reg[c.id] == (c.split, "unseen") for c in load_private_registry().cases)
    assert all(reg[c.id][0] == "test" for c in load_private_registry().cases if c.split == "test")


def test_base_owasp_and_htb_cases_keep_their_registered_splits() -> None:
    reg = case_registry()
    assert {c.id for c in load_manifest().cases
            if c.id.startswith("owasp-") and c.sibling_of is None
            and reg[c.id][0] == "dev"} == {
        "owasp-001", "owasp-003", "owasp-006", "owasp-009"}
    htb = [i for i in reg if i.startswith("htb-") and not i.endswith("-jr")]
    assert htb and all(reg[i][0] == "test" for i in htb)


@pytest.mark.parametrize("bad", ["Has-Caps", "x", "a" * 41, "../etc"])
def test_registry_ids_must_be_opaque(bad: str) -> None:
    with pytest.raises(ValueError, match="must match"):
        RegisteredCase(id=bad, corpus="C-priv", split="test", exposure_tier="unseen")


def test_registry_rejects_duplicates_and_public_collisions(tmp_path: Path) -> None:
    entry = {"id": "pc-0001", "corpus": "C-priv", "split": "test", "exposure_tier": "unseen"}
    path = tmp_path / "reg.yaml"
    path.write_text(yaml.safe_dump({"cases": [entry, entry]}), encoding="utf-8")
    with pytest.raises(ManifestError, match="duplicate"):
        load_private_registry(path)
    clash = PrivateRegistry.model_validate({"cases": [{**entry, "id": "owasp-001"}]})
    with pytest.raises(ManifestError, match="collides"):
        case_registry(registry=clash)
    assert load_private_registry(tmp_path / "absent.yaml").cases == ()


# ---------------------------------------------------------------- private manifest


def _private(repo: Path, cases: list[dict[str, Any]]) -> Path:  # noqa: F811
    path = repo / "private.yaml"
    path.write_text(yaml.safe_dump({"cases": cases}), encoding="utf-8")
    return path


def _reg(**over: str) -> PrivateRegistry:
    return PrivateRegistry.model_validate({"cases": [
        {"id": "pc-0001", "corpus": "C-priv", "split": "test", "exposure_tier": "unseen",
         **over}]})


def _held_out(case_id: str = "pc-0001", **over: Any) -> dict[str, Any]:
    return _pub(case_id, corpus="C-priv", split="test", exposure_tier="unseen", **over)


def _companion(repo: Path) -> tuple[Any, ...]:  # noqa: F811
    return load_manifest(_private(repo, [_pub("pub-dev", corpus="C-priv",
                                              exposure_tier="unseen")]),
                         repo_root=repo).cases


def test_all_test_private_cases_pass_the_split_lint_with_the_public_companion(
        repo: Path) -> None:  # noqa: F811
    path = _private(repo, [_held_out("pc-0001"), _held_out("pc-0002")])
    with pytest.raises(ManifestError, match="no dev case"):
        load_manifest(path, repo_root=repo)  # alone, the corpus has no dev case
    reg = PrivateRegistry.model_validate({"cases": [
        {"id": i, "corpus": "C-priv", "split": "test", "exposure_tier": "unseen"}
        for i in ("pc-0001", "pc-0002")]})
    companion = _companion(repo)
    path = _private(repo, [_held_out("pc-0001"), _held_out("pc-0002")])
    m = load_private_manifest(path, repo_root=repo, registry=reg, public=companion)
    assert [c.id for c in m.cases] == ["pc-0001", "pc-0002"]


@pytest.mark.parametrize(("case", "reg", "match"), [
    ({"case_id": "pc-9999"}, {}, "not in the private case registry"),
    ({}, {"split": "dev"}, "split test differs"),
    ({}, {"exposure_tier": "saturated"}, "exposure_tier unseen differs"),
])
def test_private_manifest_must_match_the_registry(
        repo: Path, case: dict[str, str], reg: dict[str, str], match: str) -> None:  # noqa: F811
    companion = _companion(repo)
    path = _private(repo, [_held_out(**case)])
    with pytest.raises(ManifestError, match=match):
        load_private_manifest(path, repo_root=repo, registry=_reg(**reg), public=companion)


def test_private_id_clashing_with_the_public_manifest_is_refused(repo: Path) -> None:  # noqa: F811
    companion = _companion(repo)
    path = _private(repo, [_held_out("pub-dev")])
    with pytest.raises(ManifestError, match="also in the companion"):
        load_private_manifest(path, repo_root=repo, registry=_reg(id="pub-dev"),
                              public=companion)


# ---------------------------------------------------------------- confirmatory


def _runs(make_record: RecordFactory, cases: list[str], tier: str = "unseen"
          ) -> list[RunRecord]:
    recs = []
    for c in cases:
        for rep in range(2):
            kw = {"case_id": c, "split": "test", "commit": "new", "repetition": rep,
                  "temperature": 0.7, "exposure_tier": tier}
            recs += [make_record(f"a-{c}-{rep}", arm="ares-blue", **kw),
                     make_record(f"b-{c}-{rep}", arm="baseline-harness",
                                 oracles={"poc": reproduced()}, **kw)]
    return recs


def test_confirmatory_accepts_registered_public_and_private_cases(
        make_record: RecordFactory) -> None:
    registry = {"t1": ("test", "unseen"), "pc-0001": ("test", "unseen")}
    res = confirmatory_analysis(_runs(make_record, ["t1", "pc-0001"]), lambda _: True,
                                registry)
    assert next(h for h in res if h.id == "H1").n_pairs == 2


def test_confirmatory_refuses_an_unregistered_case(make_record: RecordFactory) -> None:
    with pytest.raises(ConfirmatoryRefusedError, match="not a pre-registered case"):
        confirmatory_analysis(_runs(make_record, ["t1", "ghost"]), lambda _: True,
                              {"t1": ("test", "unseen")})


def test_confirmatory_refuses_a_tier_that_differs_from_the_registry(
        make_record: RecordFactory) -> None:
    with pytest.raises(ConfirmatoryRefusedError, match="differs from the registry"):
        confirmatory_analysis(_runs(make_record, ["t1"]), lambda _: True,
                              {"t1": ("test", "saturated")})


def test_cli_has_the_private_manifest_flag() -> None:
    args = build_parser().parse_args(["eval", "blue", "--recompute", "r.jsonl",
                                      "--private-manifest", "~/p/manifest.yaml"])
    assert args.private_manifest == "~/p/manifest.yaml"
