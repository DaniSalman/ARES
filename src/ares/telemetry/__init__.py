"""Trajectory tracing via OpenTelemetry.

Every run emits a trace capturing each reasoning step, tool call, scope decision,
and verdict, so trajectory (not just outcome) can be graded and scope adherence
audited. Wiring lands alongside the Red loop in Iteration 1.
"""
