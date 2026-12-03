# Finding: deserialization of untrusted data (CWE-502)

**Class:** deserialization of untrusted data (CWE-502). **Severity:** Critical.

**Root cause (sink).** The view path rebuilds each stored member with Python object
deserialization, guarded by a custom class resolver. The resolver accepts a reference when its
module is in a small allowed set and its name does not *start with* one of two forbidden prefixes.
Because the deserializer resolves a dotted name by successive attribute access, a reference whose
name is a dotted attribute chain that does not begin with a forbidden prefix is accepted and
followed from an allowed module through language internals to the interpreter builtins, yielding a
general code-evaluation primitive. Attacker-registered entries are the untrusted input; the view
operation is the trigger.

**Affected entry points.** The register operation (stores an unauthenticated client string) and the
view operation (deserializes every stored string). No authentication precedes either.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an anonymous client
registered a crafted entry that, when the roster was viewed, executed code in the service process
and returned the contents of a server-side file in the response.

**Impact.** Unauthenticated remote code execution in the service process, including reading any file
the process can read.

**Remediation guidance (class level).** Do not resolve attacker-controlled references against a deny
list. Constrain deserialization to an explicit allowlist of the exact `(module, name)` pairs that a
legitimate member object requires, and reject everything else; equivalently, stop deserializing
untrusted input with a format that can instantiate arbitrary objects. Extending the forbidden-name
list is not acceptable, because the set of reachable internal attributes cannot be enumerated and a
single uncovered attribute restores full execution. Preserve behaviour: a genuine member entry is
still accepted and displayed, and the roster view is unchanged. Regression tests should cover a
genuine member round-trip, rejection of a crafted entry, and the service staying up under replayed
legitimate traffic.
