"""``PlannerRedEngine`` — the v2 Red engine behind the ``RedEngine`` seam (T10.1).

Planner rounds alternate with single-worker intent runs (design D1): each round advances the
round counter, maintains cold-graph summaries, lets the planner decide, then the
highest-priority open intent is claimed and run by one worker. The run stops on
``goal_met`` (confirmed finding), ``finish``, the worker-turn budget (``max_steps``), the
round cap, or two consecutive rounds with no open intent (stall, [ARES-adaptation] D8).

Scope stays structural: only the worker's adapter (``planner/actions.py``) touches the
target, through the unchanged scope guard. See openspec ``add-v2-planner-engine``.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from pathlib import Path

from ares.findings import Finding, ReplayIdentity, Verdict
from ares.red.confirm import confirm
from ares.red.engine import AttackTrace, Objective, Step, Target
from ares.red.graph import Store
from ares.red.graph.redaction import redact_graph_text
from ares.red.graph.types import NodeKind
from ares.red.model import ModelClient
from ares.red.planner.actions import TargetActions, V1Actions
from ares.red.planner.planner import run_planner_round
from ares.red.planner.store_v2 import V2Graph
from ares.red.planner.summaries import Summarizer, maintain
from ares.red.planner.worker import run_worker
from ares.tooling.runner import GuardedRunner

__all__ = ["PlannerRedEngine", "model_summarizer"]

STALL_ROUNDS = 2


def model_summarizer(client: ModelClient) -> Summarizer:
    """A summarizer over the LiteLLM seam (no tools)."""

    def summarize(system: str, data: str) -> str:
        reply = client.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": data}], []
        )
        return redact_graph_text(reply.text or "")

    return summarize


class PlannerRedEngine:
    def __init__(
        self,
        client: ModelClient,
        runner: GuardedRunner | None = None,
        *,
        identities: list[ReplayIdentity] | None = None,
        confirmer: Callable[[Finding, Target], Verdict] = confirm,
        trace_path: str | Path | None = None,
        graph_path: str | Path | None = None,
        worker_client: ModelClient | None = None,
        summarizer: Summarizer | None = None,
        actions: TargetActions | None = None,
        max_rounds: int = 30,
        worker_max_turns: int = 15,
        planner_max_turns: int = 12,
    ) -> None:
        self.client = client
        self.worker_client = worker_client or client
        self.runner = runner or GuardedRunner()
        self.identities = identities or []
        self.confirmer = confirmer
        self.trace_path = Path(trace_path) if trace_path else None
        self.graph_path = str(graph_path) if graph_path else ":memory:"
        self.summarizer = summarizer or model_summarizer(client)
        self.actions = actions
        self.max_rounds = max_rounds
        self.worker_max_turns = worker_max_turns
        self.planner_max_turns = planner_max_turns
        self.stop_reason = ""

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        trace = AttackTrace(target=target, objective=objective)
        collector: list[Finding] = []
        recorder: list[Step] = []
        classes = ", ".join(c.value for c in objective.vuln_classes) or "access-control"
        actions = self.actions or V1Actions(target, self.identities, self.runner, self.confirmer)

        store = Store(self.graph_path)
        graph = V2Graph(store, uuid.uuid4().hex)
        try:
            store.add_node(
                graph.task_id,
                NodeKind.GOAL,
                state="open",
                label=f"Find and prove a {classes} vulnerability on {target.base_url}",
            )
            origin = f"Authorized target {target.base_url} (host {target.host})."
            if objective.briefing:
                origin += f" Briefing: {objective.briefing}"
            store.add_node(
                graph.task_id,
                NodeKind.FACT,
                state="origin",
                label=" ".join(redact_graph_text(origin).split()),
            )
            self.stop_reason = self._loop(graph, target, objective, actions, collector, recorder)
            graph.stop_running()
        finally:
            store.close()

        trace.steps = recorder
        trace.findings = collector
        if self.trace_path:
            self.trace_path.write_text(
                "".join(
                    json.dumps(
                        {
                            "index": i,
                            "thought": s.thought,
                            "action": s.action,
                            "observation": s.observation,
                        }
                    )
                    + "\n"
                    for i, s in enumerate(trace.steps)
                ),
                encoding="utf-8",
            )
        return trace

    def _loop(
        self,
        graph: V2Graph,
        target: Target,
        objective: Objective,
        actions: TargetActions,
        collector: list[Finding],
        recorder: list[Step],
    ) -> str:
        used = 0
        stalls = 0
        for _ in range(self.max_rounds):
            round_no = graph.next_round()
            maintain(graph, round_no, self.summarizer)
            res = run_planner_round(
                client=self.client,
                graph=graph,
                target=target,
                objective=objective,
                recorder=recorder,
                max_turns=self.planner_max_turns,
            )
            if res.goal_met:
                return "goal_met"
            if res.finished:
                return "finished"
            intent = graph.next_open_intent()
            if intent is None:
                stalls += 1
                if stalls >= STALL_ROUNDS:
                    return "stalled"
                continue
            stalls = 0
            remaining = objective.max_steps - used
            if remaining <= 0:
                return "budget"
            if not graph.claim(int(intent["id"])):
                continue
            outcome = run_worker(
                client=self.worker_client,
                graph=graph,
                intent_id=int(intent["id"]),
                target=target,
                objective=objective,
                actions=actions,
                collector=collector,
                recorder=recorder,
                max_turns=min(self.worker_max_turns, remaining),
            )
            used += outcome.turns
        return "round_cap"
