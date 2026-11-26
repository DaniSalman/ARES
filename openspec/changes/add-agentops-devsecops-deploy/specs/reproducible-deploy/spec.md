# Reproducible deployment

## ADDED Requirements

### Requirement: Pinned, non-root ARES image

The root `Dockerfile` SHALL:

- be multi-stage;
- pin every base image by digest;
- run as a non-root user;
- install the runtime dependencies from a hashed `requirements.lock`.

It SHALL never copy `.env` into the image.

#### Scenario: Dockerfile pins and drops root

- **WHEN** the deployment tests parse the Dockerfile
- **THEN** every `FROM` has `@sha256:`, the final stage sets a non-root
  `USER`, and `.dockerignore` excludes `.env`

### Requirement: Loopback-only compose stack

`docker-compose.yml` SHALL:

- define an `ares` CLI service that reads `.env` through `env_file` and mounts
  the repository read-only;
- define a pinned OWASP Juice Shop on `127.0.0.1:3000`;
- define an `observability` profile with an OTel collector and Jaeger.

Every published port SHALL bind `127.0.0.1`, and no image reference SHALL
float.

On the host, the CLI SHALL read `.env` only through `ares --env-file .env`.
That flag parses `KEY=VALUE` lines into the CLI's own process. No shell
sources the file, and variables already set win. The `Makefile` SHALL use
it, and SHALL never source `.env` as shell.

#### Scenario: A port open on all interfaces fails the test

- **WHEN** a service publishes `3000:3000` or `0.0.0.0:3000:3000`
- **THEN** `tests/deploy/test_compose.py` fails

#### Scenario: A floating image fails the test

- **WHEN** a service's image has no `@sha256:` digest
- **THEN** the test fails

### Requirement: Derived experiment store

An optional SQLite store (`[store]` extra) SHALL keep `experiments` and
`runs` tables, created by an Alembic migration (`ares db upgrade`) and filled
by `ares db import <runs.jsonl>`. JSONL SHALL stay the source of truth: the
store is rebuildable from it, and each `runs` row keeps the record's JSON.

#### Scenario: Migration round-trip

- **WHEN** the migration is upgraded to head and downgraded to base on a
  temporary database
- **THEN** both directions succeed, and the tables exist only after the
  upgrade

#### Scenario: Idempotent import

- **WHEN** the same `runs.jsonl` is imported twice
- **THEN** the row counts and contents are unchanged by the second import

#### Scenario: A changed record is refused

- **WHEN** a re-import has a `run_id` whose JSON differs from the stored row
- **THEN** the import refuses unless `--replace` is given
