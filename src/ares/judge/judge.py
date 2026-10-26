"""Judge skeleton (Iteration 3)."""

from __future__ import annotations

from dataclasses import dataclass

from ares.findings import Verdict


@dataclass
class JudgeDecision:
    reasoning: str       # chain-of-thought, produced BEFORE the verdict
    verdict: Verdict


class Judge:
    """Assigns a verdict, forcing chain-of-thought before the decision."""

    def __init__(self, model_name: str | None = None) -> None:
        # Defaults to ARES_JUDGE_MODEL_NAME (a different family from the generator).
        self.model_name = model_name

    def judge(self, question: str, evidence: str) -> JudgeDecision:
        raise NotImplementedError(
            "Judge.judge is implemented in Iteration 3 (see backlog: "
            "'LLM-as-judge with CoT-before-verdict')."
        )
