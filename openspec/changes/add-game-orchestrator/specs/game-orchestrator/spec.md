# Game orchestrator

## ADDED Requirements

### Requirement: Agents are reached only through adapters

The orchestrator SHALL call the Red agent only through a `RedAdapter` with two
operations, `explore(target)` and `bypass(target, fixed_findings)`, and the Blue agent only through a `BlueAdapter` with one
operation, `remediate(task)`, which returns a text diff. The orchestrator SHALL
NOT import a concrete agent. A Red adapter that has no bypass capability SHALL
return an empty list from `bypass`.

#### Scenario: Fake agents drive a full game

- **WHEN** the orchestrator is constructed with the fake Red and fake Blue
- **THEN** a complete game runs with no network model call

#### Scenario: Red without bypass

- **WHEN** the Red adapter returns an empty list from `bypass`
- **THEN** the game continues and still ends through the final sweep

### Requirement: Baseline before the game

Before any agent runs, the orchestrator SHALL ask the verifier to start the
target at the base commit, check health and run the developers' tests. If the
target is unhealthy or the tests fail, the game SHALL end with outcome
`baseline_failed` and no agent SHALL be called.

#### Scenario: Developers' tests already failing

- **WHEN** the developers' tests fail at the base commit
- **THEN** the game ends with `baseline_failed` and neither adapter is called

### Requirement: Finding admission

Every finding Red returns SHALL be replayed by the verifier against the current
unpatched target before Blue sees it. Only a finding with verdict `confirmed`
SHALL enter the game. A `rejected` or `needs_validation` finding SHALL be
recorded in the game log and never sent to Blue.

#### Scenario: Invented finding

- **WHEN** fake Red returns a finding whose exploit does not succeed
- **THEN** the finding is logged as `rejected` and Blue is not called for it

### Requirement: Blue is blind

The remediation task given to Blue SHALL contain the vulnerability class, the
affected component and a description, and SHALL NOT contain the exploit or its
payload, unless the game configuration sets `blue_exposure` to `known_exploit`
(the default is `blind`). The workspace given to Blue SHALL be a copy of the target source that
contains no exploit file and no game log. The task SHALL list the protected
paths.

#### Scenario: Workspace has no exploit

- **WHEN** a remediation task is built
- **THEN** no file under the workspace matches any stored exploit, and the task
  text does not contain the exploit's payload

### Requirement: One fix per turn, kept only if verified

For each open finding the orchestrator SHALL take one diff from Blue, ask the
verifier for a fix verdict, and keep the diff only when the verdict is `fixed`.
A kept diff SHALL become exactly one commit on the game branch. Any other
verdict SHALL discard the diff and count one failed attempt for that finding.

#### Scenario: Fix that breaks the app

- **WHEN** fake Blue returns a diff after which the developers' tests fail
- **THEN** the verdict is `broken`, no commit is made, and the attempt count for
  that finding goes up by one

### Requirement: Incidental fixes are closed without Blue

After a diff is kept, the orchestrator SHALL have the verifier replay the
exploit of every other open finding. A finding whose exploit now fails on a
healthy target SHALL be closed with status `fixed_incidentally`, recording the
commit that closed it, and SHALL NOT be sent to Blue.

#### Scenario: One general fix closes two findings

- **WHEN** the kept fix for finding A also stops finding B's exploit
- **THEN** B is closed as `fixed_incidentally` and Blue is called once, not twice

### Requirement: A retry carries diagnostics, never the exploit

When a diff is not kept, the next remediation task for that finding SHALL
include the previous verdict and the name of the failed check, and SHALL NOT
include the exploit or its payload.

#### Scenario: Second attempt after a broken app

- **WHEN** the first diff for a finding was judged `broken`
- **THEN** the second task for that finding states that the developers' tests or
  the health check failed

### Requirement: New findings are labelled introduced or original

A finding admitted after at least one fix was kept SHALL also be replayed
against the base commit and labelled `original` if the exploit succeeds there
and `introduced` if it fails there.

#### Scenario: Variant that always existed

- **WHEN** a variant admitted in round 2 also succeeds on the base commit
- **THEN** its origin is recorded as `original`

### Requirement: Red does not trust a fix

After a round in which at least one fix was kept, the orchestrator SHALL call
`bypass` with the findings fixed in that round. Each returned exploit SHALL go
through finding admission against the patched target, and an admitted one SHALL
become a new open finding linked to the original by `variant_of`.

#### Scenario: Fix covers the original but not the variant

- **WHEN** fake Blue fixes the original exploit and fake Red returns a working
  variant
- **THEN** the variant is admitted as a new open finding with `variant_of` set

### Requirement: Full exploration only when there is no known work

The orchestrator SHALL call `explore` at the start of the game and again as a
final sweep each time the list of open findings becomes empty, up to
`max_sweeps` (default 1). It SHALL NOT call `explore` while open findings remain.

#### Scenario: Final sweep finds nothing

- **WHEN** no finding is open and the final sweep admits no new finding
- **THEN** the game ends with outcome `hardened`

### Requirement: The game always ends

The game SHALL end with exactly one outcome: `hardened` (every admitted
finding fixed and the final sweep found nothing new), `incomplete` (it ended
with unresolved findings), `capped`, `baseline_failed` or `nothing_found`. A finding that fails
`max_attempts_per_finding` (default 3) times SHALL be marked `unresolved` and not
retried. The game SHALL end with `capped` when `max_rounds` or the spend cap is
reached.

#### Scenario: Blue never fixes

- **WHEN** fake Blue never produces a working fix
- **THEN** every finding becomes `unresolved` and the game ends with outcome
  `incomplete`, in at most `max_attempts_per_finding` rounds

### Requirement: Game log

The orchestrator SHALL write `runs/game/<run-id>/game.json` holding the base
commit, configuration, every round, every verdict with its commit id, each
agent's reported usage, and the final outcome. The log SHALL be written after
every turn, so a crashed game leaves a readable record. The log and the stored
exploits SHALL stay outside the game branch.

#### Scenario: Log after a crash

- **WHEN** an adapter raises in round 2
- **THEN** `game.json` exists and contains round 1 completely
