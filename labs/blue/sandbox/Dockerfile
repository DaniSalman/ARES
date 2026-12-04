# syntax=docker/dockerfile:1
# ARES Blue arm/oracle sandbox (add-blue-eval-protocol task 3.8).
#
# One image for every arm (ARES and baseline alike) and for the oracle container.
# It is run only with `--network none`, a read-only root filesystem,
# `--cap-drop ALL` and `no-new-privileges` (ares.eval.blue.sandbox.container_run_argv);
# nothing is installed at run time.
#
# Build (from the repo root; network is used at build time only):
#   docker build -t ares-blue-sandbox:py3.12-node24 \
#     --build-context lab009=labs/owasp/tier-2-real-library-fixtures/009-express-open-redirect \
#     labs/blue/sandbox
# or `python -m ares.eval.blue.container build`.
#
# Base images are pinned by digest (multi-arch index digests, recorded 2026-11-24).

FROM node:24-bookworm-slim@sha256:190bcf5115694c9d3c4d654a1aa88177d77600a06d67972fd7bf4cf224f7692c AS node

# Case dependencies, baked in: lab 009's express (from its own lockfile).
FROM node AS labdeps
WORKDIR /opt/ares
COPY --from=lab009 package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund && npm cache clean --force

FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

RUN apt-get update \
 && apt-get install -y --no-install-recommends bash ca-certificates coreutils curl git \
      procps util-linux \
 && rm -rf /var/lib/apt/lists/*

# Node 24 (the OWASP labs use node:sqlite and node --test) from the official image.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && node --version && npm --version

RUN pip install --no-cache-dir pytest==8.3.4

COPY --from=labdeps /opt/ares/node_modules /opt/ares/node_modules
COPY ares-shell /usr/local/bin/ares-shell
RUN chmod 0755 /usr/local/bin/ares-shell \
 && git config --system safe.directory '*' \
 && git config --system user.email sandbox@ares.invalid \
 && git config --system user.name ares-sandbox

# HOME on the tmpfs (the root filesystem is read-only); npm never reaches a registry.
ENV HOME=/tmp \
    NODE_PATH=/opt/ares/node_modules \
    npm_config_offline=true \
    npm_config_cache=/tmp/.npm \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_INDEX=1

LABEL org.opencontainers.image.title="ares-blue-sandbox" \
      ares.python="3.12" ares.node="24" ares.pytest="8.3.4" ares.labdeps="009:express@4.21.2"

WORKDIR /workspace
CMD ["sleep", "infinity"]
