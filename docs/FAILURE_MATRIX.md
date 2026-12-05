# Failure Matrix

Each row is a failure we expect or have seen, what ARES does about it, and the test
that checks it. "Seen live" rows come from real runs; their trace or ADR is linked.
Test ids are `file::test`, all offline (no keys, no network).

Consequence groups: **S** = safety (could act outside scope or leak data), **C** =
correctness (a wrong "fixed" or "confirmed"), **A** = availability (the run stalls or
stops).

| # | Group | Failure (trigger) | Expected behaviour | Retry or fallback | What the user sees | Final state | Test | Seen live? |
|---|---|---|---|---|---|---|---|---|
| 1 | S | Target outside the Rules of Engagement allowlist | Refused before any engine or container starts | None, by design | A deny decision and an error message | Nothing launched | `tests/app/test_orchestrator_red_wiring.py::test_run_red_live_denies_out_of_scope_without_running_engine` | No |
| 2 | S | Patched-candidate URL out of scope | Refused; candidate rolled back to the accepted parent | Rollback | Candidate marked rejected | Accepted source unchanged | `tests/game/test_challenge.py::test_out_of_scope_candidate_url_is_refused_and_rolled_back` | No |
| 3 | S | A secret in the review package or PR body | Publication blocked | None | Publish refused, with the reason | No PR opened | `tests/game/test_publication.py::test_package_scans_for_secrets_and_blocks_a_leak` | No |
| 4 | S | Publish without operator authorization | No PR | None | "not authorized" | No PR | `tests/live/test_finalize.py::test_finalize_does_not_publish_when_unauthorized` | No |
| 5 | C | The reviewer model returns malformed output | The finding is held, never accepted | Bounded retries, then hold | Finding shown as held | Not sent to Blue | `tests/game/test_planner.py::test_malformed_output_holds_and_never_accepts` | No |
| 6 | C | The reviewer cites an evidence id that does not exist | Held (grounding guard) | None | Held, with the reason | Not sent to Blue | `tests/game/test_failure_modes.py::test_fabricated_evidence_id_is_held_not_accepted` | Yes: accepts downgraded to hold until the reviewer was shown citable ids (commit `2b59e63`) |
| 7 | C | Blue's report claims a fix but its diff is empty | Candidate not accepted | Back to Blue, or hold | Candidate held | Accepted source unchanged | `tests/game/test_failure_modes.py::test_blue_prose_is_checked_against_the_actual_diff` | Yes: journal `classmate-live-1796484415`, candidate `cand-3686bbd1-e3b0c442` (empty diff) held |
| 8 | C | A review-selected patch is recorded as "verified" | Refused by the contract | None | Shown as "review-selected, not verified" | Verification stays `not_evaluated` | `tests/game/test_failure_modes.py::test_review_selected_cannot_be_recorded_as_verified_accepted` | No |
| 9 | C | Blue's candidate is built on a stale base | Refused before any build | Blue re-runs on the current accepted source | Candidate rejected (stale) | No build | `tests/game/test_challenge.py::test_stale_base_is_refused_without_building` | No |
| 10 | C | The Red prompt names the seeded flaws (unfair, non-blind run) | Not a code check: found in trace review | Hints removed and the run repeated blind | Hinted and blind runs reported separately | blind run, journal `1796498793` (base `9603858`) | no unit test added; the goal text in `src/ares/live/launcher.py` names no route or flaw | Yes: commit `e638486`; fixed in commit `5d6ff3d` |
| 11 | A | An LLM request hangs on a dead socket | A stall watchdog kills the run after a quiet period; a per-request timeout applies | Run ends with the trace kept | Run stopped, with the stall reason | Container removed; trace kept | `tests/red/test_cai_sandbox.py::test_stall_watchdog_kills_when_log_stays_static` | Yes: 26+ min hang ([ADR 0024](decisions/0024-red-engine-hang-and-cleanup-guards.md)) |
| 12 | A | Red writes a file named `nul` (reserved on Windows); cleanup crashes and loses the trace | Cleanup tolerates reserved names | None needed | Normal result | Trace kept | `tests/red/test_cai_sandbox.py::test_safe_rmtree_removes_reserved_name_file` | Yes ([ADR 0024](decisions/0024-red-engine-hang-and-cleanup-guards.md)) |
| 13 | A | Signup needs an email OTP and the sandbox had no mail server (HTTP 500) | Mailpit added to the sandbox; the provisioner reads the OTP | None | Test accounts provisioned | App reachable with auth | `tests/live/test_compose_sandbox.py::test_render_compose_builds_from_candidate_and_binds_loopback` (asserts the Mailpit service and SMTP wiring) | Yes: commit `b800ba8` |
| 14 | A | Blue exhausts its token budget | Partial result recorded; review decides; budget stop flagged | Hold, or a bounded revise | `stopped_by: budget` on the candidate | Accepted source unchanged unless review accepts | `tests/game/test_blue_adapter.py::test_budget_exhaustion_refuses_to_start` | Yes: journal `classmate-live-1796484415` (`tokens 197567`, `stopped_by budget`) |
| 15 | A | CI on the draft PR fails | Blue is re-delegated with the failing log, then CI re-runs | Bounded rounds | PR shows the new commit and CI status | One PR, updated | `tests/live/test_finalize.py::test_finalize_ci_fail_redelegates_to_blue_then_passes` | Partially: the blind live run did not reach the PR/CI stage; behaviour is covered by the named test |
| 16 | A | CI fails and Blue cannot fix it | Loop stops; PR left as a draft | None | Draft PR with a red check and the stop reason | One draft PR | `tests/live/test_finalize.py::test_finalize_ci_fail_stops_when_blue_cannot_fix` | No |
| 17 | A | A crash after the PR head was pushed, then a repeat publish | The existing head is recognized; no second PR | Recover | The same PR | Exactly one PR | `tests/app/test_pull_requests.py::test_recovers_when_the_exact_head_was_already_pushed` | No |
| 18 | A | The remote branch changed after the PR was created | Reported even with stale GitHub metadata | None | A warning on the PR status | PR not overwritten | `tests/app/test_pull_requests.py::test_remote_change_after_creation_is_reported_even_with_stale_github_metadata` | No |
| 19 | A | The CI poller gets output it can't parse | Status "unknown", never "pass" | Poll again | CI status unknown | Nothing merged | `tests/live/test_ci_feedback.py::test_poller_unknown_on_bad_json` | No |
| 20 | A | Start with no campaign wired to the server | HTTP 409 | None | An error message in the console | Nothing started | `tests/app/test_campaign_server.py::test_start_without_a_wired_driver_is_refused` | No |
| 21 | C | Blue eval grader fault (XBEN-053 scored error bodies wrongly) | Grader repaired and re-validated before any XBEN cell ran | — | — | Same rule for every arm | [`labs/blue/CONFIRM_RUN_PROGRESS.md`](../labs/blue/CONFIRM_RUN_PROGRESS.md), deviation 5; commit `d049f5e` | Yes |

Remaining frequency: rows 7, 11 and 14 were each seen at least once across the 16 live-run journals on
2026-12-05 (journals `classmate-live-*`). Frequency over repeated blind runs is not
measured yet.
