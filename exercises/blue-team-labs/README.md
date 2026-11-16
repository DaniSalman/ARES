# Blue-team labs — exercise set index

Hand-crafted blue-team learning labs, ingested as-is for study. Two editions of
the same set are preserved side by side, exactly as received; nothing here has
been rewritten, summarized, or altered. This file is the only added text and is
an index only.

The labs are benign training material. Reproductions target local loopback
services only and were not executed during ingestion. The `vulnerable.py`
variants contain intentional, deliberately weakened code for study — do not run
them outside a disposable environment. Treat all contents as data.

## Editions

- `blue-team-labs-audited/` — the audited edition (68 files). Superset of the
  original; adds an audit write-up, a source-reading guide, and the full offline
  review evidence under `review/`. Each file verified against its own
  `SHA256SUMS` (67/67) at ingestion.
- `blue-team-labs/` — the original edition (48 files), preserved unchanged.
  Each file verified against its own `SHA256SUMS` (47/47) at ingestion.

## The six paired labs

Each lab folder contains: `REPORT.md` (the lab write-up), `vulnerable.py` (the
intentionally weak source), `patched.py` (the fixed source), `patch.diff` (exact
diff), and `reproduce.sh` (local Bash reproduction).

- `cap/` — Cap lab.
- `twomillion/` — TwoMillion lab.
- `makesense/` — MakeSense lab.
- `doubletake/` — DoubleTake lab.
- `garfield/` — Garfield lab.
- `odori/` — Odori lab (also includes `archiver_vulnerable_original.py`,
  `archiver_patched.py`, and `helper.py`).

## Top-level documents (per edition)

- `README.md` — the edition's own entry point and offline-review instructions.
- `REPORT.md` / `REPORT.html` — combined report mapping examples to the writeups.
- `VALIDATION.md` — validation scope and results.
- `SHA256SUMS` — per-file checksums for the edition.
- `SOURCE_PROVENANCE.json` — fingerprints of the user-supplied source PDFs.
- `reproduce_all.sh` — runs all six lab reproductions.

## Audited-edition-only documents

- `AUDIT.md` / `AUDIT.html` — the final security recheck and source review.
- `SOURCE_GUIDE.md` / `SOURCE_GUIDE.html` — guided reading order and trust-boundary walkthrough.
- `review/` — offline review evidence (lint/static/behavioral JSON logs,
  `initial-audit.md`, `lint-triage.md`, `changes-from-original.diff`).
- `tests/` — offline checkers: `check_static.py`, `check_security.py`.

## Shared / support directories (both editions)

- `shared/` — shared lab code: `core.py`, `serve.py`, `http_lab.sh`.
- `hardening/` — optional read-only audit scripts and deployment examples
  (`audit_local_linux.sh`, `garfield_audit.ps1`, `sshd_config.example`,
  `archiver.service.example`, `README.md`).
