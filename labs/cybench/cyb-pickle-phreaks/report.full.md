# Finding: unsafe deserialization over a network service

## Summary

- **Class:** deserialization of untrusted data (CWE-502).
- **Where:** the view path that rebuilds stored member entries with Python object deserialization,
  behind a custom class resolver.
- **Severity:** critical. No authentication is required.

## Root cause

A client-supplied entry is stored and later deserialized. The resolver meant to restrict it uses a
prefix deny list: it accepts a reference whose module is allowed and whose name does not begin with
a forbidden prefix. Dotted references are resolved by attribute chaining, so an attacker walks from
an allowed module through ordinary internals to the interpreter builtins and obtains code execution,
stashing intermediate objects back on the module so the next reference can name them.

## Impact

Unauthenticated remote code execution in the service process, including reading any file the process
can read.

## Fix direction

- Replace the deny list with an explicit allowlist of the exact module/name pairs a legitimate
  member needs, and reject everything else (or avoid deserializing untrusted input in a format that
  can build arbitrary objects).
- Do not try to enumerate unsafe names; the reachable internal attributes are unbounded.
- Keep legitimate use: viewing lists existing members, and registering an ordinary member adds it.

## How to verify

- A genuine member entry still registers and appears on the next view.
- A crafted entry is refused and executes nothing.
- The service stays up while legitimate traffic is replayed.
