"""Data the game passes around and writes to ``game.json``."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class FixVerdict(StrEnum):
    """What the verifier says about one diff from Blue."""

    FIXED = "fixed"
    STILL_VULNERABLE = "still_vulnerable"
    BROKEN = "broken"  # does not start, unhealthy, or the developers' tests fail
    TAMPERED = "tampered"  # touches a protected path, or does not apply
    INCONCLUSIVE = "inconclusive"  # a check could not tell


class Replay(StrEnum):
    """Result of running one exploit once (the exit-code contract)."""

    SUCCEEDED = "succeeded"  # exit 0: the attack worked
    FAILED = "failed"  # exit 1: the target refused it
    INCONCLUSIVE = "inconclusive"  # anything else, or a timeout


class Status(StrEnum):
    OPEN = "open"
    FIXED = "fixed"
    FIXED_INCIDENTALLY = "fixed_incidentally"
    UNRESOLVED = "unresolved"
    REJECTED = "rejected"
    NEEDS_VALIDATION = "needs_validation"


class Outcome(StrEnum):
    HARDENED = "hardened"  # every admitted finding fixed; final sweep found nothing
    INCOMPLETE = "incomplete"  # the game ended with unresolved findings
    CAPPED = "capped"  # max_rounds or the spend cap was reached
    BASELINE_FAILED = "baseline_failed"
    NOTHING_FOUND = "nothing_found"


class Candidate(BaseModel):
    """What a Red adapter returns: a claim plus a runnable exploit."""

    id: str
    title: str
    vuln_class: str
    component: str | None = None  # route / file Blue should look at
    description: str = ""  # never contains the payload
    exploit: str  # script text; see the exit-code contract in verifier.py
    variant_of: str | None = None


class GameFinding(BaseModel):
    """A candidate plus everything the game learned about it."""

    id: str
    title: str
    vuln_class: str
    component: str | None = None
    description: str = ""
    variant_of: str | None = None
    status: Status
    admitted_in_round: int = 0
    origin: str | None = None  # "original" | "introduced" (only for late findings)
    attempts: int = 0
    last_verdict: FixVerdict | None = None
    last_failed_check: str | None = None
    fixed_by: str | None = None  # commit id


class Turn(BaseModel):
    """One line of the game log."""

    round: int
    kind: str  # baseline | explore | admit | fix | incidental | bypass | sweep | tests
    finding_id: str | None = None
    verdict: str | None = None
    failed_check: str | None = None
    commit: str | None = None
    detail: str = ""


class GameLog(BaseModel):
    run_id: str
    base_branch: str = ""
    base_commit: str = ""
    game_branch: str = ""
    config: dict = Field(default_factory=dict)
    baseline_tests_passed: bool | None = None
    final_tests_passed: bool | None = None
    findings: list[GameFinding] = Field(default_factory=list)
    turns: list[Turn] = Field(default_factory=list)
    rounds: int = 0
    red_calls: int = 0
    blue_calls: int = 0
    spend_usd: float = 0.0
    regression_commit: str | None = None
    outcome: Outcome | None = None
    error: str | None = None
