"""The Red/Blue game: a code-driven loop, an independent verifier, a git layer.

See docs/decisions/0020-game-orchestration-and-git-layer.md (structure) and
docs/decisions/0021-game-loop-rules.md (the rules of the loop).

This package is NOT ``ares.app.orchestrator`` (the operator console). Nothing
here calls a language model: the agents are reached only through the adapters
in :mod:`ares.game.adapters`.
"""
