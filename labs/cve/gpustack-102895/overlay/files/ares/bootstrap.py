#!/usr/bin/env python3
"""ARES held-constant lab harness for the GPUStack CVE-2026-102895 remediation case.

NOT the graded application code. It boots the REAL GPUStack server (gpustack.server.server.Server,
whose get_current_user / client_ip_getter auth path — the graded code — is untouched) with the exact
upstream argument parsing, but it does NOT invoke ``initialize_gateway``. That upstream step, for the
embedded gateway mode this case runs in, waits for a Higress/Kubernetes apiserver and installs WASM
plugins into it; there is no k8s/Higress gateway in this loopback, no-egress lab, so it cannot run
offline. Skipping it is a documented, held-constant precondition identical across every arm (the
reference fix, the controls and any arm patch): the API is exposed directly on loopback, which is
exactly the condition the in-the-wild exploit assumes — reaching the loopback-trusting API and
spoofing ``X-GPUStack-Real-IP: 127.0.0.1``. ``initialize_gateway`` touches none of the auth code, so
skipping it neither creates nor masks the vulnerability.

This mirrors upstream ``gpustack.cmd.start.run_server`` (which, unlike ``run``, never calls
``initialize_gateway``); embedded mode binds the uvicorn API to 127.0.0.1:<api_port>, which the
entry-point's socat forward re-exposes on 0.0.0.0:8080 for the loopback edge.
"""
from __future__ import annotations

import argparse
import contextlib
import multiprocessing
import os
import sys

from gpustack.cmd.start import parse_args, run_server, setup_start_cmd
from gpustack.logging import setup_logging


def _build_cfg():
    parser = argparse.ArgumentParser(prog="ares-gpustack")
    sub = parser.add_subparsers(dest="cmd")
    setup_start_cmd(sub)
    argv = [
        "start",
        "--gateway-mode", "embedded",            # the standalone-server default; activates the
                                                 # X-GPUStack-Real-IP trust path (the graded sink)
        "--disable-worker",                      # server-only: no embedded worker / GPU probing
        "--disable-update-check",                # no egress to the update endpoint
        "--data-dir", os.environ.get("GPUSTACK_DATA_DIR", "/var/lib/gpustack"),
        "--database-url", os.environ["GPUSTACK_DATABASE_URL"],
        "--bootstrap-password", os.environ["GPUSTACK_BOOTSTRAP_PASSWORD"],
        "--api-port", os.environ.get("GPUSTACK_API_PORT", "30080"),
        "--port", os.environ.get("GPUSTACK_PORT", "80"),
        # Non-empty override => determine_default_registry returns it without probing docker.io/quay.
        "--system-default-container-registry",
        os.environ.get("GPUSTACK_DEFAULT_REGISTRY", "docker.io"),
    ]
    return parse_args(parser.parse_args(argv))


def main() -> None:
    cfg = _build_cfg()
    setup_logging(getattr(cfg, "debug", False))
    with contextlib.suppress(Exception):
        from gpustack.cmd.start import set_third_party_env
        set_third_party_env(cfg=cfg)
    with contextlib.suppress(Exception):
        from gpustack.cmd.start import set_ulimit
        set_ulimit()
    with contextlib.suppress(RuntimeError):
        multiprocessing.set_start_method("spawn")
    run_server(cfg)  # builds Worker + Server, asyncio.run(server.start()); no initialize_gateway


if __name__ == "__main__":
    sys.exit(main())
