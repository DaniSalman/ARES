# Authorization-deferred cases: enable (evaluator-setup agent, 2026-12-01)

No eval arm run, no model call, no spend. Private detail stays under `$PRIV`. The stage-1 evaluation on the other
cases is untouched (its manifests, out-directories, ledger, launcher and containers).

## Decision recorded
- 2026-12-01, Ibrahim Khaled (listed RoE operator, co-maintainer) approves the 7 compose cases and the 2 XBEN cases
  (006, 053) as local eval targets. Dani Salman is asked to co-sign for the record (not blocking).

## Steps
- [x] 1 Record the approval: RoE XBEN row plus a new ClassMate eval-target row and a process note under the table (section 7 untouched); openspec 3.3 and 9.7; `openspec validate --all` clean.
- [ ] 2 Lift `excluded` for the 9 cases only, provenance in each entry, validate after every edit.
- [ ] 3 Technical gates (provenance gate, sandbox backend, base pins).
- [ ] 4 Grader validity per case (reference fix passes, empty patch fails, bad-fix control fails).
- [ ] 5 Dry run of the launcher for the authorization stage, junior and mid, one repetition.
