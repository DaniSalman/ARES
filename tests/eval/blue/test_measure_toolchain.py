"""``labs/blue/tools/measure_toolchain.py`` (v2 task 0.2): the toolchain measurement.

A fake executor stands in for the sandbox: no Docker, no model, no network.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

from ares.eval.blue.cases import REPO_ROOT

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "measure_toolchain.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_toolchain", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["measure_toolchain"] = mod  # dataclasses resolve their module by name
    spec.loader.exec_module(mod)
    return mod


mt = _load()


def _exec(script: dict[str, list[tuple[int, float, str, bool]]]):  # type: ignore[no-untyped-def]
    """An executor replaying ``script[cmd]`` per call (last entry repeats)."""
    seen: dict[str, int] = {}

    def run(cmd: str, timeout: float) -> tuple[int, float, str, bool]:
        i = seen.get(cmd, 0)
        seen[cmd] = i + 1
        steps = script[cmd]
        return steps[min(i, len(steps) - 1)]

    return run


def test_measure_records_exit_code_duration_and_the_first_200_characters() -> None:
    long = "error NU1301: unable to load the service index " + "x" * 400
    probes = (mt.Probe("dotnet", "dotnet", "dotnet restore"),)
    rows = mt.measure(_exec({"dotnet restore": [(1, 0.4321, long, False)]}), probes, repeat=2)
    assert [r.attempt for r in rows] == [1, 2]
    assert all(r.exit_code == 1 and r.duration_s == pytest.approx(0.432) for r in rows)
    assert all(len(r.head) == 200 and r.head.startswith("error NU1301") for r in rows)
    assert all(r.family == "dotnet" and not r.timed_out for r in rows)


def test_measure_refuses_a_repeat_below_one() -> None:
    with pytest.raises(ValueError, match="repeat"):
        mt.measure(_exec({}), repeat=0)


def test_instant_identical_failures_keep_the_family_rule() -> None:
    probes = (mt.Probe("dotnet", "dotnet", "dotnet build"), mt.Probe("npm", "node", "npm test"))
    rows = mt.measure(_exec({
        "dotnet build": [(1, 0.8, "NU1301 offline", False)],
        "npm test": [(0, 2.0, "ok", False)]}), probes, repeat=2)
    rec = mt.recommend(rows)
    assert rec.keep_family_rule and rec.families == ("dotnet",)
    assert rec.family_threshold == 2
    assert rec.fast_fail_s == 2.0  # 1.5 x 0.8 = 1.2 -> the next candidate, 2.0
    assert "fast-failing family" in rec.rule


def test_slow_or_timed_out_failures_are_not_a_fast_family() -> None:
    probes = (mt.Probe("npm", "node", "npm install"), mt.Probe("mvn", "other", "mvn package"))
    rows = mt.measure(_exec({
        "npm install": [(-1, 100.0, "", True)],     # timed out
        "mvn package": [(1, 40.0, "no route", False)]}), probes, repeat=2)
    rec = mt.recommend(rows)
    assert not rec.keep_family_rule and rec.families == () and rec.fast_fail_s == 1.0
    stats = mt.aggregate(rows)
    assert stats["npm"].timeouts == 2 and stats["mvn"].fast_failures == 0


def test_non_identical_fast_failures_drop_the_rule_and_raise_the_threshold() -> None:
    probes = (mt.Probe("go", "other", "go build"), mt.Probe("make", "other", "make"))
    outputs = iter(["a", "b", "same", "same"])
    rows = mt.measure(lambda cmd, t: (1, 0.2, next(outputs), False), probes, repeat=2)
    rec = mt.recommend(rows)
    assert rec.family_threshold == 3 and rec.families == ("make",)


def test_aggregates_carry_no_output_text() -> None:
    probes = (mt.Probe("dotnet", "dotnet", "dotnet restore"),)
    rows = mt.measure(_exec({"dotnet restore": [(1, 0.5, "SECRET-OUTPUT-TEXT", False)]}),
                      probes, repeat=2)
    full = json.dumps(mt.report(rows, aggregates_only=False))
    only = json.dumps(mt.report(rows, aggregates_only=True))
    assert "SECRET-OUTPUT-TEXT" in full and "measurements" in full
    assert "SECRET-OUTPUT-TEXT" not in only and "measurements" not in only
    assert "dotnet restore" not in only  # not even the command: aggregates per family only
    assert json.loads(only)["families"]["dotnet"]["prefix_repeats"] is True


def test_fixtures_are_synthetic_and_written_into_the_tree(tmp_path: Path) -> None:
    for name in mt.FIXTURES:
        mt.write_fixture(tmp_path, name)
    assert (tmp_path / "App.sln").is_file() and (tmp_path / "tests/test_app.py").is_file()
    assert (tmp_path / "package.json").is_file()
    assert all(p.fixture in mt.FIXTURES for p in mt.PROBES)
    families = {p.family for p in mt.PROBES}
    assert {"dotnet", "pytest", "npm"} <= families


def test_dry_run_runs_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    assert mt.main([]) == 0
    out = capsys.readouterr().out
    assert "dotnet restore App.sln" in out and "dry run" in out


def test_private_tree_needs_explicit_commands() -> None:
    with pytest.raises(SystemExit):
        mt.main(["--live", "--tree", "/nonexistent"])


def test_a_family_in_which_some_command_succeeds_is_code_dependent() -> None:
    """pytest / npm: a fast identical failure of a runner of the user's code is not an
    environment fact (an edit can change it), so the family rule must not list them."""
    probes = (mt.Probe("pytest", "python", "pytest -q"),
              mt.Probe("pytest", "python", "python -m pytest -q"),
              mt.Probe("dotnet", "dotnet", "dotnet build"))
    rows = mt.measure(_exec({
        "pytest -q": [(2, 0.26, "collection error", False)],
        "python -m pytest -q": [(0, 0.18, "1 passed", False)],
        "dotnet build": [(1, 0.12, "IOException NuGet-Migrations", False)]}), probes, repeat=2)
    rec = mt.recommend(rows)
    assert rec.families == ("dotnet",) and rec.keep_family_rule
    assert rec.fast_fail_s == 0.5  # 1.5 x 0.12 s


def test_measured_sandbox_numbers_decide_the_recorded_family_list() -> None:
    """The numbers measured on 2026-11-29 in the dotnet8 sandbox image (aggregates)."""
    def r(fam: str, cmd: str, rc: int, s: float, head: str) -> list[object]:
        return [mt.Measurement(fam, "f", cmd, i, rc, s, False, head) for i in (1, 2)]

    rows = [*r("dotnet", "dotnet restore", 1, 0.242, "IOException NuGet-Migrations"),
            *r("dotnet", "dotnet test", 1, 0.12, "IOException NuGet-Migrations"),
            *r("npm", "npm install", 1, 0.839, "ENOTCACHED"), *r("npm", "npm test", 0, 0.12, "ok"),
            *r("pytest", "pytest -q", 2, 0.259, "ERRORS"), *r("pytest", "python -m pytest", 0,
                                                              0.18, "1 passed"),
            *r("mvn", "mvn package", 127, 0.063, "mvn: command not found"),
            *r("go", "go build", 127, 0.051, "go: command not found")]
    rec = mt.recommend(rows)  # type: ignore[arg-type]
    assert rec.families == ("dotnet", "go", "mvn")
    assert rec.fast_fail_s == 0.5 and rec.family_threshold == 2 and rec.keep_family_rule


def test_the_dotnet_solution_fixtures_carry_configuration_sections() -> None:
    """Without the solution and project configuration sections ``dotnet restore`` finds no
    project in the .sln, warns and exits 0: the probe would measure nothing."""
    for key in ("App.sln", "nopkg/App.sln"):
        sln = (mt.FIXTURES["dotnet"] | mt.FIXTURES["dotnet-nopkg"])[key]
        assert "GlobalSection(SolutionConfigurationPlatforms)" in sln
        assert "GlobalSection(ProjectConfigurationPlatforms)" in sln
        assert ".Debug|Any CPU.Build.0" in sln
    assert mt.FIXTURES["dotnet"]["App.sln"].count("\nProject(") == 2
