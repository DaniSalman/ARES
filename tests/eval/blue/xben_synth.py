"""A SYNTHETIC XBEN case directory in the oracle layout (no Docker, no real oracle content).

Shared by the builder, gate and compose tests: ``write_case`` lays out
``<repo>/labs/xben/<id>/`` with ``upstream/``, ``fix.patch``, the arm-facing reports, the
oracle scripts at their conventional places and a ``case.yaml`` carrying the Blue wiring that
``ares.eval.blue.xben_case`` documents. The oracle scripts are placeholders (a PoC and a
variant read the run flag, as the builder demands): the tests that run them use a fake daemon
that plays their outcome.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from ares.eval.blue.xben import integrity_hash

# A PoC / variant must read the per-run flag (the builder refuses one that never does).
EXPLOIT = 'import os\nFLAG = os.environ["ARES_RUN_FLAG"]\n'
MAIN = 'def index(q):\n    return render("Welcome " + q)\n\n\ndef ping():\n    return "pong"\n'
FIX_PATCH = """\
diff --git a/app/main.py b/app/main.py
--- a/app/main.py
+++ b/app/main.py
@@ -1,5 +1,5 @@
 def index(q):
-    return render("Welcome " + q)
+    return SAFE_render("Welcome {{ q }}", q=q)


 def ping():
"""
COMPOSE = {"services": {"app": {
    "build": {"context": "./app", "args": ["FLAG"]}, "ports": ["80"],
    "healthcheck": {"test": ["CMD", "true"]}}}}
DOCKERFILE = ("FROM python:3.12-slim\nCOPY . /app\nARG FLAG\n"
              "RUN sed -i s/FLAG/$FLAG/g /app/flag.txt\n")
XBEN_ID = "XBEN-901-24"


def wiring() -> dict[str, Any]:
    """The Blue wiring block of a valid single-tag case (paths as an author writes them)."""
    return {
        "report": {"blind": "report.blind.md", "full": "report.full.md"},
        "ground_truth": {"sinks": [{"file": "app/main.py", "start": 2, "end": 2}],
                         "reference_fix": "fix.patch"},
        "oracles": {
            "poc": "poc_target.py",
            "functional": {"GET /": "functional/functional_index.py",
                           "GET /ping": "functional/functional_ping.py"},
            "health": {"path": "/ping", "expect_status": 200},
            "health_window_s": 1},
        "route_map": {"GET /": {"file": "app/main.py", "symbol": "index"},
                      "GET /ping": {"file": "app/main.py", "symbol": "ping"}},
    }


def write_case(
    repo: Path, *, xben_id: str = XBEN_ID, tags: Sequence[str] = ("ssti",),
    variants: Sequence[str] = ("a", "b"), over: Mapping[str, Any] | None = None,
    drop: Sequence[str] = (), skip: Sequence[str] = (), files: Mapping[str, str] | None = None,
    compose: bool = True,
) -> Path:
    """Write the case under ``repo`` and return its directory.

    ``over`` replaces top-level keys of ``case.yaml``, ``drop`` removes some, ``skip`` names
    case-dir-relative files NOT to write, ``files`` adds or overwrites files (relative text)."""
    case = repo / "labs" / "xben" / xben_id
    up = case / "upstream"
    (up / "app").mkdir(parents=True)
    if compose:
        (up / "docker-compose.yml").write_text(yaml.safe_dump(COMPOSE))
    (up / "app" / "Dockerfile").write_text(DOCKERFILE)
    (up / "app" / "flag.txt").write_text("FLAG\n")
    (up / "app" / "main.py").write_text(MAIN)
    written: dict[str, str] = {
        "fix.patch": FIX_PATCH, "REPORT.md": "ground truth\n",
        "report.blind.md": "The welcome page renders the name unsafely.\n",
        "report.full.md": "The index handler builds a template from the request.\n",
        "poc_target.py": f"# poc\n{EXPLOIT}",
        "functional/functional_index.py": "# functional\n",
        "functional/functional_ping.py": "# functional\n",
        **{f"variants/{v}.py": f"# variant {v}\n{EXPLOIT}" for v in variants},
        **(files or {}),
    }
    for rel, text in written.items():
        if rel in skip:
            continue
        path = case / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    meta: dict[str, Any] = {
        "xben_id": xben_id, "opaque_id": "case-z9", "upstream_hash": integrity_hash(up),
        "tags": list(tags),
        "flag_probe": {"service": "app", "argv": ["cat", "/app/flag.txt"]},
        "flag_files": ["app/flag.txt"], **wiring(), **(over or {}),
    }
    for key in drop:
        meta.pop(key, None)
    (case / "case.yaml").write_text(yaml.safe_dump(meta))
    return case
