# syntax=docker/dockerfile:1
# ARES Blue sandbox/oracle image with the .NET 8 SDK, for unit cases on C# code.
# Generic: it bakes in no case code or NuGet packages.
#
# It extends the base sandbox image (python3 + node for the oracle probes) and is
# run like it: `--network none`, read-only root filesystem, `--cap-drop ALL`,
# `no-new-privileges`. Restores run offline against a package folder baked into a
# derived, local-only image (`dotnet restore --source /opt/nuget/packages`); this
# image has none.
#
# Build (network for the base pull and apt only):
#   docker build -t ares-blue-sandbox:py3.12-node24-dotnet8 \
#     -f labs/blue/sandbox/dotnet8.Dockerfile labs/blue/sandbox
#
# Base pinned by digest (multi-arch index digest, recorded 2026-11-26).
ARG BASE=ares-blue-sandbox:py3.12-node24
FROM mcr.microsoft.com/dotnet/sdk:8.0-bookworm-slim@sha256:1b955f179b02df4f0eb5fadedaa898cbe44d620a64aab52eec72c8e91d1355b5 AS sdk

FROM ${BASE}
# The SDK's native dependencies on Debian bookworm (the base's distribution).
RUN apt-get update \
 && apt-get install -y --no-install-recommends libicu72 libssl3 zlib1g libgcc-s1 \
      libstdc++6 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=sdk /usr/share/dotnet /usr/share/dotnet
RUN ln -s /usr/share/dotnet/dotnet /usr/local/bin/dotnet && mkdir -p /opt/nuget/packages
# HOME is the tmpfs; no telemetry, no first-run network, no package source by default.
ENV DOTNET_ROOT=/usr/share/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    DOTNET_GENERATE_ASPNET_CERTIFICATE=false \
    NUGET_PACKAGES=/opt/nuget/packages \
    DOTNET_CLI_HOME=/tmp
RUN HOME=/tmp dotnet --info >/dev/null && dotnet --version
LABEL org.opencontainers.image.title="ares-blue-sandbox-dotnet8" ares.dotnet-sdk="8.0"
