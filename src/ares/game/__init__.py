"""The ARES adversarial repair loop — single execution implementation.

This package is the one place the review-first loop lives (handoff §4.3): a
controller that validates an outer LLM planner's checked proposals, drives ARTEX
(Red) and the implemented Blue system through adapters, preserves truthful
evidence/status, and advances a cumulative working source.

Nothing here executes anything offensive by itself. Every external action is a
structured proposal the controller validates against the scope guard
(`ares.scope`) before it runs. See
`docs/research/ares-adversarial-loop-implementation-handoff.md`.
"""
