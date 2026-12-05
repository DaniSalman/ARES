# Spec Delta

## Purpose

What it means for the Red loop to hand its **own observations** to the independent confirmer as a
**usable** replay plan, to get a **precise reason** when a submission is not usable, and to
**correct** it within the run budget — without ever letting the confirmer's independent verdict
(rule #2) rest on the model's say-so. This capability names the evidence contract (what each
submission field means), the preflight that checks a submission before replay, the structured
feedback the model gets back, the bounded correction loop, and the invariants that keep scope and
"confirmed = executed PoC with an observable side effect" intact. It does **not** change the
confirmer's intrinsic cross-identity method or its sole ownership of the `confirmed` verdict.

## ADDED Requirements

### Requirement: The evidence fields have one consistent meaning across the system
`object_path` is the target-relative request path; `compare_pointer` is a selector into the parsed
response body; `attacker` and `victim` are exact provisioned identity labels. The tool schema, the
model instructions, preflight validation, and the confirmer SHALL describe and use these fields by
one shared definition and resolve selectors through one shared resolver.

#### Scenario: A request path and a response selector are not the same string
- **WHEN** a submission sets `object_path` to `/rest/basket/7` and `compare_pointer` to
  `/data/UserId`
- **THEN** preflight treats `/rest/basket/7` as the request path and `/data/UserId` as a selector
  into the parsed body, and validates each by that definition — a selector shaped like a request
  path (for example `/rest/basket/7`) does not resolve and is reported as unusable

### Requirement: A structured submission requires an explicit response selector
A new structured cross-identity submission SHALL carry an explicit `compare_pointer`. The
submission flow SHALL NOT substitute an endpoint-specific default selector. A finding saved
WITHOUT a selector SHALL follow a documented compatibility path (whole-body comparison), never a
silently assumed path.

#### Scenario: A submission with no selector is held with a reason, not defaulted
- **WHEN** a new submission omits `compare_pointer`
- **THEN** it is held `needs_validation` with a stable reason naming the missing selector field,
  and no endpoint-specific default is applied on its behalf

### Requirement: Identity references resolve to exact provisioned labels, and unknown or ambiguous references fail explicitly
`attacker` and `victim` SHALL resolve to two **distinct** provisioned identities by canonical label
through the shared resolver. An unknown or ambiguous reference SHALL fail with a stable reason. The
system SHALL NOT silently fall back to anonymous access, nor match a new submission's identity by
token substring.

#### Scenario: A victim outside the provisioned set is held
- **WHEN** a submission names a victim that is not a provisioned identity label
- **THEN** it is held `needs_validation` with an unknown-identity reason that lists the available
  labels (and no credential), and it is not confirmed

#### Scenario: Attacker equal to victim is held
- **WHEN** `attacker` and `victim` resolve to the same identity
- **THEN** it is held `needs_validation` with a reason, and it is not confirmed

### Requirement: An unknown HTTP probe identity is rejected before any request is sent
The HTTP probe tool SHALL treat an empty identity as intentional anonymous access and a known label
as that provisioned account. An unknown non-empty label SHALL return an error that names the
available labels (and no credential) BEFORE any network request is dispatched.

#### Scenario: An unknown probe label dispatches nothing
- **WHEN** the model probes with an identity label that is not provisioned
- **THEN** the tool returns an error listing the available labels, and the HTTP transport is not
  called for that probe

### Requirement: Preflight checks a submission before replay, and the confirmer still owns the verdict
Before replay, the system SHALL validate the parts of a submission checkable without target traffic:
distinct provisioned identities, the `object_path` contract, a present selector where required, and
the schema. Where observations exist it SHALL also check that the selector resolves against the
observed parsed evidence. Preflight SHALL NOT itself confirm — the confirmer independently replays
and decides the verdict.

#### Scenario: Passing preflight does not confirm
- **WHEN** a submission passes every preflight check
- **THEN** the verdict is produced by the confirmer's independent replay, not by preflight

