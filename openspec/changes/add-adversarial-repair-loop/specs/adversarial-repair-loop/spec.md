# Adversarial repair loop (review-first profile)

## ADDED Requirements

### Requirement: Active review-first profile

The system SHALL expose an explicit campaign profile and SHALL record which
profile a campaign runs under. The `review_first` profile means the planner
independently reviews ARTEX findings and Blue repairs without a mandatory
independent executed validator before Blue work or source continuation. The
`verified` profile (deferred extension) additionally requires executed
confirmation and the full gate matrix. Evaluation output SHALL identify the
profile used; a `review_first` run SHALL NOT claim the stronger gates passed.

#### Scenario: Profile is recorded and reported

- **WHEN** a campaign is created under the `review_first` profile
- **THEN** the campaign state carries `active_profile = review_first`
- **AND** any result or report derived from it is labelled review-first, not
  independently verified

### Requirement: Four separate status axes

The system SHALL keep the native agent verdict, the planner review decision, the
recorded execution evidence, and the independent verification verdict as four
distinct, independently-set fields. No single field SHALL collapse them. A model
or native `fixed`/`verified` label SHALL NOT, on its own, set the verification
axis or advance the selected working source.

#### Scenario: Native label does not set verification

- **WHEN** a finding carries a native ARTEX verdict of `verified` but no executed
  confirmation exists
- **THEN** its independent verification status is `not_evaluated`
- **AND** the native label is preserved verbatim with its provenance

### Requirement: Confirmation requires executed evidence

A verification verdict of `confirmed` SHALL require a recorded executed proof-of-
concept with an observable side effect under valid preconditions and controls. A
planner review, however confident, SHALL yield at most `review_accepted` and
SHALL NEVER yield `confirmed`.

#### Scenario: Review cannot confirm

- **WHEN** the planner records a high-confidence `accept_for_blue` review of a
  finding
- **THEN** the finding's verification status remains `not_evaluated`
- **AND** constructing a `confirmed` verdict without executed evidence is rejected

### Requirement: Profile-gated planner actions

The planner SHALL emit only actions from a bounded vocabulary, and the controller
SHALL reject a verified-only action (for example `request_confirmation`,
verified `propose_acceptance`) when the active profile is `review_first`.

#### Scenario: Verified-only action rejected under review-first

- **WHEN** the planner proposes a verified-only action under the `review_first`
  profile
- **THEN** the controller rejects it with a concise reason
- **AND** no external action is executed

### Requirement: Review selection is not verified repair

When a reviewed candidate becomes the working snapshot under `review_first`, the
system SHALL record the acceptance as `review_selected`, retaining the unresolved
assumptions and the checks that did not execute. A `review_selected` snapshot
SHALL NOT acquire `verified_accepted` status merely by being used as a parent in a
later round.

#### Scenario: Working continuation stays review-selected

- **WHEN** a candidate is selected for continuation after planner review and an
  ARTEX challenge, with no executed gate matrix
- **THEN** its acceptance kind is `review_selected`
- **AND** its verification status is not `verified_accepted`
