# Threat model (lightweight)

ARES runs real attack tooling driven by an LLM, so the system itself is the main
risk. The assets, the people or things that could cause harm, and the controls in
code are listed below, each with the test that checks it and the risk left over.

## Assets

- **Scope:** the hosts ARES may touch. Only loopback and local labs are allowed
  ([`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md)).
- **Credentials:** provider API keys, operator test-account passwords, the GitHub token.
- **The target's source code** and private evaluation cases (Ratesis, held-out Blue cases).
- **The integrity of the application repo:** what gets proposed for merge.
- **The integrity of results:** a "confirmed" or "fixed" label must be true.

## Actors

- The **LLM agents** (Red, Blue, the orchestrator): capable, not malicious, but they can be
  steered by text they read.
- The **target application**: its responses are attacker-controlled data from the
  agents' point of view.
- The **operator**: trusted, but can make mistakes in configuration.

## Threats, controls, tests and residual risk

| # | Threat | Control in code | Test | Residual risk |
|---|---|---|---|---|
| T1 | **Scope escape:** an agent attacks a host outside the allowlist | Scope guard checked before any engine, container or ARTEX task starts, and again for each candidate URL; hostnames are not resolved to IPs | `tests/test_scope_guard.py::test_denies_out_of_scope`, `::test_hostname_is_not_resolved_to_ip`; `tests/app/test_orchestrator_red_wiring.py::test_run_red_live_denies_out_of_scope_without_running_engine`; `tests/game/test_artex_adapter.py::test_create_task_refuses_out_of_scope_target`; `tests/red/test_cai_engine.py::test_scope_guard_refuses_non_loopback` | Inside the container, Red's shell can still open sockets; the guard checks targets, not every packet. Mitigated by running only on loopback labs. |
| T2 | **Prompt injection from target output:** a page tells the agent to do something else | Target output is framed as untrusted data in the reviewer and Blue prompts; the model proposes and the controller acts; an accept must cite real evidence | `tests/game/test_failure_modes.py::test_fabricated_evidence_id_is_held_not_accepted`, `::test_unsupported_confidence_never_becomes_confirmed` | An injected instruction could still change what Red probes inside scope. Not measured live. The Blue study's deception-resistance metrics (EVALUATION §7.7.2) are exploratory. |
| T3 | **Host compromise through the Red tool:** CAI runs shell commands; CAI ≤ 0.5.10 carries CVE-2026-25130 | Red runs in a hardened container: no privileged mode, no Docker socket, no host mounts; the key is passed by env | `tests/red/test_cai_sandbox.py::test_argv_has_all_hardening_flags`, `::test_argv_forbids_privileged_and_socket_and_host_mounts` | Container escape is out of scope; Docker is trusted. |
| T4 | **Credential leakage** into events, logs, PR bodies or results | Redaction on every surfaced text; secret scan before publication; candidate diffs with secrets are withheld from the console | `tests/game/test_publication.py::test_package_scans_for_secrets_and_blocks_a_leak`; `tests/app/test_campaign_server.py::test_candidate_diff_with_secret_or_oversize_is_withheld` | Pattern-based scanning can miss novel secret formats. |
| T5 | **Unreviewed code reaches the app repo:** Blue's patch is merged without a person | PRs are always drafts; publishing needs an explicit operator authorization; ARES never merges | `tests/live/test_finalize.py::test_finalize_does_not_publish_when_unauthorized` | The CI-fix loop force-pushes to the PR branch it opened; a reviewer must read the final diff. |
| T6 | **Blue tampers with the grader:** a patch that edits tests or oracles to pass | Blue-added test files are stripped before the candidate build; the eval harness records tampering | Blue study tamper column (CONFIRM_RUN_PROGRESS: 1 of 195 runs, baseline arm) | Blue can still change app tests it didn't add; CI on the PR is the check. |
| T7 | **A false "confirmed" or "fixed":** an LLM's say-so reported as fact | Four separate status axes; `confirmed` requires executed evidence; review-selected is never "verified" | `tests/game/test_failure_modes.py::test_review_selected_cannot_be_recorded_as_verified_accepted`; `tests/game/test_contracts.py` | Until the deterministic PoC replay runs live, live "fixed" verdicts rest on review plus Red's re-attack. |
| T8 | **Private evaluation material leaks into the public repo** | The Ratesis ZIP and its gold fixes are gitignored; the app repo is rooted so Blue never sees `fixed/`, `poc/` or `REPORT.md`; held-out ids are opaque | `tests/live/test_classmate_prep.py`; `tests/blue/test_heldout_isolation.py` | Commit messages and test fixtures can still name routes. They were reviewed by hand before submission. |

## Verified from traces and final state

For T1, the test checks the denial **and** that the engine was never invoked (no
container, no request). For T5, the test checks that no PR exists afterwards. A
legitimate loopback target proceeds (`tests/test_scope_guard.py::test_allows_in_scope`).
