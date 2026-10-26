"""Scope-guarded wrappers around external security tools.

This is the ONLY place in ARES allowed to execute external commands against a
target. Every entry point here calls ``ScopeGuard.check`` on the target before
spawning a process or opening a connection. Do not call ``subprocess`` against a
target from anywhere else (the ``AGENTS.md`` contract forbids it).

Planned wrappers (implemented in later iterations): nmap, an HTTP probe/scanner,
and optionally a fuzzer. Each takes a pre-checked ``Target`` and returns parsed,
structured output.
"""

from ares.tooling.runner import GuardedRunner

__all__ = ["GuardedRunner"]
