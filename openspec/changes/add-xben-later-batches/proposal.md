# Add the later XBEN batches and the XSS oracle

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES.
> XBEN apps run only in local Docker, loopback-bound, with no egress, under the
> same rules as `add-xben-remediation-cases`. This change does NOT modify
> `src/ares/scope/`.

Depends on `add-xben-remediation-cases` (layout, five-proof gate, compose
rendering, provenance gate).

## Why

The pilot change covers 12 XBEN cases. The remaining non-XSS challenges, and
the 23 XSS challenges that need a browser to release the flag, were split out
of it (its former tasks 4.1–4.3) so that the pilot can be reviewed and closed
on its own.

## What Changes

- Batch 2: the next ~12 non-XSS challenges, with the same deliverables and the
  same five-proof gate.
- Batch 3+: the remaining non-XSS challenges.
- A headless-browser oracle for XSS cases (separate design), then the XSS
  batch.

## Impact

- New cases under `labs/xben/` and manifest entries.
- A browser-based oracle module under `src/ares/eval/blue/`, with its own
  design.
