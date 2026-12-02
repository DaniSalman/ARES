"""The v2 planner round: overview in, grounded intents out (T9.1/T9.2).

Tools follow ARTEX at ``BaaRai/ARTEX@e38f58d`` (``agent/tools.go`` ``PlannerTools``;
[BaaRai@pin]): graph overview, node detail, summary expansion, worker trace lookup,
``add_intent`` (parent ids must be verified facts or confirmed findings; priority 0-10),
``goal_met``. The "at most 4 new intents per round" rule is a prompt rule, as in the
reference. The planner has NO target-touching tools. ``goal_met`` is accepted only with a
confirmed finding id (goal evaluation from evidence only). ``finish`` ends the run.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agents import Agent, RunConfig, Runner, function_tool

try:
    from agents import MaxTurnsExceeded
except ImportError:  # pragma: no cover
    from agents.exceptions import MaxTurnsExceeded

from ares.red.engine import Objective, Step, Target
from ares.red.graph.types import NodeKind, Verdict
from ares.red.model import ModelClient
from ares.red.planner.overview import expand_summary as _expand_summary
from ares.red.planner.overview import node_detail, render, worker_trace
from ares.red.planner.store_v2 import IntentRefused, V2Graph
from ares.red.planner.worker import authorization_header
from ares.red.sdk_engine import LiteLlmSdkModel, _OurModelProvider

__all__ = ["RoundResult", "planner_prompt", "run_planner_round"]


@dataclass
class RoundResult:
    round_no: int
    created: list[int] = field(default_factory=list)
    refused: int = 0
    goal_met: bool = False
    finished: bool = False
    error: str | None = None


def planner_prompt(target: Target, objective: Objective) -> str:
    classes = ", ".join(c.value for c in objective.vuln_classes) or "access-control"
    return (
        authorization_header(target)
        + "\nROLE: you are the PLANNER. You never touch the target yourself. Workers execute the\n"
        "intents you create, one at a time, and record facts and findings in the graph.\n\n"
        f"Objective: find and PROVE a {classes} vulnerability on the target. Only the system's\n"
        "confirmer can confirm a finding.\n\n"
        "Each round you receive the graph overview. Then:\n"
        "- add_intent(summary, parent_ids, priority): one investigation direction (what + why).\n"
        "  parent_ids MUST be ids of observed facts, the origin fact, or confirmed findings that\n"
        "  justify it. Add at most 4 new intents per round; do not duplicate open intents.\n"
        "- get_node / expand_summary / get_worker_trace: fetch full evidence by id when the\n"
        "  overview is not enough (folded and older facts are only shown by id).\n"
        "- goal_met(finding_ids, rationale): only when a listed finding has verdict=confirmed.\n"
        "- finish(reason): end the engagement when nothing worthwhile remains.\n"
        "When you have made this round's decisions, reply with a one-line summary."
    )


def run_planner_round(
    *,
    client: ModelClient,
    graph: V2Graph,
    target: Target,
    objective: Objective,
    recorder: list[Step],
    max_turns: int,
) -> RoundResult:
    result = RoundResult(graph.round_no())

    def obs(text: str) -> str:
        if recorder:
            recorder[-1].observation = text
        return text

    @function_tool
    def graph_overview() -> str:
        """The current graph overview (same format as the round input)."""
        return obs(render(graph))

    @function_tool
    def get_node(node_id: int) -> str:
        """Full detail and evidence of any node of this run, by id."""
        return obs(node_detail(graph, node_id))

    @function_tool
    def expand_summary(summary_id: int) -> str:
        """The members of a summary, with their original evidence."""
        return obs(_expand_summary(graph, summary_id))

    @function_tool
    def get_worker_trace(intent_id: int) -> str:
        """The recorded worker actions of an intent."""
        return obs(worker_trace(graph, intent_id))

    @function_tool
    def add_intent(summary: str, parent_ids: list[int], priority: int = 5) -> str:
        """Create one grounded investigation intent for a worker."""
        try:
            intent_id = graph.add_intent(summary, parent_ids, priority)
        except IntentRefused as exc:
            result.refused += 1
            return obs(f"REFUSED: {exc}")
        result.created.append(intent_id)
        return obs(f"created intent #{intent_id}")

    @function_tool
    def goal_met(finding_ids: list[int], rationale: str) -> str:
        """Declare the objective met. Requires at least one CONFIRMED finding id."""
        confirmed = [
            fid
            for fid in finding_ids
            if (row := graph.node(int(fid))) is not None
            and row["kind"] == NodeKind.FINDING.value
            and row["verdict"] == Verdict.CONFIRMED.value
        ]
        if not confirmed:
            return obs("REFUSED: goal_met needs the id of a finding with verdict=confirmed.")
        for goal in graph.rows().values():
            if goal["kind"] == NodeKind.GOAL.value and goal["state"] == "open":
                graph.store.set_state(int(goal["id"]), "met")
        result.goal_met = True
        return obs(f"goal met by confirmed finding(s) {confirmed}")

    @function_tool
    def finish(reason: str) -> str:
        """End the engagement."""
        result.finished = True
        return obs("engagement finished")

    tools = [graph_overview, get_node, expand_summary, get_worker_trace, add_intent, goal_met,
             finish]  # fmt: skip
    model = LiteLlmSdkModel(client, recorder=recorder)
    agent = Agent(
        name="ARES-Red-Planner",
        instructions=planner_prompt(target, objective),
        tools=tools,
        model=model,
    )
    config = RunConfig(model_provider=_OurModelProvider(model), tracing_disabled=True)
    first_step = len(recorder)
    try:
        Runner.run_sync(agent, render(graph), max_turns=max_turns, run_config=config)
    except MaxTurnsExceeded:
        result.error = "planner turn cap reached"
    except Exception as exc:  # noqa: BLE001 - a failed round is an empty round, not a crash
        result.error = type(exc).__name__
    for step in recorder[first_step:]:
        step.action = f"[planner r{result.round_no}] {step.action}"
    return result
