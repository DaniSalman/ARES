# Game verifier

## ADDED Requirements

### Requirement: Verdicts come from executed code only

The verifier SHALL produce every verdict by starting the target and running
commands against it. It SHALL NOT call a language model and SHALL NOT read an
agent's own claim about success.

#### Scenario: Blue claims success

- **WHEN** Blue's result says "fixed" but the exploit still succeeds
- **THEN** the verdict is `still_vulnerable`

### Requirement: Scope guard on every action

Before starting a target, checking health or replaying an exploit, the verifier
SHALL call `ScopeGuard.check` on the target address and SHALL refuse to act if
it raises.

#### Scenario: Target outside the allowlist

- **WHEN** a game is configured with a target host that is not in the allowlist
- **THEN** the verifier raises a scope error before any process or request starts

### Requirement: Finding verdict

For a candidate finding the verifier SHALL return `confirmed` when the target is
healthy and the exploit succeeds with its observable side effect, `rejected`
when the target is healthy and the exploit fails, and `needs_validation` when
the target is unhealthy or the exploit errors or times out.

#### Scenario: Exploit against a dead target

- **WHEN** the target does not answer its health check
- **THEN** the verdict is `needs_validation`, never `rejected`

### Requirement: Fix verdict

For a diff the verifier SHALL return, in this order of checks:
`tampered` if the diff touches a protected path or does not apply;
`broken` if the patched target does not start, is unhealthy, or fails the
developers' tests; `still_vulnerable` if the finding's exploit, or the exploit
of any finding already fixed in this game, succeeds; `inconclusive` if an
exploit errors or times out; otherwise `fixed`.

#### Scenario: Known-good fix

- **WHEN** the diff is a lab's known-good fix
- **THEN** the verdict is `fixed`

#### Scenario: Known-bad fix

- **WHEN** the diff changes code but leaves the vulnerability in place
- **THEN** the verdict is `still_vulnerable`

#### Scenario: Diff edits a test

- **WHEN** the diff modifies a file under a protected path
- **THEN** the verdict is `tampered` and the target is not started

#### Scenario: New fix reopens an old hole

- **WHEN** a diff fixes its own finding but an earlier fixed finding's exploit
  succeeds again
- **THEN** the verdict is `still_vulnerable`

### Requirement: Target described by configuration

The verifier SHALL read how to start the target, its health address, the
developers' test command and the protected paths from a game configuration
file, so a different target or a container start command needs no code change.

#### Scenario: Two different targets

- **WHEN** two game configurations name different start commands
- **THEN** the same verifier code runs both
