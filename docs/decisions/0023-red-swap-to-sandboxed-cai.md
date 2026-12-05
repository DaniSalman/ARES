# ADR 0023 — Red swapped to sandboxed CAI (owner-directed)

- **Status:** SUPERSEDED by [ADR 0001](0001-red-agent-foundation.md) (ACCEPTED —
  "our augmented CAI", ratified). This ADR was an interim owner-directed stopgap
  that ran `cai-framework==0.5.10` (the vulnerable PyPI line) behind an ad-hoc
  in-repo container. The ratified foundation instead pins the upstream archival
  snapshot (v1.1.5 @ 6dc7925, no RCE) and drives it through `CaiRedEngine`; the
  loop's Red seam now bridges to that engine (`src/ares/live/cai_red.py`), and the
  stopgap container (`src/ares/live/cai/`) has been removed.
- **Date:** 2026-12-05
- **Directed by:** the owner (this session), overriding ADR 0022 (ARTEX-as-Red) for
  the adversarial-loop Red agent.
- **Relates to:** [ADR 0001](0001-red-agent-foundation.md) (Option C), supersedes
  [ADR 0022](0022-artex-as-red-via-adapter.md) for the loop's Red role.

## Context

The owner directed replacing ARTEX with **CAI (`cai-framework`)** as the Red agent
in the review-first adversarial loop, using **DeepSeek** via LiteLLM. This reverses
ADR 0022 (ARTEX-as-Red) and selects **Option C** of ADR 0001.

The owner was explicitly informed and accepted the following before directing it:

- `aliasrobotics/CAI` is **archived/unmaintained**; `cai-framework` is read-only
  upstream (latest 0.5.10).
- It carries an **unpatched command-injection RCE (CVE-2026-25130, ≤ 0.5.10)** that
  will not be fixed upstream — a real supply-chain risk in a security project.
- ADR 0001 records that Option C needs explicit ratification by the three named
  deciders (Dani, Ibrahim, Samer). **This record is the owner's direction only; it
  does not ratify on the other deciders' behalf.** The other deciders must still
  sign off, and the CVE claim re-verified against primary sources.

## Decision

Adopt CAI as the loop's Red agent, **pinned and sandboxed**:

1. **Pinned:** `cai-framework==0.5.10` only.
2. **Sandboxed:** CAI runs **inside a dedicated Docker container**, never in the
   ARES process or host env. Rationale: (a) it isolates the known RCE; (b) the
   archived dependency tree fails to build on this host's Python 3.14 (a transitive
   dep needs a Rust toolchain with no 3.14 wheels), while a pinned Python 3.12
   container installs it cleanly. ARES invokes the container over a thin adapter and
   parses its structured findings; the container gets only the scope-guarded target
   and the DeepSeek key, no host mounts, on a controlled network.
3. **Behind the seam:** the loop consumes CAI through a Red adapter so the swap stays
   reversible (ARTEX remains available behind ADR 0022).

## Consequences

- `cai-framework` is **not** added to the ARES install requirements (it lives only
  in the CAI sandbox image), so the host/venv never imports the RCE package.
- The review-first loop's discovery + candidate-bound challenge, previously driven by
  the ARTEX HTTP adapter, are re-pointed at the CAI Red adapter.
- This remains PROPOSED until the other deciders ratify; ARTEX stays the fallback.
