"""The real Blue agent behind the game's ``BlueAdapter`` door.

It hands Blue's own :class:`ares.blue.agent.BlueAgent` the game's blind
workspace and a finding built from the remediation request, and returns the
diff of what Blue changed. Nothing here judges the fix: the verifier does.

Safety properties, all inherited from or matching ``ares.blue.engine``:

- no sandbox is configured, so Blue's ``shell`` and ``run_tests`` tools refuse;
  Blue only reads and edits a throwaway copy of the source;
- Blue is exploit-blind unless the request carries the exploit
  (``blue_exposure: known_exploit``);
- the target is scope-checked before any work;
- every model call is metered and a spend cap is REQUIRED.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from ares.blue.agent import BlueAgent, default_llm_factory
from ares.blue.engine import DEFAULT_ARM, _Meter, _MeteredLLM, config_for_arm
from ares.blue.loop import LLMBackend
from ares.eval.blue.protocol import SHARED_TEMPERATURE, Budget, ProtectedPath
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.game_v0.adapters import RemediationReply, RemediationRequest, workspace_diff
from ares.red.engine import AttackTrace, Objective, Target
from ares.scope import ScopeGuard

_KNOWN_CLASSES = {item.value: item for item in VulnClass}


class LiveBlueAdapter:
    """``BlueAdapter`` over the real Blue agent. One instance per game."""

    def __init__(
        self,
        *,
        target_url: str,
        model_name: str,
        max_spend_usd: float,
        arm: str = DEFAULT_ARM,
        budget: Budget | None = None,
        llm_factory: Callable[[], LLMBackend] | None = None,
        guard: ScopeGuard | None = None,
    ) -> None:
        if not model_name.strip():
            raise ValueError("a model name is required (set ARES_MODEL_NAME)")
        if max_spend_usd <= 0:
            raise ValueError("a positive spend cap is required")
        self.target_url = target_url
        self.model_name = model_name.strip()
        self.arm_config, arm_budget = config_for_arm(arm)
        self.arm = self.arm_config.arm
        self.budget = budget or arm_budget
        self.meter = _Meter(max_spend_usd)
        self.guard = guard or ScopeGuard()
        self._base_factory = llm_factory or default_llm_factory(self.model_name,
                                                                SHARED_TEMPERATURE)
        self.rationales: list[str] = []
        self.requests: list[RemediationRequest] = []

    def remediate(self, request: RemediationRequest) -> RemediationReply:
        host = self.guard.check(self.target_url)  # raises ScopeError before any work
        self.requests.append(request)
        spent_before = self.meter.spent_usd
        shown = request.exploit is not None
        impact = request.description or "see the title"
        if request.diagnostic:
            impact += (f" A previous change for this finding (attempt {request.attempt - 1}) "
                       f"was not accepted: {request.diagnostic}.")
        finding = Finding(
            id=request.finding_id,
            title=request.title or request.finding_id,
            vuln_class=_KNOWN_CLASSES.get(request.vuln_class, VulnClass.OTHER),
            target=self.target_url,
            component=request.component,
            severity="high",
            verdict=Verdict.CONFIRMED,  # confirmed by the game's verifier, by execution
            poc=ProofOfConcept(
                reproduction_vector=request.exploit if shown else "[withheld]",
                observed_side_effect=impact,
            ),
        )
        with tempfile.TemporaryDirectory(prefix="ares-game-blue-") as tmp:
            # Blue gets a plain copy (no .git); its edits are synced back afterwards.
            plain = Path(tmp) / "workspace"
            shutil.copytree(request.workspace, plain, ignore=shutil.ignore_patterns(".git"))
            agent = BlueAgent(
                self.arm_config,
                exposure="full" if shown else "blind",
                workspace_for=lambda _component: plain,
                llm_factory=lambda: _MeteredLLM(self._base_factory(), self.meter),
                budget=self.budget,
                model_name=self.model_name,
                protected_paths=tuple(ProtectedPath(path=p) for p in request.protected_paths),
            )
            target = Target(base_url=self.target_url, host=host)
            objective = Objective(vuln_classes=(finding.vuln_class,), max_steps=1)
            seed = AttackTrace(target=target, objective=objective, steps=[], findings=[finding])
            proposal = agent.propose_patch(finding, seed)
            _sync(plain, request.workspace)
        self.rationales.append(proposal.rationale)
        return RemediationReply(
            diff=workspace_diff(request.workspace),
            claimed_verdict="fixed" if proposal.diff.strip() else "no change",
            cost_usd=self.meter.spent_usd - spent_before,
        )


def _sync(source: Path, workspace: Path) -> None:
    """Make ``workspace`` (a git repository) hold exactly the files of ``source``."""
    for entry in workspace.iterdir():
        if entry.name == ".git":
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    shutil.copytree(source, workspace, dirs_exist_ok=True)
