"""SDK sandbox images (JDK 17 + Maven, .NET 8) for Java and C# unit cases.

Static checks always run: every base is pinned by digest, the images extend the
base sandbox image, carry no case code, and configure offline package use. The
live check (``ARES_RUN_SANDBOX_E2E=1``, images built locally) runs each image the
way the oracle container does, with ``--network none``, and checks the toolchain
answers and egress fails.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ares.eval.blue.sandbox import egress_probe_argv

SANDBOX = Path(__file__).resolve().parents[3] / "labs" / "blue" / "sandbox"
IMAGES = {
    "jdk17-maven.Dockerfile": ("ares-blue-sandbox:py3.12-node24-jdk17", "mvn -v"),
    "dotnet8.Dockerfile": ("ares-blue-sandbox:py3.12-node24-dotnet8", "dotnet --version"),
}
DIGEST = re.compile(r"^FROM \S+@sha256:[0-9a-f]{64}( AS \w+)?$")


@pytest.mark.parametrize("name", sorted(IMAGES))
def test_bases_are_pinned_by_digest(name: str) -> None:
    lines = [ln for ln in (SANDBOX / name).read_text(encoding="utf-8").splitlines()
             if ln.startswith("FROM ")]
    assert lines[-1] == "FROM ${BASE}"
    assert all(DIGEST.match(ln) for ln in lines[:-1]), lines
    assert "ARG BASE=ares-blue-sandbox:py3.12-node24" in (SANDBOX / name).read_text()


@pytest.mark.parametrize("name", sorted(IMAGES))
def test_no_case_code_and_offline_by_default(name: str) -> None:
    text = (SANDBOX / name).read_text(encoding="utf-8")
    copies = [ln for ln in text.splitlines() if ln.startswith(("COPY", "ADD"))]
    assert copies and all("--from=" in ln for ln in copies), copies  # toolchain only
    if "maven" in name:
        assert "<offline>true</offline>" in text and "/opt/m2/repository" in text
    else:
        assert "NUGET_PACKAGES=/opt/nuget/packages" in text
        assert "DOTNET_CLI_TELEMETRY_OPTOUT=1" in text


LIVE = os.environ.get("ARES_RUN_SANDBOX_E2E") == "1"


@pytest.mark.skipif(not LIVE or not shutil.which("docker"), reason="live sandbox check")
@pytest.mark.parametrize("name", sorted(IMAGES))
def test_toolchain_runs_without_network(name: str) -> None:
    image, probe = IMAGES[name]
    docker = shutil.which("docker")
    assert docker is not None
    egress = egress_probe_argv()[-1]  # the project's own egress self-test probe
    script = f"{probe} && (bash -c '{egress}' 2>/dev/null; echo egress=$?)"
    res = subprocess.run(  # noqa: S603 - fixed argv, local image, no network
        [docker, "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",  # noqa: S108
         "--cap-drop", "ALL", "--security-opt", "no-new-privileges", image, "sh", "-c", script],
        capture_output=True, text=True, timeout=120, check=False)
    assert res.returncode == 0, res.stderr
    assert "egress=1" in res.stdout
