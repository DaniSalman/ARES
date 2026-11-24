# Add AgentOps observability, a DevSecOps pipeline and a reproducible deployment

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES.
> The only target any part of this change starts is OWASP Juice Shop, bound to
> `127.0.0.1:3000` (docs/RULES_OF_ENGAGEMENT.md, primary target). Blue arm code
> still runs in `--network none` containers through `GuardedRunner` →
> `ScopeGuard`. This change does NOT modify `src/ares/scope/` and does not touch
> the Red agent's tool access. No cai-framework dependency is added.

## Why

ARES now runs real-model evaluations with a dollar cap, but:

- **AgentOps:** traces stay in per-run JSONL files. There is no way to look at
  spans in a standard viewer (Jaeger, Langfuse). The report also has no latency
  figures or cost-per-run distribution, and it does not compare spend with the
  cap.
- **DevSecOps:** CI runs ruff and pytest only. Nothing covers:
  - code scanning (CodeQL, Semgrep);
  - secret scanning of the git history;
  - dependency auditing;
  - container and IaC scanning;
  - dependency updates.

  The existing workflows use floating action tags.
- **Deployment:** reproducing a run means hand-installing the package. There is
  no pinned image, no lock file, no one-command way to start the authorized
  target, and no queryable store of past experiments.

## What Changes

**AgentOps**
- Optional OTLP span export from `ares.blue.tracing`, behind a new
  `[observability]` extra.
  - It is **off by default**. It is enabled only when both of these hold:
    - an endpoint is set (`ARES_OTLP_ENDPOINT` or `OTEL_EXPORTER_OTLP_ENDPOINT`);
    - `ARES_ALLOW_TRACE_EXPORT=1`.
- `docs/observability.md`: Jaeger (local) and Langfuse (its OTLP endpoint). It
  states clearly that spans carry tool arguments (lab code), which leave the
  machine only on that opt-in.
- A per-condition "cost and latency" block in `summary.json` and a matching
  `summary.md` section. A top-level "spend vs cap" entry.

**DevSecOps** (files only, validated locally)
- Workflows: CodeQL, Semgrep, gitleaks, pip-audit and Trivy.
  - Every action is pinned by commit SHA.
  - Every workflow sets least-privilege `permissions`.
- Dependabot (pip, github-actions, docker) and `.pre-commit-config.yaml`
  (ruff, gitleaks, check-yaml).
- The existing workflows are re-pinned by SHA with explicit `permissions`.
- A test that enforces the SHA pins and the `permissions` key. actionlint is
  also run.

**Deployment**
- A root multi-stage `Dockerfile`:
  - pinned base digest;
  - non-root user;
  - installs from a hashed `requirements.lock`.
- `docker-compose.yml`:
  - `ares` CLI service: repo mounted read-only, an output volume, `.env` through `env_file`;
  - a pinned Juice Shop on `127.0.0.1:3000`;
  - an `observability` profile with an otel-collector and Jaeger, loopback only.
- A `Makefile`: `build`, `eval-dev`, `scan`, `up`, `down`.
- A `[store]` extra: SQLite + SQLAlchemy + Alembic, with `ares db upgrade` and
  `ares db import <runs.jsonl>`. JSONL stays the source of truth.

## Out of scope (v1)

- Hosting any collector, Langfuse or Jaeger anywhere but loopback.
- Pushing images to a registry, or deploying anywhere but the local machine.
- Making the new security workflows required checks. That is the team's
  decision on GitHub.
- Any change to the scope allowlist, the eval metrics, or the arms.
- Replacing JSONL as the record of truth. The database is a derived, rebuildable
  index.

## Impact

- `src/ares/blue/tracing.py`:
  - env-gated exporter factory;
  - `RunTracer` picks it up by default.
- `src/ares/eval/blue/report.py` and `run.py`: cost and latency block, spend vs
  cap.
- `src/ares/store/` (new): models, Alembic migrations, importer.
- `src/ares/cli.py`: `ares db upgrade|import`.
- `pyproject.toml`: `[observability]` and `[store]` extras.
- New repo-root files:
  - `Dockerfile`, `docker-compose.yml`, `requirements.lock`;
  - `Makefile`, `.pre-commit-config.yaml`;
  - `deploy/otel-collector.yaml`;
  - `docs/observability.md`.
- New files under `.github/`: workflows and `dependabot.yml`.
- New tests:
  - `tests/blue/test_tracing_export.py`;
  - `tests/eval/blue/test_report_cost_latency.py`;
  - `tests/devsecops/`;
  - `tests/deploy/`;
  - `tests/store/`.
