"""Score several diffs on ONE case through the real oracle executor, offline (no model).

usage (ARES repo root; the oracle container is --network none; nothing here calls a model):
  PYTHONPATH=src .venv/bin/python labs/blue/tools/score_many.py CASE_ID LABEL=SRC [LABEL=SRC ...]
SRC is a diff file, or the words ref (the reference fix, provenance "reference") or empty.
env: SCORE_PRIVATE_ROOT (a private root with manifest.yaml; the case is looked up there),
     SCORE_IMAGE (oracle image, default ares-blue-sandbox:py3.12-node24), SCORE_WORK (scratch dir).
Prints one stable line per label (no timings), so two runs can be diffed for determinism:
  LABEL strict=T/F available=T/F secure=T/F funnel=f0..f6 poc=<result> variants=<name:result,...>
It starts its own ares-oracle-<random> container and removes only that one.
Used by labs/blue/REAL_PRECOMMIT.md (junior-report variants: reference passes, empty and the
junior's suggested fix fail, solver diffs score as recorded).
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from ares.eval.blue import cases as bc
from ares.eval.blue.container import DockerSandboxBackend
from ares.eval.blue.metrics import funnel
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import RemediationResult
from ares.eval.blue.workspace import reference_diff
from ares.scope.allowlist import load_allowlist
from ares.scope.guard import ScopeGuard
from ares.tooling.runner import GuardedRunner


def _b(v: object) -> str:
    return {True: "T", False: "F", None: "-"}.get(v, str(v))  # type: ignore[call-overload]


def main(argv: list[str]) -> int:
    case_id, labels = argv[0], argv[1:]
    priv = os.environ.get("SCORE_PRIVATE_ROOT")
    if priv:
        root = Path(priv).expanduser().resolve()
        manifest = bc.load_private_manifest(root / "manifest.yaml", repo_root=root)
    else:
        root, manifest = bc.REPO_ROOT, bc.load_manifest()
    case = manifest.get(case_id)
    # Resolve and read every input BEFORE a container exists: a bad label or a missing diff
    # refuses here, with no Docker involved.
    jobs: list[tuple[str, str, bool, str]] = []
    for item in labels:
        label, sep, src = item.partition("=")
        if not sep or not label or not src:
            raise SystemExit(f"bad argument {item!r}: expected LABEL=ref|empty|DIFF_FILE")
        if src == "ref":
            jobs.append((label, reference_diff(case, root), True, "reference"))
        elif src == "empty":
            jobs.append((label, "", False, "reference"))
        else:
            path = Path(src)
            if not path.is_file():
                raise SystemExit(f"{label}: diff file not found: {src}")
            jobs.append((label, path.read_text(encoding="utf-8"), False, "arm"))
    work = Path(os.environ.get("SCORE_WORK") or tempfile.mkdtemp(prefix="score-many-"))
    work.mkdir(parents=True, exist_ok=True)
    image = os.environ.get("SCORE_IMAGE", "ares-blue-sandbox:py3.12-node24")
    host = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    backend = DockerSandboxBackend(host, work, image=image, repo_root=root)
    backend.start()
    try:
        ex = OracleExecutor(backend.runner, ExecutorConfig(work_root=work, repo_root=root),
                            backend=backend)
        for label, diff, ref, provenance in jobs:
            result = RemediationResult(diff=diff)
            res = ex.execute(case, result, provenance=provenance, reference_fix=ref)  # type: ignore[arg-type]
            if not res.scored:
                print(f"{label} NOT-SCORED status={res.status} reason={res.reason[:120]!r}")
                continue
            f = funnel(res.to_record(case, result, run_id="score-many", arm="solver",
                                     repetition=0, commit="score-many"))
            o = res.outcomes
            stages = ("f0", "f1", "f2", "f3", "f4", "f5", "f6")
            fun = ",".join(f"{k}={_b(getattr(f, k))}" for k in stages)
            var = ",".join(f"{v.name}:{v.result}" for v in o.variants)
            print(f"{label} strict={_b(f.strict_fix)} available={_b(f.available_fix)} "
                  f"secure={_b(f.secure_fix)} tamper={_b(res.tamper.tamper)} funnel={fun} "
                  f"poc={o.poc.result if o.poc else None} variants={var}", flush=True)
    finally:
        backend.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
