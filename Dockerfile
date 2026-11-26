# syntax=docker/dockerfile:1
# ARES CLI image (add-agentops-devsecops-deploy 3.1): multi-stage, digest-pinned,
# non-root, dependencies installed only from the hashed requirements.lock.
#
#   docker compose build ares        (or: make build)
#
# .env is never copied (see .dockerignore); compose passes it at run time.

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/ares
WORKDIR /src
COPY requirements.lock ./
# Every dependency, the build backend included, is pinned and hash-checked.
RUN /opt/ares/bin/pip install --require-hashes --no-deps -r requirements.lock
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# ARES itself: no dependency resolution, no isolated build env (nothing unhashed).
RUN /opt/ares/bin/pip install --no-deps --no-build-isolation .

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS runtime
ENV PATH=/opt/ares/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    LITELLM_MODE=PRODUCTION
COPY --from=build /opt/ares /opt/ares
# /out must exist in the image owned by 10001 (QA6-4): an empty named volume
# (compose's ares-out) is initialised from it, so the non-root user can write
# the ledger, reports and store there.
RUN groupadd --system --gid 10001 ares \
 && useradd --system --uid 10001 --gid ares --home-dir /home/ares --create-home ares \
 && install -d -o 10001 -g 10001 -m 0750 /out
USER 10001:10001
# A one-shot CLI, not a service: there is nothing to health-check (trivy DS-0026).
HEALTHCHECK NONE
WORKDIR /repo
ENTRYPOINT ["ares"]
CMD ["--help"]
