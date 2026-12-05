# ARES convenience targets (add-agentops-devsecops-deploy 3.2).
# Scanners and images are digest-pinned; see .github/workflows/ for the same pins.
SHELL := /bin/bash
.SHELLFLAGS := -o pipefail -ec
PY ?= .venv/bin/python
SEMGREP := semgrep/semgrep:1.183.0@sha256:2e45517a85e13a9cca14a2a00df6bb48affd66b8ebfae1b0991cd57578362fb0
GITLEAKS := zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
TRIVY := aquasec/trivy:0.76.1@sha256:790fd66d1697395d8693d1acaa1ea702406a20f109b6fc7bac8db623eca6c06c
PYIMG := python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
# The dev screen's pre-registered hard cap (QA6-M2); `ares eval blue` also refuses a
# priced model without a cap. Override: make eval-dev MAX_SPEND_USD=0.50
MAX_SPEND_USD ?= 1.90

.PHONY: build config eval-dev scan up down lock

build:  ## the ARES CLI image
	docker compose build ares

config:  ## validate the compose file without printing it (a render inlines .env)
	docker compose --profile cli --profile observability config --quiet

eval-dev:  ## the pre-registered dev screen on the host (needs .env and the sandbox image)
	$(PY) -m ares.cli --env-file .env eval blue --split dev \
	  --arms ares-blue-single,ares-blue-phased,ares-blue-sweep \
	  --repetitions 3 --temperature 0.7 --blue-config configs/blue/dev-screen \
	  --max-spend-usd $(MAX_SPEND_USD) --out eval-out/blue/dev-screen

scan:  ## the pinned scanners, on a `git archive` export of the tracked files only
	@# The export streams into each scanner container and lives only in its
	@# filesystem (--rm), so nothing is left on the host; works in git worktrees.
	git archive HEAD | docker run --rm -i -e SEMGREP_SRC_DIRECTORY=/tmp/src --entrypoint sh $(SEMGREP) -c \
	  'mkdir -p /tmp/src && tar -x -C /tmp/src && cd /tmp/src && semgrep scan --metrics=off \
	  --disable-version-check --config p/python --config p/security-audit --config p/secrets \
	  --exclude labs --exclude exercises --error'
	docker run --rm --network none -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
	  -e GIT_CONFIG_VALUE_0='*' -v "$$(cd "$$(git rev-parse --git-common-dir)" && pwd):/repo.git:ro" \
	  -v "$(CURDIR)/.gitleaks.toml:/gitleaks.toml:ro" $(GITLEAKS) git /repo.git \
	  --log-opts=--all --redact --no-banner -c /gitleaks.toml
	git archive HEAD | docker run --rm -i --entrypoint sh $(TRIVY) -c \
	  'mkdir -p /tmp/src && tar -x -C /tmp/src \
	  && trivy fs --scanners vuln,secret --skip-dirs /tmp/src/labs --skip-dirs /tmp/src/exercises \
	     --severity HIGH,CRITICAL --exit-code 1 /tmp/src \
	  && trivy config --skip-dirs /tmp/src/labs --skip-dirs /tmp/src/exercises \
	     --severity HIGH,CRITICAL --exit-code 1 /tmp/src'

up:  ## Juice Shop on 127.0.0.1:3000 only
	docker compose up -d juice-shop

down:
	docker compose --profile observability --profile cli down

lock:  ## regenerate requirements.lock (hashed, universal: amd64 and arm64) in the pinned image
	docker run --rm -v "$(CURDIR):/w" -w /w $(PYIMG) sh -c 'pip -q install uv==0.12.22 && \
	  { sed -n 1,4p requirements.lock; uv pip compile -q --universal --python-version 3.12 \
	  --generate-hashes --no-emit-index-url --no-header --extra observability --extra store \
	  pyproject.toml requirements-build.in; } > requirements.lock.new && mv requirements.lock.new requirements.lock'

reproduce:  ## offline: lint + the tests behind every GRADING.md claim (no keys, no network)
	ruff check .
	pytest -q -o faulthandler_timeout=120 tests/test_scope_guard.py tests/game tests/live tests/app/test_pull_requests.py tests/app/test_campaign_server.py tests/app/test_events.py tests/red/test_cai_engine.py tests/red/test_cai_sandbox.py tests/app/test_orchestrator_red_wiring.py
	node --test tests/app/console.test.cjs
