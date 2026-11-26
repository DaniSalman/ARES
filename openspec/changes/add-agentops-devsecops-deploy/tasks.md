# Tasks — add-agentops-devsecops-deploy

> AUTHORIZATION & SCOPE: loopback only (Juice Shop on `127.0.0.1:3000`); no
> change to `src/ares/scope/`. Each task is one PR.

## 1. AgentOps

- [x] 1.1 `src/ares/blue/tracing.py`: `export_processors_from_env` and
  `TraceExportUnavailable`. `RunTracer(extra_processors=None)` resolves them
  from the environment. Add the `[observability]` extra
  (`opentelemetry-exporter-otlp`) to `pyproject.toml`.
  Tests: `tests/blue/test_tracing_export.py`. Nothing is exported by default,
  with an endpoint alone, or with consent alone. Both set → one batch processor,
  and the endpoint path is normalized. Extra missing → refusal. A local OTLP/HTTP
  receiver gets the spans when export is enabled.
- [x] 1.2 `docs/observability.md`: Jaeger (compose profile) and Langfuse (OTLP
  endpoint plus headers). Explain the opt-in, and say what a span carries and
  what it never carries.
- [x] 1.3 `src/ares/eval/blue/report.py` and `run.py`:
  `load_llm_latencies`, the per-condition `cost_latency` block, the top-level
  `spend`, and the Markdown "Cost and latency" section. Make `--recompute` read
  `spend.jsonl` and the cap.
  Tests: `tests/eval/blue/test_report_cost_latency.py`, on synthetic records and
  traces.

## 2. DevSecOps

- [x] 2.1 `.github/workflows/`: `codeql.yml`, `semgrep.yml`, `gitleaks.yml`,
  `pip-audit.yml`, `trivy.yml`. Re-pin `ci.yml`, `openspec-validate.yml`,
  `seed-backlog.yml` and `sync-labels.yml` by SHA, with `permissions`.
- [x] 2.2 `.github/dependabot.yml` (pip, github-actions, docker) and
  `.pre-commit-config.yaml` (ruff, gitleaks, check-yaml).
- [x] 2.3 `tests/devsecops/test_workflows.py`: every `uses:` is SHA-pinned,
  every workflow has `permissions`, and Dependabot and pre-commit parse. Run
  actionlint (pinned image) locally.
- [x] 2.4 Run semgrep, gitleaks, trivy and pip-audit once locally (pinned
  images, `labs/` and `exercises/` excluded). Fix true positives in our code,
  suppress false positives inline with a reason, and record the counts in the
  PR.

## 3. Reproducible deployment

- [ ] 3.1 TODO (cut 2026-11-26, deadline): `requirements.lock` (`pip-compile --generate-hashes`), the root
  `Dockerfile` (multi-stage, digest-pinned, non-root) and `.dockerignore`.
- [ ] 3.2 TODO (cut 2026-11-26, deadline): `docker-compose.yml` (`ares`, `juice-shop`, `observability` profile
  with `deploy/otel-collector.yaml`) and the `Makefile`.
  Tests: `tests/deploy/test_compose.py`, which checks loopback-only ports,
  digest-pinned images, and a non-root, pinned Dockerfile.
- [x] 3.3 `src/ares/store/`: models, Alembic env and the initial migration,
  the importer, and `ares db upgrade|import` in `src/ares/cli.py`. Add the
  `[store]` extra.
  Tests: `tests/store/`. The migration goes up and down on a temp DB, the
  import is idempotent, and a changed record is refused without `--replace`.
- [ ] 3.4 TODO (cut 2026-11-26, deadline; depends on 3.1/3.2). Live check:
  - build the ARES image;
  - `docker compose config`;
  - Juice Shop answers on `127.0.0.1:3000` and nothing else, then stop it.
