"""Blue-agent evaluation protocol (capability: blue-evaluation).

Implements `openspec/changes/add-blue-eval-protocol`: the case manifest, the
uniform arm protocol, the normalized trace, and pure metric/statistics functions
over run records. Every funnel stage is decided by an executed oracle; nothing in
this package lets an LLM verdict stand in for one.
"""
