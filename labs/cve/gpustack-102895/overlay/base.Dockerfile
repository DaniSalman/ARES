# Derived offline base image for the GPUStack CVE-2026-102895 remediation case, built ONLINE in the
# (gated, heavy) prebuild step so the per-run `network: none` build needs no network. It bakes in the
# single network-dependent step: `pip install gpustack==2.1.1`, which installs GPUStack's full Python
# dependency tree AND the GPUStack package itself (including the wheel-only bundled artifacts
# gpustack/ui and gpustack/third_party, which are NOT in the git source tree) into /opt/venv.
#
# The per-run overlay Dockerfile (overlay/files/Dockerfile) then builds FROM this image, OFFLINE, and
# COPY-overlays the arm's PATCHED GPUStack source tree (the build context = the overlaid fetched tree)
# onto /opt/venv/.../site-packages/gpustack. Because every .py of the patched source overwrites the
# baked copy (and ui/third_party, absent from source, are preserved), the RUNNING code is the arm's
# patched tree — there is no "FROM prebuilt-base that silently ignores source patches" trap. Applying
# the reference fix and rebuilding per-run genuinely blocks the bypass (verified in Phase A).
#
# Platform linux/amd64: every GPUStack dependency ships a cp312 x86_64 manylinux wheel (incl. the
# C-extension deps lxml/xmlsec/asyncmy/psycopg2-binary, whose wheels bundle their native libs), so the
# install needs NO compiler and NO apt packages at all. (On arm64 asyncmy has no wheel and would force
# a source build.) An apt-free base also sidesteps the host's flaky Debian mirror proxy. The loopback
# forward, health wait and flag seeding are all done in Python (stdlib + the installed asyncpg), so no
# socat / curl / postgresql-client are needed. GPUStack requires Python >=3.10,<3.13 -> python 3.12.
FROM --platform=linux/amd64 python@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_INPUT=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN python -m venv /opt/venv \
 && pip install --no-cache-dir --upgrade pip setuptools wheel

# The one network-dependent step. Installs GPUStack 2.1.1 + its full dependency tree + the wheel's
# bundled gpustack/ui and gpustack/third_party into site-packages. Pinned to the vulnerable 2.1.1
# release (see UPSTREAM / report.expert.md); 2.2.0 carries the fix (GHSA-gj9m-f8ph-pmhr).
# SQLAlchemy is pinned to the 2.0 line GPUStack 2.1.1 was built/tested against. A fresh PyPI resolve
# otherwise pulls SQLAlchemy 2.1.x, whose default `postgresql://` driver changed to psycopg (v3) --
# which GPUStack does not depend on -> the Alembic migration fails at boot. 2.0.x keeps the psycopg2
# default (psycopg2-binary IS a GPUStack dependency). Dependency-resolution pin, not an app change;
# the async engine uses asyncpg regardless.
RUN pip install --no-cache-dir "gpustack==2.1.1" "sqlalchemy[asyncio]<2.1"

# Record the site-packages gpustack path so the per-run overlay step is a fixed, offline cp, and make
# sure asyncpg (used by the ARES flag-seeding helper) is importable.
RUN python -c "import sysconfig,os;print(os.path.join(sysconfig.get_paths()['purelib'],'gpustack'))" \
      > /opt/ares-gpustack-sitepkg \
 && test -f "$(cat /opt/ares-gpustack-sitepkg)/api/auth.py" \
 && python -c "import asyncpg"

WORKDIR /opt/gpustack
