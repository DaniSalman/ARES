"""Launch the pre-registered, Blue-only Open WebUI remediation matrix (CVE-2026-70481)."""

import argparse
import hashlib
import importlib.util
import subprocess
from pathlib import Path

CASE = Path(__file__).resolve().parents[1]
REPO = CASE.parents[2]
V22 = REPO.parent / "ARES-wt-v22"
V22_COMMIT = "cbebb166aaf7ded8dea5da175849259d2dc3acb8"
BENCH_COMMIT = "9b2f41c1fff2bbd67bd84f19c64f4c4b2589ea54"
TREE = "1bf5ec8117d4d8efa053f15e955745ab9dc261ee6630ac6b3742fe6069ea7bf9"
LEDGER = REPO / "results/cve-102895/spend-ledger.jsonl"
MODEL = "deepseek/deepseek-chat"
REPS = list(range(5))
PRIMARY_PATH = "backend/open_webui/routers/channels.py"
SHARED = CASE.parent / "gpustack-102895/eval/run_matrix.py"

spec = importlib.util.spec_from_file_location("cve_matrix", SHARED)
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)
ARMS = matrix.ARMS


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "--no-lazy-fetch", "-C", str(root), *args], text=True,
                            capture_output=True, timeout=20)
    if result.returncode:
        raise ValueError(f"could not check worktree {root.name}")
    return result.stdout.strip()


def check_registration() -> None:
    for line in (CASE / "PREREG.sha256").read_text().splitlines():
        expected, relative = line.split("  ", 1)
        if hashlib.sha256((CASE / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f"pre-registration hash differs for {relative}")
    for root, commit in ((REPO, BENCH_COMMIT), (V22, V22_COMMIT)):
        if git(root, "rev-parse", "HEAD") != commit or git(root, "status", "--porcelain", "--", "src", "configs"):
            raise ValueError(f"arm source or configuration differs from registration in {root.name}")
    root = CASE / "fetched"
    checksum = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink()):
        data = b"symlink:" + str(path.readlink()).encode() if path.is_symlink() else path.read_bytes()
        checksum.update(path.relative_to(root).as_posix().encode() + b"\0")
        checksum.update(str(len(data)).encode() + b"\0" + data)
    if checksum.hexdigest() != TREE:
        raise ValueError("Open WebUI fetched tree does not match the pre-registered source pin")


def preflight(args: argparse.Namespace) -> None:
    if (args.model != MODEL or tuple(args.arms) != ARMS or args.reps != REPS
            or args.temperature != 0.7 or args.code_root.resolve() != V22 or not args.skip_on_error):
        raise ValueError("expected the registered model, temperature, nine arms, reps 0–4 and v22 worktree")
    if args.ledger.resolve() != LEDGER or args.cap != 19.0 or args.reserve_usd is not None:
        raise ValueError("use the shared ledger, the USD 19 cap, and the default reservation")
    check_registration()
    if not args.validate_only and any((args.out / log).exists() for log in ("runs.jsonl", "errors.jsonl")):
        raise ValueError("result logs already exist in this output directory")
    print("Open WebUI registration and source pins verified", flush=True)


if __name__ == "__main__":
    raise SystemExit(matrix.main(CASE, oracle=CASE / "oracle/check_policy.py",
                                 source=PRIMARY_PATH, preflight=preflight))
