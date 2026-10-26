"""Evaluation harness (Iteration 3).

Runs the agents against a fixed seeded-vuln set (and an external-validity slice),
scoring both outcome ("found X/Y, patched X/Y without regression") and trajectory
(right answer for the right reason, read from the OpenTelemetry trace). See
docs/EVALUATION.md.
"""
