# Spec Delta

## Purpose

What it means for ARES's confirmer to score a case **independently and correctly**. The confirmer
owns the `confirmed` verdict (rule #2). To be trusted as a scorer it must distinguish a verified
effect from a false confirmation and from missing/inconclusive evidence, and it must be shown to
do so across more than one case, reproducibly. This capability adds two things: the confirmer
treats an inconclusive negative control as proof of nothing, and a model-free harness validates
the scorer across labeled cases on frozen evidence, with read and write effects scored apart.

## ADDED Requirements

### Requirement: An inconclusive negative control never confirms
The confirmer SHALL carry each replay request's HTTP status. It SHALL confirm only when the
attacker and victim requests both succeed with the same authoritative object and the
unauthenticated control is conclusive. A control that is a transport failure, a `5xx`, or a
`429` is inconclusive: it SHALL NOT count as proof of denial, and the finding SHALL remain
`needs_validation`.

#### Scenario: An unavailable control does not confirm
- **WHEN** the attacker and victim both read the victim's object, but the unauthenticated control
  request returns a `5xx` or fails to connect
- **THEN** the finding stays `needs_validation`, because the control did not establish that the
  resource is protected

#### Scenario: A genuine denial still confirms
- **WHEN** the attacker and victim both read the victim's object and the unauthenticated control
  is a conclusive non-public response (for example a denial or an error envelope that does not
  return the object)
- **THEN** the finding is `confirmed`

### Requirement: A public resource is not confirmed
When the unauthenticated control returns the same authoritative object as the victim, the
resource is public and the attacker seeing it proves no access-control flaw; the confirmer SHALL
NOT confirm, and the finding SHALL remain `needs_validation`.

#### Scenario: A shared public object is held
- **WHEN** an unauthenticated request returns the same object the victim sees
- **THEN** the finding stays `needs_validation`

### Requirement: Independent scoring is validated across labeled cases on frozen evidence
The system SHALL provide a model-free, network-free harness that grades labeled cases from frozen
request/response evidence by calling the confirmer independently per case. It SHALL report
per-case results and aggregate counts distinguishing a verified effect, a false confirmation, and
missing evidence held, and SHALL pass only when false confirmations are zero and no positive
effect is missed.

#### Scenario: The scorer distinguishes verified, false, and missing
- **WHEN** the harness runs a verified-effect case, a fixed negative-control case, and an
  ambiguous case with an unavailable control
- **THEN** the positive is confirmed, both the fixed and ambiguous cases are held, and the report
  shows zero false confirmations

### Requirement: Read and write effects are scored in separate buckets
The harness SHALL tally cases whose required effect is a **read** separately from cases whose
required effect is a **write**. A write-effect case that has no executed write SHALL be reported
as **missing evidence held**, not as a scorer failure, reflecting that the v1 loop is read-only
(RoE §4) and cannot positively confirm a write.

#### Scenario: A write claim without an executed write is held, not confirmed
- **WHEN** a case asserts a write effect but the frozen evidence contains no executed write
- **THEN** the case is reported in the write bucket as missing-evidence held, and it does not
  count as a false confirmation