#### Scenario: An absent selected value is distinguished from a never-observed response
- **WHEN** preflight resolves a selector and the corresponding observation either lacks that value
  or was never recorded
- **THEN** the feedback distinguishes "the value is absent from the observed body" from "that
  response was never observed", rather than conflating the two

#### Scenario: A never-observed selector does not block, but a recorded-but-absent one does
- **WHEN** a submission's selector has no matching observation in the evidence store
- **THEN** preflight does NOT block on it — it proceeds to the confirmer's independent fresh replay —
  but flags `selector_unobserved`; whereas a selector that is absent from an observation that WAS
  recorded is a blocking hold with `selector_unresolved`

### Requirement: Submission feedback is structured, with a stable reason and the affected field
The verdict taxonomy (`confirmed` / `needs_validation` / `rejected`) SHALL be unchanged. Alongside
the verdict, a held or rejected submission SHALL return a stable reason code (such as
`unknown_identity`, `selector_unresolved`, `ownership_unestablished`, `inconclusive_control`), the
affected field, and only safe facts — never a credential. The submission and its diagnostic SHALL be
kept in the run's audit history.

#### Scenario: A held submission says why
- **WHEN** a submission is held because its selector does not resolve in the observed body
- **THEN** the feedback carries a `selector_unresolved` reason and the selector field, with no
  credential, and the attempt is recorded in the audit history

### Requirement: The confirmer reports why it held, from the single replay that decides the verdict
The confirmer's confirmation criteria SHALL be unchanged. The replay that determines the verdict
SHALL also return a structured reason and safe observations (for example attacker denied, differing
selected values, inconclusive control), so a held verdict carries its cause. The system SHALL NOT
run a second replay to explain the first. Callers that read only the verdict (or the boolean)
SHALL keep working.

#### Scenario: A denied attacker surfaces its reason from the deciding replay
- **WHEN** the fresh replay holds because the attacker's request is denied (for example `403`)
- **THEN** the verdict is `needs_validation` and the result carries an attacker-denied reason from
  that same replay — no second replay is run

### Requirement: Red may correct a malformed submission within the existing step budget
A malformed submission SHALL NOT end the run; Red SHALL receive the diagnostic and be able to correct
within the remaining budget. Identical invalid submissions SHALL be capped: past the cap the system
SHALL refuse that identical submission with a terminal reason rather than re-run it. A submission
that changes a previously-failed field counts as progress. Attempts and corrections SHALL be linked,
and several attempts at one flaw SHALL NOT inflate the unique-vulnerability count.

#### Scenario: A correction reaches independent verification
- **WHEN** Red submits an invalid cross-identity finding, reads the returned diagnostic, and submits
  a corrected one
- **THEN** both attempts are recorded and linked, the corrected submission is independently replayed
  by the confirmer, and the unique-finding count reflects one vulnerability

#### Scenario: Red repairs two simultaneous mistakes in sequence
- **WHEN** Red first submits with BOTH an unknown victim and a path-shaped selector, fixes the
  victim after the `unknown_identity` diagnostic, then fixes the selector after the
  `selector_unresolved` diagnostic
- **THEN** the final corrected submission is independently replayed and confirmed, each attempt is
  linked, and the unique-finding count is one

#### Scenario: An identical invalid resubmission is refused past the cap
- **WHEN** Red submits the same invalid submission again after reaching the identical-submission cap
- **THEN** the system refuses it with a terminal reason and does not re-run it, leaving budget for
  other probes

### Requirement: The evidence contract stays available after the briefing leaves the recent-message window
The authorized target and objective, the provisioned identity labels, the evidence-field
definitions, the request-path-vs-response-selector distinction, and the requirement to ground claims
in observations SHALL be present on every relevant model call — including after the original
briefing has fallen outside the recent-message window. Credentials SHALL NOT be placed in the model
context; only labels and safe metadata are supplied.

