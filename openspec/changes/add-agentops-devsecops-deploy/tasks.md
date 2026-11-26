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

- [x] 3.1 `requirements.lock` (hashed; generated with `uv pip compile --universal`
  instead of pip-compile, see design §4 *As built*), the root `Dockerfile`
  (multi-stage, digest-pinned, non-root) and `.dockerignore`.
- [x] 3.2 `docker-compose.yml` (`ares`, `juice-shop`, `observability` profile
  with `deploy/otel-collector.yaml`) and the `Makefile`.
  Tests: `tests/deploy/test_compose.py`, which checks loopback-only ports,
  digest-pinned images, and a non-root, pinned Dockerfile.
- [x] 3.3 `src/ares/store/`: models, Alembic env and the initial migration,
  the importer, and `ares db upgrade|import` in `src/ares/cli.py`. Add the
  `[store]` extra.
  Tests: `tests/store/`. The migration goes up and down on a temp DB, the
  import is idempotent, and a changed record is refused without `--replace`.
- [x] 3.4 Live check (2026-11-26):
  - `make build`: the image builds from the hashed lock and runs as uid
    10001; `/out` and the `ares-out` volume are writable; the mounted repo is
    read-only;
  - `docker compose config --quiet` passes;
  - Juice Shop answered on `127.0.0.1:3000` only (the LAN address and `[::1]`
    were refused), then `make down`;
  - the observability profile: Jaeger on `127.0.0.1:16686`, OTLP/HTTP on
    `127.0.0.1:4318`, nothing on the LAN address. One FakeLLM loop with export
    on (no model call) produced its `chat` and `execute_tool` spans in Jaeger.
    The first collector pull, made while the disk was full, was corrupt
    (SIGSEGV); it was re-pulled by the same digest;
  - `make scan`: semgrep 0 findings (239 rules, 193 files); gitleaks
    179 commits (all refs), no leaks; trivy fs and config 0.
