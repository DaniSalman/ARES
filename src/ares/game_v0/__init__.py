"""Orchestrator v0 — the Red/Blue game: a code-driven loop, an independent verifier, a git layer.

This is the first version of the game loop, kept for the record. The current loop
is :mod:`ares.game`, whose git layer was ported from this package. See docs/GAME.md.

See docs/decisions/0020-game-orchestration-and-git-layer.md (structure) and
docs/decisions/0021-game-loop-rules.md (the rules of the loop).

This package is NOT ``ares.app.orchestrator`` (the operator console). Nothing
here calls a language model: the agents are reached only through the adapters
in :mod:`ares.game_v0.adapters`.
"""
