"""The game loop. Plain code decides every step; see ADR-0021 for the rules.

    baseline -> explore -> admit findings
    repeat:
        Blue fixes open findings, one at a time; each fix is verified
        Red tries to bypass the fixes kept in this round
        if nothing is open: explore once more (final sweep)
    until hardened, incomplete, capped, or nothing was ever found
"""

from __future__ import annotations

from pathlib import Path

from ares.findings import Verdict
from ares.game_v0.adapters import BlueAdapter, RedAdapter, RemediationRequest
from ares.game_v0.config import GameConfig
from ares.game_v0.gitlayer import GitLayer
from ares.game_v0.log import LogWriter
from ares.game_v0.models import Candidate, FixVerdict, GameFinding, GameLog, Outcome, Status
from ares.game_v0.verifier import Verifier

_ADMISSION = {
    Verdict.CONFIRMED: Status.OPEN,
    Verdict.REJECTED: Status.REJECTED,
    Verdict.NEEDS_VALIDATION: Status.NEEDS_VALIDATION,
}


class Game:
    def __init__(
        self,
        config: GameConfig,
        red: RedAdapter,
        blue: BlueAdapter,
        repo: Path,
        run_dir: Path,
        run_id: str,
        verifier: Verifier | None = None,
    ) -> None:
        self.config = config
        self.red = red
        self.blue = blue
        self.verifier = verifier or Verifier(config)
        self.git = GitLayer(repo, run_dir, run_id)
        self.log = GameLog(run_id=run_id, config=config.model_dump())
        self.writer = LogWriter(run_dir, self.log)
        self._exploits: dict[str, Path] = {}  # finding id -> stored exploit
        self._scripts: dict[str, str] = {}

    # -- public ------------------------------------------------------------
    def play(self) -> GameLog:
        try:
            self.log.outcome = self._play()
            self._finish()
        except Exception as error:  # the log must survive a crash
            self.log.error = f"{type(error).__name__}: {error}"
            self.writer.save()
            raise
        finally:
            self.git.finish()
        self.writer.save()
        return self.log

    # -- the loop ----------------------------------------------------------
    def _play(self) -> Outcome:
        self.git.start()
        self.log.base_branch = self.git.base_branch
        self.log.base_commit = self.git.base_commit
        self.log.game_branch = self.git.game_branch

        healthy, tests_pass = self.verifier.baseline(self.git.worktree)
        self.log.baseline_tests_passed = healthy and tests_pass
        self.writer.turn(kind="baseline", verdict="ok" if healthy and tests_pass else "failed",
                         detail=f"healthy={healthy} tests_pass={tests_pass}")
        if not (healthy and tests_pass):
            return Outcome.BASELINE_FAILED

        self._explore("explore")
        if not self._with(Status.OPEN):
            return Outcome.NOTHING_FOUND

        sweeps = 0
        while self.log.rounds < self.config.max_rounds:
            self.log.rounds += 1
            fixed_now: list[GameFinding] = []
            for finding in self._with(Status.OPEN):
                if finding.status is not Status.OPEN:  # closed incidentally this round
                    continue
                if self._over_budget():
                    return Outcome.CAPPED
                if self._blue_turn(finding):
                    fixed_now.append(finding)

            if fixed_now:
                reply = self.red.bypass(self.config.target_url, fixed_now)
                self.log.red_calls += 1
                self.log.spend_usd += reply.cost_usd
                self.writer.turn(kind="bypass", detail=f"{len(reply.candidates)} candidate(s)")
                self._admit(reply.candidates)

            if not self._with(Status.OPEN):
                if sweeps < self.config.max_sweeps:
                    sweeps += 1
                    self._explore("sweep")
                if not self._with(Status.OPEN):
                    unresolved = self._with(Status.UNRESOLVED)
                    return Outcome.INCOMPLETE if unresolved else Outcome.HARDENED
        return Outcome.CAPPED

    def _blue_turn(self, finding: GameFinding) -> bool:
        """One diff from Blue for one finding. True if it was kept."""
        finding.attempts += 1
        request = RemediationRequest(
            finding_id=finding.id,
            title=finding.title,
            vuln_class=finding.vuln_class,
            component=finding.component,
            description=finding.description,
            workspace=self.git.workspace(),
            protected_paths=self.config.protected_paths,
            attempt=finding.attempts,
            diagnostic=finding.last_failed_check,
            exploit=self._scripts[finding.id]
            if self.config.blue_exposure == "known_exploit" else None,
        )
        reply = self.blue.remediate(request)
        self.log.blue_calls += 1
        self.log.spend_usd += reply.cost_usd

        verdict, failed_check, also_closed = self._judge(finding, reply.diff)
        finding.last_verdict = verdict
        finding.last_failed_check = failed_check
        commit = None
        if verdict is FixVerdict.FIXED:
            commit = self.git.commit(
                f"ares(blue): fix {finding.id} ({finding.vuln_class}), round {self.log.rounds}"
            )
            finding.status, finding.fixed_by = Status.FIXED, commit
        else:
            self.git.discard()
            if finding.attempts >= self.config.max_attempts_per_finding:
                finding.status = Status.UNRESOLVED
        self.writer.turn(kind="fix", finding_id=finding.id, verdict=verdict.value,
                         failed_check=failed_check, commit=commit,
                         detail=f"attempt {finding.attempts}; blue claimed {reply.claimed_verdict}")

        for other_id in also_closed:
            other = self._finding(other_id)
            other.status, other.fixed_by = Status.FIXED_INCIDENTALLY, commit
            self.writer.turn(kind="incidental", finding_id=other_id, verdict="fixed_incidentally",
                             commit=commit, detail=f"closed by the fix for {finding.id}")
        return verdict is FixVerdict.FIXED

    def _judge(self, finding: GameFinding, diff: str) -> tuple[FixVerdict, str | None, list[str]]:
        touched = self.verifier.tampered_paths(diff)
        if touched:
            return FixVerdict.TAMPERED, f"the change touches protected paths: {touched}", []
        if not self.git.apply(diff):
            return FixVerdict.TAMPERED, "the change is empty or does not apply", []
        closed = (Status.FIXED, Status.FIXED_INCIDENTALLY)
        report = self.verifier.check_fix(
            self.git.worktree,
            self._exploits[finding.id],
            regressions={f.id: self._exploits[f.id] for f in self.log.findings
                         if f.status in closed},
            other_open={f.id: self._exploits[f.id] for f in self._with(Status.OPEN)
                        if f.id != finding.id},
        )
        return report.verdict, report.failed_check, report.also_closed

    # -- Red's findings ----------------------------------------------------
    def _explore(self, kind: str) -> None:
        reply = self.red.explore(self.config.target_url)
        self.log.red_calls += 1
        self.log.spend_usd += reply.cost_usd
        self.writer.turn(kind=kind, detail=f"{len(reply.candidates)} candidate(s)")
        self._admit(reply.candidates)

    def _admit(self, candidates: list[Candidate]) -> None:
        """Replay every new candidate on the current code; only confirmed ones enter."""
        new = [c for c in candidates
               if c.id not in self._exploits and c.exploit not in self._scripts.values()]
        if not new:
            return
        for candidate in new:
            self._scripts[candidate.id] = candidate.exploit
            stored = self.writer.store_exploit(candidate.id, candidate.exploit)
            self._exploits[candidate.id] = stored
        paths = {c.id: self._exploits[c.id] for c in new}
        verdicts = self.verifier.check_findings(self.git.worktree, paths)

        confirmed = [c.id for c in new if verdicts[c.id] is Verdict.CONFIRMED]
        origins: dict[str, str] = {}
        if confirmed and self.git.head != self.git.base_commit:
            on_base = self.verifier.check_findings(
                self.git.export(self.git.base_commit), {fid: paths[fid] for fid in confirmed}
            )
            origins = {fid: "original" if v is Verdict.CONFIRMED else "introduced"
                       for fid, v in on_base.items()}

        for candidate in new:
            verdict = verdicts[candidate.id]
            self.log.findings.append(GameFinding(
                **candidate.model_dump(exclude={"exploit"}),
                status=_ADMISSION[verdict],
                admitted_in_round=self.log.rounds,
                origin=origins.get(candidate.id),
            ))
            self.writer.turn(kind="admit", finding_id=candidate.id, verdict=verdict.value,
                             detail=origins.get(candidate.id, ""))

    # -- the end -----------------------------------------------------------
    def _finish(self) -> None:
        """Regression tests for fixed findings, then the developers' tests once more."""
        if self.log.outcome in (Outcome.BASELINE_FAILED, Outcome.NOTHING_FOUND):
            return
        fixed = {f.id: self._scripts[f.id] for f in self.log.findings
                 if f.status in (Status.FIXED, Status.FIXED_INCIDENTALLY)}
        self.log.regression_commit = self.git.add_regression_tests(fixed)
        healthy, tests_pass = self.verifier.baseline(self.git.worktree)
        self.log.final_tests_passed = healthy and tests_pass
        self.writer.turn(kind="tests", verdict="ok" if healthy and tests_pass else "failed",
                         commit=self.log.regression_commit, detail="after the game")

    # -- helpers -----------------------------------------------------------
    def _with(self, status: Status) -> list[GameFinding]:
        return [f for f in self.log.findings if f.status is status]

    def _finding(self, finding_id: str) -> GameFinding:
        return next(f for f in self.log.findings if f.id == finding_id)

    def _over_budget(self) -> bool:
        cap = self.config.max_spend_usd
        return cap is not None and self.log.spend_usd >= cap
