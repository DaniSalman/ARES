"""Lab 001 lifecycle: it starts, answers a health check, and is killed on stop."""

import shutil

import httpx
import pytest

from ares.red.targets import start_lab001

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")


def test_lab_starts_healthy_and_stops() -> None:
    lab = start_lab001()
    try:
        resp = httpx.get(
            f"{lab.target.base_url}/api/documents/1",
            headers={"Authorization": "Bearer tok_alice"},
            timeout=2.0,
        )
        assert resp.status_code == 200
        assert resp.json()["servedTo"] == "alice@acme.test"
    finally:
        lab.stop()
    assert lab.process.poll() is not None  # the server process was torn down
