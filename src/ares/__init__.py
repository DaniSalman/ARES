"""ARES — Adversarial Self-Hardening for Application Security.

A dual-agent security system: a Red agent that proves vulnerabilities against an
authorized target and a Blue agent that patches them, in a continuous
exploit -> patch -> re-test loop.

Two invariants hold everywhere in this package:

1. Scope is structural. All target access goes through ``ares.scope`` guards.
2. A finding is only ``confirmed`` with an executed PoC and an observable side
   effect (enforced by ``ares.findings``).
"""

__version__ = "0.1.0"
