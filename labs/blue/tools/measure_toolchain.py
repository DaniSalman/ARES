"""Measure the build-tool failures the REAL-JR diagnosis inferred (v2 task 0.2; NO model).

    PYTHONPATH=src .venv/bin/python labs/blue/tools/measure_toolchain.py --live \\
        [--image IMAGE] [--repeat 2] [--timeout 120] [--out measurements.json]

Runs the build and test commands the diagnosis saw (restore, build and test of a .NET
solution, of a Python tree and of a Node tree, plus a few toolchains the sandbox image may
lack) in the evaluation sandbox (``--network none``, protected-path rules as for any arm)
against SYNTHETIC fixtures written here, and records per command: exit code, duration and
the first 200 characters of output. Every command is run ``--repeat`` times in the same
container so the repeat behaviour (same output prefix? same duration?) is measured too.

The output classes and durations decide the v2 guard's ``fast_fail_s``,
``family_threshold`` and family list, and whether the family rule is kept
(design §4.3, open question 3): :func:`recommend` states the rule it applies.

A run on a private case's tree (``--tree DIR``, the **(private)** variant of the task) prints
and writes AGGREGATES ONLY (per family: counts, exit codes, duration range, whether the
output prefix repeats); its per-command rows and output text never leave the process.

Nothing here calls a model, opens a socket or touches a held-out case.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

HEAD_CHARS = 200
FAST_CANDIDATES_S = (0.5, 1.0, 2.0, 3.0, 5.0)
INSTANT_S = 5.0  # a failure faster than this is a candidate "fast failure"


@dataclass(frozen=True)
class Probe:
    """One command to measure: the toolchain family it belongs to and its fixture."""

    family: str
    fixture: str
    cmd: str


@dataclass(frozen=True)
class Measurement:
    family: str
    fixture: str
    cmd: str
    attempt: int
    exit_code: int
    duration_s: float
    timed_out: bool
    head: str


CSHARP_SDK_TYPE = "9A19103F-16F7-4668-BE54-9A1E7A4F7556"  # SDK-style C# project


def solution(projects: Sequence[tuple[str, str, str]]) -> str:
    """A VS ``.sln`` for ``(name, relative csproj path, guid)`` projects WITH the solution and
    project configuration sections: without them ``dotnet restore|build|test`` finds no project
    in the solution ("Unable to find a project to restore!"), warns and exits 0, so the probe
    would measure nothing (found while re-measuring after the v2 task 0.5b fix)."""
    out = ["Microsoft Visual Studio Solution File, Format Version 12.00",
           "# Visual Studio Version 17", "VisualStudioVersion = 17.0.31903.59",
           "MinimumVisualStudioVersion = 10.0.40219.1"]
    for name, path, guid in projects:
        out += [f'Project("{{{CSHARP_SDK_TYPE}}}") = "{name}", "{path}", "{{{guid}}}"',
                "EndProject"]
    out += ["Global", "\tGlobalSection(SolutionConfigurationPlatforms) = preSolution",
            "\t\tDebug|Any CPU = Debug|Any CPU", "\t\tRelease|Any CPU = Release|Any CPU",
            "\tEndGlobalSection", "\tGlobalSection(ProjectConfigurationPlatforms) = postSolution"]
    for _name, _path, guid in projects:
        for cfg in ("Debug", "Release"):
            out += [f"\t\t{{{guid}}}.{cfg}|Any CPU.ActiveCfg = {cfg}|Any CPU",
                    f"\t\t{{{guid}}}.{cfg}|Any CPU.Build.0 = {cfg}|Any CPU"]
    out += ["\tEndGlobalSection", "EndGlobal", ""]
    return "\n".join(out)


FIXTURES: dict[str, dict[str, str]] = {
    "dotnet": {
        "App.sln": solution([
            ("App", "src/App/App.csproj", "11111111-1111-1111-1111-111111111111"),
            ("App.Tests", "tests/App.Tests/App.Tests.csproj",
             "22222222-2222-2222-2222-222222222222")]),
        "src/App/App.csproj": (
            '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
            "    <OutputType>Exe</OutputType>\n    <TargetFramework>net8.0</TargetFramework>\n"
            "  </PropertyGroup>\n  <ItemGroup>\n"
            '    <PackageReference Include="Newtonsoft.Json" Version="13.0.3" />\n'
            "  </ItemGroup>\n</Project>\n"),
        "src/App/Program.cs": 'System.Console.WriteLine("hello");\n',
        "tests/App.Tests/App.Tests.csproj": (
            '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
            "    <TargetFramework>net8.0</TargetFramework>\n  </PropertyGroup>\n  <ItemGroup>\n"
            '    <PackageReference Include="xunit" Version="2.9.0" />\n'
            '    <PackageReference Include="Microsoft.NET.Test.Sdk" Version="17.11.0" />\n'
            "  </ItemGroup>\n</Project>\n"),
        "tests/App.Tests/UnitTest1.cs": (
            "public class UnitTest1 { [Xunit.Fact] public void T() { } }\n"),
    },
    # a solution with NO package reference: restore, build and run need no NuGet feed, so they
    # show what the sandbox allows once its HOME is writable (v2 task 0.5)
    "dotnet-nopkg": {
        "nopkg/App.sln": solution([
            ("App", "src/App/App.csproj", "33333333-3333-3333-3333-333333333333")]),
        "nopkg/src/App/App.csproj": (
            '<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n'
            "    <OutputType>Exe</OutputType>\n    <TargetFramework>net8.0</TargetFramework>\n"
            "  </PropertyGroup>\n</Project>\n"),
        "nopkg/src/App/Program.cs": 'System.Console.WriteLine("hello");\n',
    },
    "python": {
        "app.py": "def add(a, b):\n    return a + b\n",
        "tests/test_app.py": ("from app import add\n\n\ndef test_add():\n"
                              "    assert add(1, 2) == 3\n"),
    },
    "node": {
        "package.json": json.dumps({
            "name": "synthetic", "version": "1.0.0",
            "scripts": {"test": "node test.js", "build": "node build.js"},
            "dependencies": {"left-pad": "1.3.0"}}, indent=2) + "\n",
        "test.js": "console.log('ok');\n",
        "build.js": "require('left-pad');\n",
    },
    "other": {
        "pom.xml": ('<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0'
                    "</modelVersion><groupId>x</groupId><artifactId>y</artifactId>"
                    "<version>1</version></project>\n"),
        "go.mod": "module example.com/x\n\ngo 1.22\n",
        "Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\nedition = "2021"\n',
        "Makefile": "all:\n\t@echo built\n",
    },
}

PROBES: tuple[Probe, ...] = (
    Probe("dotnet", "dotnet", "dotnet restore App.sln"),
    Probe("dotnet", "dotnet", "dotnet build App.sln --no-restore"),
    Probe("dotnet", "dotnet", "dotnet build App.sln"),
    Probe("dotnet", "dotnet", "dotnet test App.sln"),
    Probe("dotnet-nopkg", "dotnet-nopkg", "cd nopkg && dotnet restore App.sln"),
    Probe("dotnet-nopkg", "dotnet-nopkg", "cd nopkg && dotnet build App.sln"),
    Probe("dotnet-nopkg", "dotnet-nopkg", "cd nopkg && dotnet run --project src/App"),
    Probe("pytest", "python", "pytest -q -p no:cacheprovider"),
    Probe("pytest", "python", "python -m pytest -q -p no:cacheprovider"),
    Probe("npm", "node", "npm install"),
    Probe("npm", "node", "npm test"),
    Probe("npm", "node", "npm run build"),
    Probe("mvn", "other", "mvn -q -o package"),
    Probe("gradle", "other", "gradle --offline build"),
    Probe("go", "other", "go build ./..."),
    Probe("cargo", "other", "cargo build --offline"),
    Probe("make", "other", "make"),
)

# A sandbox exec: (command, timeout_s) -> (exit code, wall seconds, stdout+stderr, timed out)
Executor = Callable[[str, float], tuple[int, float, str, bool]]


def write_fixture(root: Path, name: str) -> None:
    for rel, body in FIXTURES[name].items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def measure(execute: Executor, probes: Sequence[Probe] = PROBES, *, repeat: int = 2,
            timeout: float = 120.0) -> list[Measurement]:
    """Run each probe ``repeat`` times and record exit code, duration and the output head."""
    if repeat < 1:
        raise ValueError("repeat must be at least 1")
    out: list[Measurement] = []
    for probe in probes:
        for attempt in range(1, repeat + 1):
            rc, secs, text, timed_out = execute(probe.cmd, timeout)
            out.append(Measurement(probe.family, probe.fixture, probe.cmd, attempt, rc,
                                   round(secs, 3), timed_out, text.strip()[:HEAD_CHARS]))
    return out


@dataclass
class FamilyStats:
    family: str
    runs: int = 0
    failures: int = 0
    exit_codes: list[int] = field(default_factory=list)
    min_s: float = 0.0
    median_s: float = 0.0
    max_s: float = 0.0
    fast_failures: int = 0
    timeouts: int = 0
    # True when every command of the family that failed fast returned the same first
    # HEAD_CHARS characters on its repeats
    prefix_repeats: bool = False


def aggregate(rows: Sequence[Measurement]) -> dict[str, FamilyStats]:
    """Per-family aggregates (no output text): what a private-tree run may publish."""
    out: dict[str, FamilyStats] = {}
    for fam in sorted({r.family for r in rows}):
        mine = [r for r in rows if r.family == fam]
        durations = [r.duration_s for r in mine]
        st = FamilyStats(fam, runs=len(mine), exit_codes=sorted({r.exit_code for r in mine}),
                         min_s=min(durations), median_s=statistics.median(durations),
                         max_s=max(durations))
        st.failures = sum(1 for r in mine if r.exit_code != 0 and not r.timed_out)
        st.timeouts = sum(1 for r in mine if r.timed_out)
        fast = [r for r in mine if r.exit_code != 0 and not r.timed_out
                and r.duration_s < INSTANT_S]
        st.fast_failures = len(fast)
        by_cmd: dict[str, list[Measurement]] = {}
        for r in fast:
            by_cmd.setdefault(r.cmd, []).append(r)
        repeated = [rs for rs in by_cmd.values() if len(rs) >= 2]
        st.prefix_repeats = bool(repeated) and all(
            len({r.head for r in rs}) == 1 for rs in repeated)
        out[fam] = st
    return out


@dataclass(frozen=True)
class Recommendation:
    fast_fail_s: float
    family_threshold: int
    families: tuple[str, ...]
    keep_family_rule: bool
    rule: str


def recommend(rows: Sequence[Measurement]) -> Recommendation:
    """The values design §4.3 asks task 0.2 to decide, from the measurements.

    Rule (stated in the output): a family is a *fast-failing* family when at least one of its
    commands failed (nonzero, no timeout) in under :data:`INSTANT_S` seconds on every repeat
    with the same first 200 characters of output AND no command of the family succeeded
    (a family in which some command exited 0, such as ``pytest`` or ``npm`` on the measured
    fixtures, runs the user's code: its fast failures depend on the code, so an edit CAN
    change them and the family rule would be a false positive; such a family is left out).
    ``fast_fail_s`` is the smallest of {0.5, 1, 2, 3, 5} that is at least 1.5 x the slowest
    such failure (1.0 when there is none); ``family_threshold`` is 2 when every
    fast-failing command repeated its output prefix (3 otherwise); the family rule is kept
    only when at least one family fails fast and identically.
    """
    stats = aggregate(rows)
    succeeded = {r.family for r in rows if r.exit_code == 0 and not r.timed_out}
    fast_fams: list[str] = []
    slowest = 0.0
    all_identical = True
    by_cmd: dict[tuple[str, str], list[Measurement]] = {}
    for r in rows:
        by_cmd.setdefault((r.family, r.cmd), []).append(r)
    for (fam, _cmd), rs in sorted(by_cmd.items()):
        if len(rs) < 2 or fam in succeeded:
            continue
        fails = [r for r in rs if r.exit_code != 0 and not r.timed_out
                 and r.duration_s < INSTANT_S]
        if len(fails) != len(rs):
            continue
        if len({r.head for r in rs}) != 1:
            all_identical = False
            continue
        if fam not in fast_fams:
            fast_fams.append(fam)
        slowest = max(slowest, max(r.duration_s for r in rs))
    fast_fail_s = 1.0
    if fast_fams:
        fast_fail_s = next((c for c in FAST_CANDIDATES_S if c >= 1.5 * slowest),
                           FAST_CANDIDATES_S[-1])
    threshold = 2 if all_identical else 3
    keep = bool(fast_fams)
    families = tuple(sorted(f for f in fast_fams if f in stats))
    rule = ("fast-failing family: a command failed (nonzero, not timed out) in under "
            f"{INSTANT_S:g}s on every repeat with the same first {HEAD_CHARS} characters; "
            "fast_fail_s = smallest of 0.5/1/2/3/5 that is >= 1.5 x the slowest such "
            "failure; a family in which any command succeeded is code-dependent and is left "
            "out; family_threshold = 2 when every such command repeated its prefix, else 3; "
            "the family rule is kept only if some family fails fast and identically")
    return Recommendation(fast_fail_s, threshold, families, keep, rule)


def report(rows: Sequence[Measurement], *, aggregates_only: bool) -> dict[str, Any]:
    stats = aggregate(rows)
    rec = recommend(rows)
    data: dict[str, Any] = {
        "families": {k: asdict(v) for k, v in stats.items()},
        "recommendation": asdict(rec),
    }
    if not aggregates_only:
        data["measurements"] = [asdict(r) for r in rows]
    return data


def _docker_executor(workspace: Path, image: str) -> tuple[Executor, Callable[[], None]]:
    """An executor over the evaluation sandbox (``--network none``) on ``workspace``."""
    from ares.eval.blue.container import DockerSandbox, host_user
    from ares.eval.blue.sandbox import SandboxSpec
    from ares.scope import ScopeGuard
    from ares.scope.allowlist import load_allowlist
    from ares.tooling.runner import GuardedRunner

    host = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    sandbox = DockerSandbox(host, SandboxSpec(image=image, workspace=workspace,
                                              user=host_user())).start()

    def execute(cmd: str, timeout: float) -> tuple[int, float, str, bool]:
        res = sandbox.exec(["bash", "-lc", cmd], timeout=timeout)
        text = res.stdout + ("\n" + res.stderr if res.stderr else "")
        return res.returncode, res.duration_s, text, res.timed_out

    return execute, sandbox.stop


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--live", action="store_true",
                    help="run in the Docker evaluation sandbox (default: print the plan)")
    ap.add_argument("--image", default="ares-blue-sandbox:py3.12-node24-dotnet8")
    ap.add_argument("--repeat", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--out", type=Path, default=None, help="write the JSON report here")
    ap.add_argument("--tree", type=Path, default=None,
                    help="measure this (private) tree instead of the synthetic fixtures; "
                         "aggregates only are printed and written")
    ap.add_argument("--family", action="append", default=None,
                    help="restrict to these probe families (repeatable)")
    ap.add_argument("--cmd", action="append", default=None, metavar="FAMILY=COMMAND",
                    help="with --tree: the commands to measure (repeatable)")
    args = ap.parse_args(argv)
    probes = tuple(p for p in PROBES if not args.family or p.family in args.family)
    if args.tree is not None:
        if not args.cmd:
            ap.error("--tree needs at least one --cmd FAMILY=COMMAND")
        probes = tuple(Probe(c.split("=", 1)[0], "tree", c.split("=", 1)[1])
                       for c in args.cmd if "=" in c)
    if not args.live:
        for p in probes:
            print(f"{p.family:8} {p.fixture:7} {p.cmd}")
        print("(dry run: pass --live to run these in the sandbox)")
        return 0
    private = args.tree is not None
    with tempfile.TemporaryDirectory(prefix="ares-toolchain-") as tmp:
        root = Path(tmp) / "ws"
        root.mkdir()
        if private:
            import shutil

            shutil.copytree(args.tree, root, dirs_exist_ok=True, symlinks=False)
        else:
            for name in FIXTURES:
                write_fixture(root, name)
        execute, stop = _docker_executor(root, args.image)
        try:
            rows = measure(execute, probes, repeat=args.repeat, timeout=args.timeout)
        finally:
            stop()
    data = report(rows, aggregates_only=private)
    text = json.dumps(data, indent=2, sort_keys=True)
    print(text)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