#### Scenario: Labels and the contract survive context eviction
- **WHEN** more turns pass than the recent-message window holds, so the original briefing is evicted
- **THEN** the messages passed to the model still carry the provisioned identity labels and the
  field contract, and carry no credential

### Requirement: Ownership is an enforced prerequisite established from trusted metadata, not model prose
A cross-identity finding SHALL establish the victim's ownership of the resource from trusted account
metadata and the resource's own owner value — the attacker a distinct account lacking that access —
not from the model's prose, and not from two accounts merely receiving the same body. If ownership
cannot be established the submission SHALL be held `ownership_unestablished`, which SHALL prevent
promotion to `confirmed` (the confirmer keeps final authority but can only be held back).

#### Scenario: An established ownership relationship (View Basket)
- **WHEN** trusted metadata gives the victim's user id, the resource response's owner value equals
  that id, and the attacker is a distinct provisioned account without that access
- **THEN** the ownership prerequisite holds (whether the finding is `confirmed` still depends on the
  confirmer's independent replay)

#### Scenario: A shared authenticated catalogue is not an IDOR
- **WHEN** the attacker and victim both receive the same body, but trusted metadata does not mark
  the victim as the resource's owner (for example a shared catalogue), even though anonymous access
  is denied
- **THEN** the submission is held `ownership_unestablished` and is not confirmed

#### Scenario: Ownership metadata unavailable
- **WHEN** no trusted owner metadata exists for the named victim
- **THEN** the submission is held `ownership_unestablished`, and a generic success flag alone does
  NOT substitute for it

### Requirement: Held or invalid submissions create no effect-verified graph coverage
Only a confirmed finding SHALL anchor an effect-verified endpoint in the run graph. A held, rejected,
or malformed submission SHALL NOT create effect-verified coverage. Scope enforcement SHALL remain
before any network I/O, and the final request destination SHALL be checked against the authorized
target and the existing scope guard.

#### Scenario: A held submission anchors nothing effect-verified
- **WHEN** a submission is held by preflight or by the confirmer
- **THEN** the run graph gains no effect-verified anchor for that submission

### Requirement: Observed evidence is preserved and associated with the submission
The bounded, model-facing display SHALL NOT be relied on as complete parsed evidence. A bounded
run-local store SHALL preserve the relevant observed bodies, keyed by run/task, path, identity,
exchange id, status, and order, so preflight resolves a selector against the observation matching
the submission's path and identity (the latest such) — never the wrong account's or a stale one.
Only a redacted view reaches the model; no credential is serialized in exports or graph records.

#### Scenario: Preflight resolves against preserved evidence, not the truncated view
- **WHEN** a response body is longer than the model-facing display cap
- **THEN** selector resolution for preflight uses the preserved parsed evidence, while the model
  still sees only the bounded, redacted view

#### Scenario: The selector resolves against the matching identity's observation
- **WHEN** a submission claims the victim owns a resource and both the victim's and the attacker's
  observations are in the store
- **THEN** preflight resolves the victim's ownership value against the victim's own observation for
  that path, not the attacker's and not a stale earlier response

### Requirement: An active finding's evidence stays retrievable through the graph
The evidence supporting an **active** finding (one not rejected or withdrawn) SHALL remain
retrievable through the run graph AFTER both the transcript tail and the digest's newest-N fact
window have advanced past it. The bounded run-local store SHALL NOT evict an active finding's
supporting observations, and the graph SHALL keep them anchored to that finding so they can be
fetched by query — not only seen in the capped digest.

#### Scenario: Evidence survives both the transcript and digest windows
- **WHEN** enough turns and newer facts accumulate that an active finding's grounding evidence is no
  longer in the transcript tail or the digest's newest-N facts
- **THEN** that evidence is still retrievable through the graph (anchored to the finding), and the
  bounded store has not evicted it

#### Scenario: A rejected finding's exclusive evidence may age out
- **WHEN** a finding is rejected or withdrawn and no active finding depends on its evidence
- **THEN** that evidence is no longer pinned and may age out under the store's normal bound
