"""DevSecOps pipeline (add-agentops-devsecops-deploy 2.3).

Every workflow pins its actions and container images, declares least-privilege
``permissions``, and the scanners skip the intentionally vulnerable trees.
Dependabot and pre-commit configs parse and cover what the spec names.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
SHA_REF = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
# A docker image reference pinned by digest (the tag is optional, for readability).
PINNED_IMAGE = re.compile(r"^[\w./-]+(:[\w.-]+)?@sha256:[0-9a-f]{64}$")
# A registry image token in a `docker run` line: namespace/name:tag[@digest].
IMAGE_TOKEN = re.compile(r"^[\w.-]+(/[\w.-]+)+(:[\w.-]+)?(@sha256:[0-9a-f]{64})?$")
# Scopes a job may be granted beyond contents: read.
ALLOWED_WRITE = {"security-events", "issues"}


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text())
    assert isinstance(data, dict), path
    # PyYAML (YAML 1.1) reads the bare key `on` as True.
    if True in data:
        data["on"] = data.pop(True)
    return data


def _steps(wf: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for job in wf["jobs"].values() for s in job.get("steps", [])]


def _uses(wf: dict[str, Any]) -> list[str]:
    refs = [s["uses"] for s in _steps(wf) if "uses" in s]
    refs += [job["uses"] for job in wf["jobs"].values() if "uses" in job]
    return refs


def unpinned_refs(path: Path) -> list[str]:
    """Every ``uses:`` that is not a local path or a full 40-hex commit SHA."""
    return [f"{path.name}: {ref}" for ref in _uses(_load(path))
            if not ref.startswith("./") and not SHA_REF.match(ref)]


def unpinned_images(path: Path) -> list[str]:
    """Container images (job ``container``, ``services``, env, ``docker run``) without
    a digest."""
    wf = _load(path)
    images: list[str] = []
    for job in wf["jobs"].values():
        c = job.get("container")
        if c:
            images.append(c if isinstance(c, str) else c["image"])
        images += [s if isinstance(s, str) else s["image"]
                   for s in (job.get("services") or {}).values()]
    for env in [wf.get("env") or {}] + [j.get("env") or {} for j in wf["jobs"].values()]:
        images += [v for k, v in env.items() if k.endswith("_IMAGE")]
    for step in _steps(wf):
        run = step.get("run", "")
        if "docker run" in run:
            tokens = [t.strip("'\"\\") for t in run.split()]
            images += [t for t in tokens if IMAGE_TOKEN.match(t) and (":" in t or "@" in t)]
    return [f"{path.name}: {i}" for i in images if not PINNED_IMAGE.match(i)]


def permission_problems(path: Path) -> list[str]:
    wf = _load(path)
    problems = []
    top = wf.get("permissions")
    if top is None:
        problems.append(f"{path.name}: no top-level permissions")
    elif isinstance(top, str):
        problems.append(f"{path.name}: top-level permissions {top!r}")
    for name, job in wf["jobs"].items():
        perms = job.get("permissions", {})
        if isinstance(perms, str):
            problems.append(f"{path.name}:{name}: permissions {perms!r}")
            continue
        for scope, level in perms.items():
            if level == "write" and scope not in ALLOWED_WRITE:
                problems.append(f"{path.name}:{name}: {scope}: write")
    if isinstance(top, dict):
        problems += [f"{path.name}: top-level {s}: write" for s, lv in top.items()
                     if lv == "write" and s not in ALLOWED_WRITE]
    return problems


def test_there_are_workflows() -> None:
    names = {p.name for p in WORKFLOWS}
    assert {"codeql.yml", "semgrep.yml", "gitleaks.yml", "pip-audit.yml",
            "trivy.yml", "ci.yml"} <= names


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit_sha(path: Path) -> None:
    assert unpinned_refs(path) == []


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_container_image_is_pinned_by_digest(path: Path) -> None:
    assert unpinned_images(path) == []


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_permissions_are_declared_and_least_privilege(path: Path) -> None:
    assert permission_problems(path) == []


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_checkout_does_not_persist_credentials(path: Path) -> None:
    for step in _steps(_load(path)):
        if step.get("uses", "").startswith("actions/checkout@"):
            assert (step.get("with") or {}).get("persist-credentials") is False, path.name


def test_a_floating_tag_and_missing_permissions_are_caught(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yml"
    bad.write_text("on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
                   "    permissions: write-all\n    container: semgrep/semgrep:1.0\n"
                   "    steps:\n      - uses: actions/checkout@v4\n"
                   "      - run: docker run --rm aquasec/trivy:0.1 fs .\n")
    assert unpinned_refs(bad) == ["bad.yml: actions/checkout@v4"]
    assert permission_problems(bad) == ["bad.yml: no top-level permissions",
                                        "bad.yml:a: permissions 'write-all'"]
    assert unpinned_images(bad) == ["bad.yml: semgrep/semgrep:1.0",
                                    "bad.yml: aquasec/trivy:0.1"]


def test_scanners_skip_the_intentionally_vulnerable_trees() -> None:
    semgrep = (ROOT / ".github/workflows/semgrep.yml").read_text()
    assert "--exclude labs" in semgrep and "--exclude exercises" in semgrep
    assert all(c in semgrep for c in ("p/python", "p/security-audit", "p/secrets"))
    assert "--metrics=off" in semgrep
    trivy = _load(ROOT / ".github/workflows/trivy.yml")
    fs_runs = [s["run"] for s in trivy["jobs"]["fs-config"]["steps"] if "run" in s]
    assert len(fs_runs) == 2
    for run in fs_runs:
        assert "--skip-dirs /src/labs" in run and "--skip-dirs /src/exercises" in run
    assert any(" fs " in r for r in fs_runs) and any(" config " in r for r in fs_runs)
    image = " ".join(s.get("run", "") for s in trivy["jobs"]["sandbox-image"]["steps"])
    assert "labs/blue/sandbox" in image and " image " in image


def test_gitleaks_scans_the_whole_history_redacted() -> None:
    wf = _load(ROOT / ".github/workflows/gitleaks.yml")
    steps = wf["jobs"]["gitleaks"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 0
    run = " ".join(s.get("run", "") for s in steps)
    assert " git /repo" in run and "--redact" in run


def test_codeql_covers_python_and_actions() -> None:
    wf = _load(ROOT / ".github/workflows/codeql.yml")
    job = wf["jobs"]["analyze"]
    assert job["strategy"]["matrix"]["language"] == ["python", "actions"]
    assert job["permissions"]["security-events"] == "write"


def test_dependabot_covers_pip_actions_and_docker() -> None:
    cfg = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
    assert cfg["version"] == 2
    assert {u["package-ecosystem"] for u in cfg["updates"]} >= {
        "pip", "github-actions", "docker"}


def test_pre_commit_has_ruff_gitleaks_check_yaml_pinned() -> None:
    cfg = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    ids = {h["id"] for r in cfg["repos"] for h in r["hooks"]}
    assert {"ruff", "gitleaks", "check-yaml"} <= ids
    for repo in cfg["repos"]:
        if repo["repo"] not in ("local", "meta"):
            assert re.fullmatch(r"[0-9a-f]{40}", str(repo["rev"])), repo["repo"]


def test_gitleaks_allowlists_are_content_based_not_commit_bound() -> None:
    """QA5-6: fingerprints name commits, which a squash-merge rewrites; the allowlists
    are paths and content regexes only."""
    import tomllib

    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text())
    assert cfg["extend"]["useDefault"] is True
    lists = cfg["allowlists"]
    assert lists[0]["paths"] == ["^labs/", "^exercises/"]
    # QA6-5: the lab-tree allowlist covers only the rules the demo credentials trigger
    assert lists[0]["targetRules"] == ["curl-auth-header", "generic-api-key"]
    assert not any(a.get("commits") for a in lists)
    assert not (ROOT / ".gitleaksignore").exists()
    tokens = lists[1]
    assert tokens["targetRules"] == ["curl-auth-header"] and tokens["regexTarget"] == "secret"
    pat = re.compile(tokens["regexes"][0])
    assert pat.match("tok_mallory") and not pat.match("sk-abcdef0123456789")
    assert not pat.match("tok_mallory; real") and not pat.match("ghp_" + "a" * 36)
    fixture = lists[2]
    assert fixture["condition"] == "AND" and len(fixture["paths"]) == 1
    assert fixture["targetRules"] == ["curl-auth-header", "generic-api-key"]
    run = " ".join(s.get("run", "") for s in
                   _load(ROOT / ".github/workflows/gitleaks.yml")["jobs"]["gitleaks"]["steps"])
    assert "-c /repo/.gitleaks.toml" in run and "gitleaksignore" not in run


def test_deepseek_key_rule_exists_and_no_allowlist_covers_it() -> None:
    """QA8-3: ``sk-`` + 32 hex is a finding anywhere, labs/ and exercises/ included:
    no allowlist may name the rule or be unscoped (an unscoped one covers every rule)."""
    import tomllib

    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text())
    (rule,) = [r for r in cfg["rules"] if r["id"] == "deepseek-api-key"]
    pat = re.compile(rule["regex"])
    key = "sk-" + "0123456789abcdef" * 2
    assert pat.search(key) and pat.search(f'DEEPSEEK_API_KEY="{key}"')
    assert not pat.search("sk-" + "0123456789abcdef" * 3)           # too long
    assert not pat.search("sk-" + "0123456789abcde")                # too short
    assert not pat.search("sk-" + "0123456789ABCDEF" * 2)           # not lowercase hex
    assert "allowlists" not in rule and "allowlist" not in rule     # no per-rule allowlist
    for a in cfg["allowlists"]:
        assert "deepseek-api-key" not in a.get("targetRules", []), a["description"]
        assert a.get("targetRules"), f"unscoped allowlist would cover the rule: {a['description']}"
