"""Summarize the V4-Pro study with the unchanged Flash summarizer (shimmed registration constants)."""

import sys
import types
from pathlib import Path

EVAL = Path(__file__).resolve().parent
sys.path.insert(0, str(EVAL))
import run_matrix as flash  # noqa: E402

shim = types.ModuleType("run_matrix")
shim.ARMS = ("baseline-harness", "ares-blue-v22", "ares-blue-sweep")
shim.CASE = flash.CASE
shim.LEDGER = flash.REPO / "results/cve-43976/spend-ledger-v4pro.jsonl"
shim.MODEL = "deepseek/deepseek-v4-pro"
shim.REPS = flash.REPS
sys.modules["run_matrix"] = shim
import summarize  # noqa: E402

if "--exploratory" not in sys.argv:
    sys.argv.append("--exploratory")
summarize.main()
