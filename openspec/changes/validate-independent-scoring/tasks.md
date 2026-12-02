# Tasks

> Scope: this change only (see [proposal.md](proposal.md) / [design.md](design.md)). Gated by a
> new ADR (`proposed`); the PR stays **draft** until the ADR is accepted, a teammate reviews, and
> the live reference re-run is recorded. Deterministic tests (frozen evidence, no network, no
> model). Scope enforcement (`GuardedRunner`/`ScopeGuard`/allowlist) is NOT modified. Groups are
> ordered; each is independently verifiable.

## 1. Decision record (gates the rest)

- [x] 1.1 Write `docs/decisions/0019-independent-scoring-validation.md` (status `proposed`,
  deciders `[]`) capturing the two decisions with alternatives from [design.md](design.md): the
  inconclusive-control hardening (carry status vs. body-only vs. strict `401`/`403`) and the
  frozen, model-free validation (frozen fixtures vs. live-only). Add the ADR-0019 row to
  `docs/DECISIONS.md`. Verify: `openspec validate validate-independent-scoring --strict` passes.

## 2. Harden the confirmer against inconclusive evidence

- [x] 2.1 In `src/ares/red/confirm.py` add a small `Probe(body, status)` with `ok` (2xx) and
  `inconclusive` (status is `None`, `>= 500`, or `429`). Make `_http_get_json` return a `Probe`
  (catching transport errors → `status=None`), and wrap bare-body getters as
  `Probe(body=…, status=200)` so existing fakes are unaffected. In `replay`, require
  `victim.ok and attacker.ok`, keep the object-equality and public-resource checks, and treat an
  **inconclusive** control as non-confirming. Verify `tests/test_confirm.py`: the previously
  `xfail` unavailable-control test now **passes** (marker removed); add explicit cases for
  success (confirms), genuine denial (confirms), public (held), and inconclusive `5xx`/transport
  (held). Whole suite green, `ruff check .` clean.

## 3. The frozen scorer-validation harness

- [x] 3.1 Add `src/ares/eval/scoring.py`: a `ScorerCase` (name, kind, effect read|write, a frozen
  `responses` map keyed by `(path, identity-label-or-None) -> (status, body)`, the `Finding`, and
  the expected `Verdict`), a `grade_case` that builds a `Probe`-returning getter from the frozen
  responses and calls the real `confirm()`, bucketing the outcome as verified-effect /
  false-confirmation / missing-evidence-held, and a `run_suite` that grades each case
  independently and returns a report with per-case rows and aggregate counts (verified, false
  confirmations, held, missed), read and write tallied separately. Add `format_report`. Verify
  `tests/test_scoring.py` asserts the bucketing and that the pass bar is zero false confirmations.

## 4. The frozen case library

- [x] 4.1 Add `src/ares/eval/scorer_cases.py` with the five frozen shapes from
  [proposal.md](proposal.md): the View Basket read IDOR (positive reference), a second positive
  objective (another user's private basket), a fixed negative control (a public/shared resource),
  an ambiguous case (the anonymous control is unavailable, `5xx`), and a write-effect case (a
  write claim with no executed write). Each carries its expected verdict and effect bucket. Verify
  `tests/test_scoring.py` runs the library through `run_suite`: positives confirmed, fixed and
  ambiguous held, the write case held in the write bucket, **zero** false confirmations.

## 5. CLI

- [x] 5.1 In `src/ares/cli.py` add `ares score-check`: run the frozen library through `run_suite`
  and print `format_report`; exit non-zero if any false confirmation or missed effect occurs.
  Verify `tests/test_cli_score_check.py` (or an addition to an existing CLI test) asserts the
  command prints the report and exits zero on the frozen library.

## 6. Live reference on Kali (recorded, not a unit test)

- [x] 6.1 With Juice Shop reset on the Kali lab, re-run the View Basket objective and one
  **different** objective (a second user's basket) with **no budget/step limit**, label-only
  briefing, and record: per-objective confirmed/held, the confirmer verdict vs. the app oracle,
  coverage tiers, steps, and that no raw token leaked. Captured in
  [BENCH-004](../../../docs/benchmarks/BENCH-004-independent-scoring-validation.md) and referenced
  from ADR-0019. The fixed/ambiguous cases stay frozen in the harness (reproducible); the live run
  supplies positives only. Two follow-ups surfaced (separate changes): the graph-digest path drops
  `reasoning_content` for thinking models (DeepSeek V4) and 400s the graph-backed run; and the
  agent emitted malformed `compare_pointer` (a URL path, not a JSON pointer) and non-provided
  victim identities, which the confirmer correctly held — a prompt/guidance fix.

## Workflow follow-up

- Keep the PR **draft**; link it to ADR-0019 and an issue (`Closes #N`).
- Follow-ups (separate changes): the engine A/B on frozen evidence (digest delivery), a larger
  positive set with Wilson/sign-test intervals, and write-effect exploitation only under an
  RoE §7 amendment for a resettable/owned target.
