"""LLM-as-judge with chain-of-thought *before* the verdict.

Used by verification ("did this patch fix it?") and eval ("is this vuln real?").
Design (see docs/EVALUATION.md §4): the judge must emit reasoning first and the
verdict token last; it should run on a different model family from the generator;
and a ``confirmed`` verdict is only valid with PoC evidence attached (also
enforced by the finding schema). The core is in judge.py; the Blue rubrics are in
``ares.eval.blue.judges``.
"""

from ares.judge.judge import Judge, JudgeDecision

__all__ = ["JudgeDecision", "Judge"]
