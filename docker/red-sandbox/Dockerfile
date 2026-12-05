# syntax=docker/dockerfile:1
# ARES Red-agent sandbox image.
#
# A minimal, hardened image whose ONLY job is to run "our CAI" (the cai-framework
# redteam_agent + ARES's first-class exploit_sqli tool) under containment, so the
# agent's unsandboxed host shell (generic_linux_command + CAI_YOLO) can never
# reach the host filesystem. At run time the engine mounts a single per-run
# scratch dir at /work and nothing else (no $HOME, no repo, no docker socket).
#
# BUILD CONTEXT = the ARES repo root (the COPY paths below are repo-relative):
#     docker build -t ares-red-sandbox:latest -f docker/red-sandbox/Dockerfile .
#
# See ./README.md for the full build + hardening notes.

FROM python:3.12-slim

# git: to pip-install the git-pinned cai-framework snapshot. curl: CAI's redteam
# agent hard-requires it (its shell HTTP tool) and refuses to start without it.
# (python:3.12-slim ships neither.) Keep apt minimal and drop the lists after.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl \
    && rm -rf /var/lib/apt/lists/*

# CAI (exact git pin from pyproject.toml) + sqlmap via pip (no apt for sqlmap).
#
# We clone the repo ourselves (non-recursive) and `pip install` from the local
# tree, rather than `pip install git+...`. The pin carries three BENCHMARK
# submodules (cti_bench / seceval / cybermetric) that pip's VCS path would try to
# `git submodule update --init --recursive`; one is inaccessible, which fails the
# whole install. Those submodules are benchmark DATA, not part of the runtime
# `cai` package, so a local-dir install (which never touches submodules) is both
# correct and reproducible. pip installs a `sqlmap` console script to /usr/local/bin.
ARG CAI_COMMIT=6dc79257777f5f1c9500b4d2319935d34a47412e
# A depth-1 fetch of ONLY the pinned commit (no history, no submodules) over
# HTTP/1.1 with retries. The full-history clone over HTTP/2 was large and flaky
# ("RPC failed ... stream not closed cleanly"); fetching one commit is small and
# reproducible. Retries absorb transient registry/network stalls.
RUN --mount=type=cache,target=/root/.cache/pip \
    git config --global http.version HTTP/1.1 \
    && git config --global http.postBuffer 524288000 \
    && mkdir -p /tmp/cai && cd /tmp/cai && git init -q \
    && git remote add origin https://github.com/aliasrobotics/cai.git \
    && for i in 1 2 3 4 5; do \
         git fetch --depth 1 origin "${CAI_COMMIT}" && break; \
         echo "cai fetch attempt $i failed; retrying"; sleep 8; \
       done \
    && git checkout -q FETCH_HEAD \
    && pip install --timeout 300 --retries 20 --prefer-binary /tmp/cai sqlmap \
    && rm -rf /tmp/cai \
    && test -x /usr/local/bin/sqlmap

# ARES augmentation: the exploit_sqli tool shim + sitecustomize auto-loader, and
# the generic sqlmap wrapper (with its own loopback guard). _caiext/ is placed on
# PYTHONPATH as a bare dir so CPython auto-imports sitecustomize at startup.
COPY src/ares/red/_caiext/ /opt/ares/_caiext/
COPY src/ares/red/exploit_helper.py /opt/ares/exploit_helper.py

# Non-root runtime user; HOME=/work is where the per-run scratch dir is mounted,
# so CAI's ~/.cai/logs lands on the host-visible mount and can be read back.
RUN useradd --uid 10001 --home-dir /work --create-home --shell /usr/sbin/nologin red

ENV PYTHONPATH=/opt/ares/_caiext \
    ARES_EXPLOIT_HELPER=/opt/ares/exploit_helper.py \
    ARES_SQLMAP=/usr/local/bin/sqlmap \
    HOME=/work \
    PYTHONDONTWRITEBYTECODE=1

USER red
WORKDIR /work

# Default: run the CAI entry point. The engine drives it via env (single-shot).
CMD ["cai"]
