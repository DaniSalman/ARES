# DevSecOps pipeline

## ADDED Requirements

### Requirement: Security scanning workflows

The repository SHALL have GitHub workflows for:

- CodeQL (python and actions);
- Semgrep (`p/python`, `p/security-audit`, `p/secrets`);
- gitleaks over the full git history with `--redact`;
- pip-audit;
- Trivy filesystem and config scans;
- a Trivy image scan of the Blue sandbox image.

The Semgrep and Trivy filesystem scans SHALL exclude `labs/` and `exercises/`,
which hold intentionally vulnerable content.

#### Scenario: Intentionally vulnerable labs are not scanned as our code

- **WHEN** the Semgrep or Trivy fs workflow runs
- **THEN** it excludes `labs/` and `exercises/`, while the sandbox image is
  still scanned through its own image job

### Requirement: Pinned, least-privilege workflows

Every `uses:` reference in every workflow SHALL be pinned to a full 40-hex
commit SHA. Every workflow SHALL declare top-level `permissions`, and SHALL
widen them only per job where a job needs more.

#### Scenario: A floating tag fails the test

- **WHEN** a workflow references an action by tag (for example `@v4`)
- **THEN** `tests/devsecops/test_workflows.py` fails and names the file and
  the reference

#### Scenario: Missing permissions fail the test

- **WHEN** a workflow has no top-level `permissions` key
- **THEN** the test fails

### Requirement: Dependency updates and pre-commit hooks

The repository SHALL configure:

- Dependabot for pip, github-actions and docker;
- pre-commit hooks for ruff, gitleaks and check-yaml.

#### Scenario: Configuration files parse

- **WHEN** the tests parse `.github/dependabot.yml` and
  `.pre-commit-config.yaml`
- **THEN** the three ecosystems and the three hooks are present
