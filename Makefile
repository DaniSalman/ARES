# ARES convenience targets (add-agentops-devsecops-deploy 3.2).
# Scanners and images are digest-pinned; see .github/workflows/ for the same pins.
SHELL := /bin/bash
PY ?= .venv/bin/python
SEMGREP := semgrep/semgrep:1.183.0@sha256:2e45517a85e13a9cca14a2a00df6bb48affd66b8ebfae1b0991cd57578362fb0
GITLEAKS := zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
TRIVY := aquasec/trivy:0.76.1@sha256:790fd66d1697395d8693d1acaa1ea702406a20f109b6fc7bac8db623eca6c06c
PYIMG := python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
SCAN_DIR := eval-out/scan-src

.PHONY: build config eval-dev scan up down lock

build:  ## the ARES CLI image
	docker compose build ares

config:  ## validate the compose file without printing it (a render inlines .env)
	docker compose --profile cli --profile observability config --quiet

eval-dev:  ## the pre-registered dev screen on the host (needs .env and the sandbox image)
	set -a; [ ! -f .env ] || . ./.env; set +a; \
	$(PY) -m ares.cli eval blue --split dev --arms ares-blue-single,ares-blue-phased,ares-blue-sweep \
	  --repetitions 3 --temperature 0.7 --blue-config configs/blue/dev-screen \
	  --out eval-out/blue/dev-screen

scan:  ## the pinned scanners, on an export of the tracked files only
	rm -rf $(SCAN_DIR) && mkdir -p $(SCAN_DIR)
	git archive HEAD | tar -x -C $(SCAN_DIR)
	docker run --rm -v "$(CURDIR)/$(SCAN_DIR):/src:ro" -w /src $(SEMGREP) semgrep scan --metrics=off \
	  --disable-version-check --config p/python --config p/security-audit --config p/secrets \
	  --exclude labs --exclude exercises --error
	docker run --rm --network none -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
	  -e GIT_CONFIG_VALUE_0='*' -v "$(CURDIR):/repo:ro" $(GITLEAKS) git /repo --redact \
	  --no-banner -c /repo/.gitleaks.toml
	docker run --rm -v "$(CURDIR)/$(SCAN_DIR):/src:ro" $(TRIVY) fs --scanners vuln,secret \
	  --skip-dirs /src/labs --skip-dirs /src/exercises --severity HIGH,CRITICAL --exit-code 1 /src
	docker run --rm -v "$(CURDIR)/$(SCAN_DIR):/src:ro" $(TRIVY) config --skip-dirs /src/labs \
	  --skip-dirs /src/exercises --severity HIGH,CRITICAL --exit-code 1 /src
	rm -rf $(SCAN_DIR)

up:  ## Juice Shop on 127.0.0.1:3000 only
	docker compose up -d juice-shop

down:
	docker compose --profile observability --profile cli down

lock:  ## regenerate requirements.lock (hashed, universal: amd64 and arm64) in the pinned image
	docker run --rm -v "$(CURDIR):/w" -w /w $(PYIMG) sh -c 'pip -q install uv==0.12.22 && \
	  { sed -n 1,4p requirements.lock; uv pip compile -q --universal --python-version 3.12 \
	  --generate-hashes --no-emit-index-url --no-header --extra observability --extra store \
	  pyproject.toml requirements-build.in; } > requirements.lock.new && mv requirements.lock.new requirements.lock'
