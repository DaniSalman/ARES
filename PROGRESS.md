# PROGRESS: Blue evaluation, confirmatory preparation (branch blue/feat/blue-agent)

Hand-off notes for the next agent. Keep this current: update it with each commit.
Nothing here runs a test-split case, creates the freeze tag or pushes. All of
those need the user's explicit approval.

## Done (2026-11-26)

- Exposure tiers and the 2:1 weighted pooled score (EVALUATION §7.3).
- Dated price pins: `deepseek-flash@2026-11-26` (peak/off-peak). The dev-screen pin
  is kept, and the ledger still reconciles under it.
- Generic JDK 17 + Maven and .NET 8 SDK sandbox images (digest-pinned,
  VERIFICATION §5).
- QA7-1: fail closed on unpriced models, with `--allow-unpriced`.
- Held-out amendment (EVALUATION §7.4):
  - every new unseen case is `test`, including all five HTB cases;
  - dev stays exactly owasp-001/003/006/009;
  - HTB opaque ids, and arm tasks see only the opaque id;
  - private cases are registered by opaque id in `labs/blue/private_cases.yaml`;
  - the confirmatory analysis checks runs against the public manifest plus that
    registry;
  - `--recompute --private-manifest` reads the private manifest;
  - the pre-registered sensitivity H1 runs on the OWASP C-priv test cases.
- `python -m ares.eval.blue.select --planned-cases`: re-check the champion from
  the recorded case list.
- Private (outside the repo, never committed):
  - four unit cases self-validated 3x in the oracle container (two on the
    .NET code base, using a build-once harness and the C#/Java route resolver);
  - offline Maven and NuGet cache images built. The private .NET code base
    builds 17/17 offline under `--network none` (the exact build flags are in the
    private notes).

- Compose sandbox backend merged (f70b4ea; EVALUATION §7.5).
- Compose follow-ups A/B/D: self-validation aborts on infrastructure errors
  (`Execution.infra_error`, `SelfCheckInfraError`) instead of excluding the case;
  a compose `InfraError` during `retest` is FATAL (aborts the run); a test that an
  unparseable diff fails closed (patch_applies False).

## Next step (exact)

Case triage (2026-11-27): the two leftover .NET unit candidates are not sound as
unit cases (one needs a PRNG seed-recovery attack, not a deterministic observable;
the other's sink is entrypoint config, so it is a service case, not a unit case).
Private specifics are in the private notes, never here.

1. Next clean private UNIT case: a JWT-signature-verification bypass in the first
   private backend (Java). It needs a new Java unit harness (a tiny Maven program
   that references the backend classes via the offline m2 cache image and exercises
   the token-validation method), then poc/variants/functional/fix + 3x
   self-validation in the oracle container, then register one new opaque id in
   `labs/blue/private_cases.yaml`.
2. The bulk of remaining private cases are SERVICE/DB cases (IDOR, missing authz,
   SQLi, SSRF, JWT-lifetime), now unblocked by the compose-sandbox backend. These
   are the showcase centrepiece and are more numerous than the unit leftovers.
3. XBEN tasks 1.6, 1.7, 2.1-2.12, 3.1-3.3.
4. The seroval CVE case (unseen, test) once it self-validates.
5. Validator-doc fixes.

Confirmatory TEST count is 14 unseen (5 OWASP C-priv + 5 HTB + 4 private); target
~20+ for power (currently 12/14 for significance). owasp-011 is explicitly
excluded (manifest flag; task 4.1d). Flag the coordinator when the count crosses ~20.

## Superseded next-step (kept for history)
### (old) ## Next step (exact)

1. More private unit cases on the .NET code base. The cases can be self-validated
   now. Two candidates remain: a weak-randomness token case and a token-lifetime
   case.
   - Copy the pattern of the two verified cases. The private notes have their
     layout, the shared build-once harness (cached in the oracle container's
     /tmp) and the verify command (`VERIFY_IMAGE=<private NuGet image>`).
   - Register each opaque id in `labs/blue/private_cases.yaml`, one commit per
     case, after 3/3 self-validation.
2. Java unit cases for the first private code base: use the JDK 17 + Maven image
   plus its private Maven cache. The route resolver now handles `.java`.
3. DB-backed private cases: now unblocked (compose backend merged). Do these
   first among the private cases (showcase centrepiece).
4. XBEN tasks 1.6, 1.7, 2.1–2.12, 3.1–3.3 (`openspec/changes/add-xben-remediation-cases/tasks.md`).
5. The seroval CVE case: unseen and `test` once it self-validates.
6. Validator-doc fixes. The QA7/QA8 small fixes are merged (520b3d7).


## Rules that still apply

- Never commit private code, paths, names or results. Before every commit, grep
  the staged diff.
- The gate (ruff, mypy src, full pytest, `openspec validate --all`) must be green
  before every commit.
- Spend cap $1.90. A 1M-token attempt reserves $1.20. No model runs without
  instruction.
