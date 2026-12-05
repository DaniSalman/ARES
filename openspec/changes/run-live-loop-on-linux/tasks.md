# Tasks — run the live loop on Linux (WSL2)

- [ ] T1. Prereq (manual): enable Docker Desktop → WSL integration for `Ubuntu`;
      verify `docker ps` works inside Ubuntu and sees the shared daemon/images.
- [ ] T2. Linux venv in WSL: `python3 -m venv .venv-linux` + `pip install -e ".[dev,app]"`;
      confirm `import ares` and `python -c "import os; os.O_NOFOLLOW"` both work.
- [ ] T3. Linux launcher wrapper: load `.env.demo` (CRLF-safe), set `RED_BACKEND=cai`,
      `ARES_RED_*` caps, `CLASSMATE_PREP` under `/mnt/c/...`, `PYTHONPATH` to the
      worktree `src`; serve the console on 127.0.0.1:8799 from WSL.
- [ ] T4. Smoke: run the loop; confirm CAI discovers → orchestrator accepts →
      **Blue remediates in-sandbox without the O_NOFOLLOW AttributeError** →
      candidate build → re-challenge → continuation.
- [ ] T5. Runbook note in `ui/README.md` / a docs runbook: how to run the loop on WSL2.
- [ ] T6. (Follow-up, optional) emit `finding` events from the live projection so the
      console's Attack Graph shows per-finding nodes on the live run, not just phases.
