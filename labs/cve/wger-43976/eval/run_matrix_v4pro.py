"""Launch the exploratory-preregistered wger V4-Pro study (PREREG_ADDENDUM_V4PRO.md).

Reuses the Flash study's shared runner unchanged (run_matrix.py and the GPUStack runner are not
edited). Differences, all declared in the addendum: model, three arms, 400k-token budget, a
dedicated USD 7 ledger, reps interleaved (the shared loop is already rep-major).
"""

import argparse
import hashlib
import importlib.util
from pathlib import Path

EVAL = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("wger_flash_matrix", EVAL / "run_matrix.py")
flash = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flash)

CASE, REPO, V22 = flash.CASE, flash.REPO, flash.V22
matrix = flash.matrix
MODEL = "deepseek/deepseek-v4-pro"
ARMS = ("baseline-harness", "ares-blue-v22", "ares-blue-sweep")
REPS = list(range(5))
CAP = 7.0
LEDGER = REPO / "results/cve-43976/spend-ledger-v4pro.jsonl"
BUDGET = EVAL / "budget_v4pro.yaml"
PINS = CASE / "PREREG_V4PRO.sha256"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preflight(args: argparse.Namespace) -> None:
    if (args.model != MODEL or tuple(args.arms) != ARMS or args.reps != REPS
            or args.temperature != 0.7 or args.code_root.resolve() != V22 or not args.skip_on_error):
        raise ValueError("expected deepseek-v4-pro, temperature 0.7, arms baseline-harness "
                         "ares-blue-v22 ares-blue-sweep, reps 0-4 and the v22 worktree")
    if args.ledger.resolve() != LEDGER or args.cap != CAP or args.reserve_usd is not None:
        raise ValueError("use the V4-Pro ledger, --cap 7, and the default reservation")
    # Flash registration: every pin except configs/prices.yaml (which gains one entry, pinned below).
    for line in (CASE / "PREREG.sha256").read_text().splitlines():
        expected, relative = line.split("  ", 1)
        if relative.endswith("configs/prices.yaml"):
            continue
        if sha(CASE / relative) != expected:
            raise ValueError(f"pre-registration hash differs for {relative}")
    for line in PINS.read_text().splitlines():
        expected, relative = line.split("  ", 1)
        if sha(CASE / relative) != expected:
            raise ValueError(f"V4-Pro pin differs for {relative}")
    if matrix.BUDGET_FILE != BUDGET:
        raise ValueError("budget override missing")
    for root, commit in ((REPO, flash.BENCH_COMMIT), (V22, flash.V22_COMMIT)):
        if flash.git(root, "rev-parse", "HEAD") != commit:
            raise ValueError(f"arm source differs from registration in {root.name}")
    if flash.git(V22, "status", "--porcelain", "--", "src", "configs"):
        raise ValueError("v22 worktree is dirty")
    if flash.git(REPO, "status", "--porcelain", "--", "src", "configs") != "M configs/prices.yaml":
        raise ValueError("bench src/configs must differ from the commit only by configs/prices.yaml")
    root = CASE / "fetched"
    checksum = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() or p.is_symlink()):
        data = b"symlink:" + str(path.readlink()).encode() if path.is_symlink() else path.read_bytes()
        checksum.update(path.relative_to(root).as_posix().encode() + b"\0")
        checksum.update(str(len(data)).encode() + b"\0" + data)
    if checksum.hexdigest() != flash.TREE:
        raise ValueError("wger fetched tree does not match the pre-registered source pin")
    if not args.validate_only and any((args.out / log).exists() for log in ("runs.jsonl", "errors.jsonl")):
        raise ValueError("result logs already exist in this output directory")
    print("wger V4-Pro registration and source pins verified", flush=True)


if __name__ == "__main__":
    matrix.BUDGET_FILE = BUDGET  # 400k-token budget, identical for all arms; read at call time
    raise SystemExit(matrix.main(CASE, oracle=CASE / "oracle/check_policy.py",
                                 source=flash.PRIMARY_PATH, preflight=preflight))
