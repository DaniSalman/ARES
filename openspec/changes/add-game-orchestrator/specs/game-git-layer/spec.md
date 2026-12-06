# Game git layer

## ADDED Requirements

### Requirement: Deterministic git operations

Every git and GitHub operation of a game SHALL be performed by plain code whose
inputs come from the game state. No language model SHALL choose, compose or run
a git or GitHub command. The repository write credential SHALL never be given to
an agent.

#### Scenario: Same game, same history

- **WHEN** the same game state is replayed twice in fresh copies of a repository
- **THEN** both copies have the same branch name, commit count, commit messages
  and file contents

### Requirement: Game branch

A game SHALL run on a new branch `ares/game_v0/<run-id>` created from the commit the
game started on. The layer SHALL never commit to, reset or force-push the
starting branch or the default branch.

#### Scenario: Starting branch untouched

- **WHEN** a game ends with any outcome
- **THEN** the starting branch points at the same commit as before the game

### Requirement: One commit per verified fix

Each diff with verdict `fixed` SHALL become one commit whose message names the
finding id, the vulnerability class and the round. A diff with any other verdict
SHALL leave the branch and working tree unchanged.

#### Scenario: Rejected diff leaves no trace

- **WHEN** a diff gets the verdict `broken`
- **THEN** the branch tip and the working tree are identical to before the turn

### Requirement: Regression tests at the end

When a game ends with at least one fixed finding, the layer SHALL add one commit
that places the exploit of every fixed finding under `tests/security/` as a
test that fails if the vulnerability returns. Exploits of unresolved findings
SHALL NOT be committed.

#### Scenario: Unresolved exploit stays out

- **WHEN** a game ends with one fixed and one unresolved finding
- **THEN** `tests/security/` contains a test for the fixed one only

### Requirement: One draft pull request

When asked to publish, the layer SHALL push the game branch and open one draft
pull request into the starting branch, through the existing
`PullRequestPublisher`. The body SHALL be generated from the game
log by a template: outcome, one row per finding (class, verdict, rounds, commit),
the developers' test result before and after, and the unresolved findings
without their payloads. The layer SHALL NOT merge the pull request. Publishing
SHALL be a separate, explicit step that is off by default.

#### Scenario: Local game publishes nothing

- **WHEN** a game runs without the publish option
- **THEN** nothing is pushed and no pull request is opened
