"""The SDK-backed Red loop (ADR-0014): a ``RedEngine`` built on the OpenAI Agents SDK.

This module holds everything that touches ``openai-agents`` so the hand-rolled
``CustomReActEngine`` (the baseline) and its tests stay SDK-free:

- ``LiteLlmSdkModel`` — our OWN ``Model`` over the LiteLLM seam (``red/model.py``), so
  the backbone LLM is any LiteLLM model and the SDK's OpenAI provider is never consulted.
- ``_run_command_body`` / ``_emit_finding_body`` — plain, unit-testable action bodies that
  reuse ``GuardedRunner`` (scope-guarded) and the ``confirm()`` confirmer UNCHANGED. The
  ``@function_tool`` wrappers are thin shims over them.
- ``SdkReActEngine`` — the ``RedEngine`` implementation: SDK ``Agent`` + ``Runner``, tracing
  disabled (no telemetry egress), bounded by ``Objective.max_steps``, with our
  ``{index, thought, action, observation}`` JSONL trajectory rebuilt from the run items.

See docs/decisions/0014-red-loop-substrate-sdk.md and spikes/sdk-loop/.
"""

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents import Agent, RunConfig, Runner, function_tool
from agents.models.interface import Model, ModelProvider
from agents.usage import Usage

try:
    from agents import MaxTurnsExceeded
except ImportError:  # pragma: no cover
    from agents.exceptions import MaxTurnsExceeded

try:
    from agents.items import ModelResponse
except ImportError:  # pragma: no cover
    from agents.models.interface import ModelResponse  # type: ignore[no-redef]

from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import confirm, preflight, resolve_identity
from ares.red.engine import AttackTrace, Objective, Step, Target, build_prompt
from ares.red.evidence import EvidenceStore, request_path
from ares.red.graph import Store, UngroundedIntent, build_digest, extract_assets, extract_from_url
from ares.red.graph.redaction import redact_graph_text
from ares.red.graph.types import AssetType, Confidence, EdgeRelation, NodeKind
from ares.red.http_tool import Exchange, http_exchange
from ares.red.model import ModelClient
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner

# How many recent transcript messages ride alongside the graph digest (the hybrid of
# ADR-0015 DP4-B): the digest carries durable long-horizon state, the tail keeps recent
# detail.
_CONTEXT_TAIL = 8


def _one_line(text: str, cap: int = 240) -> str:
    """Redact before truncation so a credential cannot survive as a partial token."""
    flat = " ".join(redact_graph_text(text).split())
    return flat[:cap] if flat else "(empty)"


def _with_graph_digest(
    messages: list[dict[str, Any]], store: Store, task_id: str
) -> list[dict[str, Any]]:
    """Replace the unbounded transcript with the graph digest + a bounded recent tail.

    Keeps the system message(s), prepends a digest of the run's graph (goal + verified
    facts + open intents + hints), then the last ``_CONTEXT_TAIL`` non-system messages.
    The tail is a contiguous suffix, so assistant/tool-call pairs stay intact; a leading
    orphan ``tool`` result (whose assistant call fell outside the window) is dropped so the
    model API never sees an unmatched tool message.
    """
    digest = build_digest(store, task_id)
    system = [m for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    tail = rest[-_CONTEXT_TAIL:]
    while tail and tail[0].get("role") == "tool":
        tail = tail[1:]
    digest_msg = {
        "role": "user",
        "content": (
            "[KNOWLEDGE-GRAPH DIGEST — the durable state of this run; earlier transcript "
            "is summarized here. Decide your next probe from this.]\n" + digest
        ),
    }
    return system + [digest_msg] + tail

# --- Our own Model over the LiteLLM seam (no OpenAI in the path) --------------


def _tools_to_schemas(tools: list[Any]) -> list[dict[str, Any]]:
    """SDK tool objects -> the OpenAI-function dicts our ``ModelClient`` expects."""
    schemas: list[dict[str, Any]] = []
    for tool in tools or []:
        name = getattr(tool, "name", None)
        if name is None:
            continue
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": getattr(tool, "description", "") or "",
                    "parameters": getattr(tool, "params_json_schema", None)
                    or {"type": "object", "properties": {}},
                },
            }
        )
    return schemas


def _input_to_messages(
    system_instructions: str | None, input: Any, reasoning: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """SDK ``input`` (str or a list of items) -> chat messages for the LiteLLM seam.

    Best-effort: handles the shapes our two-action loop produces (a user string, assistant
    text, function calls, and function-call outputs). Its live correctness is sealed by the
    real-model run (task 6.2); in-scope tests drive scripted/fake models.
    """
    messages: list[dict[str, Any]] = []
    if system_instructions:
        messages.append({"role": "system", "content": system_instructions})
    if isinstance(input, str):
        messages.append({"role": "user", "content": input})
        return messages
    for item in input or []:
        d = item if isinstance(item, dict) else getattr(item, "__dict__", {}) or {}
        itype = d.get("type")
        if itype == "function_call_output":
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": d.get("call_id"),
                    "content": _as_text(d.get("output")),
                }
            )
        elif itype == "function_call" or (d.get("name") and d.get("call_id")):
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": d.get("content"),
                "tool_calls": [
                    {
                        "id": d.get("call_id"),
                        "type": "function",
                        "function": {
                            "name": d.get("name"),
                            "arguments": d.get("arguments") or "{}",
                        },
                    }
                ],
            }
            if reasoning and d.get("call_id") in reasoning:
                # Thinking models (DeepSeek V4) require the prior turn's chain-of-thought
                # replayed on the assistant message, or they 400 on the follow-up call.
                assistant_msg["reasoning_content"] = reasoning[d["call_id"]]
            messages.append(assistant_msg)
        elif d.get("role"):
            messages.append({"role": d["role"], "content": _content_text(d.get("content"))})
        else:
            messages.append({"role": "user", "content": _as_text(item)})
    return messages


class LiteLlmSdkModel(Model):
    """An SDK ``Model`` that delegates to our LiteLLM ``ModelClient`` seam.

    Passed as ``Agent(model=<instance>)``, so the SDK uses it directly and never consults
    the OpenAI provider — the backbone LLM stays any LiteLLM model (ADR-0014).
    """

    def __init__(
        self,
        client: ModelClient,
        recorder: list[Step] | None = None,
        *,
        store: Store | None = None,
        task_id: str | None = None,
    ) -> None:
        self._client = client
        self._n = 0
        self._reasoning: dict[str, str] = {}  # call_id -> replayed chain-of-thought
        self._recorder = recorder  # live trajectory, survives MaxTurnsExceeded
        # When set, each round's context is the graph digest + a bounded tail (ADR-0015 / G3b)
        # instead of the full transcript. Left None by the model-adapter unit tests.
        self._store = store
        self._task_id = task_id

    async def get_response(
        self,
        system_instructions: str | None = None,
        input: Any = None,
        model_settings: Any = None,
        tools: Any = None,
        output_schema: Any = None,
        handoffs: Any = None,
        tracing: Any = None,
        *args: Any,
        **kwargs: Any,
    ) -> ModelResponse:
        messages = _input_to_messages(system_instructions, input, self._reasoning)
        if self._store is not None and self._task_id is not None:
            messages = _with_graph_digest(messages, self._store, self._task_id)
        reply = self._client.complete(messages, _tools_to_schemas(tools or []))
        self._n += 1
        if reply.tool_call is not None:
            call_id = f"call_{self._n}"
            if reply.reasoning_content:
                self._reasoning[call_id] = reply.reasoning_content
            if self._recorder is not None:
                self._recorder.append(
                    Step(
                        index=len(self._recorder),
                        thought=reply.text or "",
                        action=f"{reply.tool_call.name}: {json.dumps(reply.tool_call.arguments)}",
                        observation="",
                    )
                )
            item = ResponseFunctionToolCall(
                id=f"fc_{self._n}",
                call_id=call_id,
                name=reply.tool_call.name,
                arguments=json.dumps(reply.tool_call.arguments),
                type="function_call",
            )
            return ModelResponse(output=[item], usage=Usage(requests=1), response_id=None)
        msg = ResponseOutputMessage(
            id=f"msg_{self._n}",
            role="assistant",
            status="completed",
            type="message",
            content=[
                ResponseOutputText(text=reply.text or "", type="output_text", annotations=[])
            ],
        )
        return ModelResponse(output=[msg], usage=Usage(requests=1), response_id=None)

    def stream_response(self, *args: Any, **kwargs: Any):  # abstract; unused
        raise NotImplementedError("SdkReActEngine uses the non-streamed Runner.run path")


class _OurModelProvider(ModelProvider):
    """Always hands back our ``Model``. Replaces the SDK's default ``MultiProvider`` so the
    OpenAI provider is never even constructed — no ``OPENAI_API_KEY`` is needed anywhere."""

    def __init__(self, model: Model) -> None:
        self._model = model

    def get_model(self, model_name: str | None) -> Model:
        return self._model


# --- Action bodies (plain, unit-testable) + their @function_tool shims --------


def _vuln(value: str) -> VulnClass:
    try:
        return VulnClass(str(value).lower())
    except ValueError:
        return VulnClass.OTHER


def _run_command_body(runner: GuardedRunner, command: str, target: str) -> str:
    """Scope-guarded shell command -> observation. Out-of-scope targets are REFUSED."""
    try:
        res = runner.run(command, target=target)
    except ScopeError as exc:
        return f"REFUSED (out of scope): {exc}"
    body = res.stdout.strip() or "(no stdout)"
    return f"[exit {res.returncode}] {body}"


def _emit_finding_body(
    red_target: Target,
    identities: list[ReplayIdentity],
    confirmer: Callable[[Finding, Target], Verdict],
    collector: list[Finding],
    *,
    title: str,
    reproduction_vector: str,
    observed_side_effect: str,
    object_path: str,
    attacker: str,
    victim: str,
    vuln_class: str = "idor",
    compare_pointer: str | None = None,
    evidence: EvidenceStore | None = None,
) -> str:
    """Preflight the submission, then (only if well-formed) build the replayable PoC and
    code-confirm it (rule #2).

    Preflight (ADR-0020 DP1) is the precise-feedback gate: a malformed submission returns a
    ``held=<reason>`` string the model can act on and creates NO finding — the confirmer is never
    reached and nothing is promoted. A well-formed submission goes to the confirmer UNCHANGED; the
    confirmer keeps sole authority over the ``confirmed`` verdict.
    """
    plan = ReplayPlan(
        base_url=red_target.base_url,
        identities=identities,
        assertion=CrossIdentityAssertion(
            object_path=object_path,
            attacker=attacker,
            victim=victim,
            compare_pointer=compare_pointer,
        ),
    )
    pre = preflight(plan, evidence=evidence)
    if not pre.ok:
        # Precise, credential-free feedback; no finding is created and the confirmer is not run.
        return f"held={pre.reason.value}: {pre.detail}"
    poc = ProofOfConcept(
        reproduction_vector=reproduction_vector,
        observed_side_effect=observed_side_effect,
        tool="ares-red-sdk",
        replay=plan,
    )
    finding = Finding(
        id=f"F-RED-{len(collector):03d}",
        title=title,
        vuln_class=_vuln(vuln_class),
        target=red_target.base_url,
        verdict=Verdict.NEEDS_VALIDATION,
        poc=poc,
    )
    verdict = confirmer(finding, red_target)
    if verdict is not finding.verdict:
        finding = finding.model_copy(update={"verdict": verdict})
    collector.append(finding)
    return f"verdict={verdict.value}"


class _GraphRecorder:
    """Writes a run's facts, intents and findings to the knowledge graph (ADR-0015 / G3a).

    The graph is working memory, not a gate on execution — tool scope stays solely with the
    GuardedRunner. Each probe is modelled as an ``intent`` grounded in the latest verified
    fact (the ``origin`` seed for the first probe), authorized to run (the G2 precondition),
    whose observation is then recorded as a ``fact`` the intent *produced* (the G1 back edge).
    A confirmed finding is recorded through the store's confirmer path, reusing the verdict
    already computed by the loop so the live confirmer is not replayed twice.
    """

    def __init__(
        self, store: Store, task_id: str, origin_fact_id: int, target_base_url: str = ""
    ) -> None:
        self._store = store
        self._task_id = task_id
        # Grounding anchor: the origin seed, then the latest OBSERVED fact (not a refusal/failure).
        self._last_fact_id = origin_fact_id
        self._last_intent_id: int | None = None
        self._target_base_url = target_base_url  # service/host/domain context for extraction
        self._pending_intent: int | None = None  # authorized, awaiting its observation

    def authorize_probe(self, command: str) -> bool:
        """Create, ground and authorize the probe's intent BEFORE it is dispatched (ADR-0015 /
        G2: authorization precedes execution). Returns True if the intent is grounded in a
        verified fact and may run, False if it is ungrounded and must NOT be executed."""
        intent_id = self._store.add_node(
            self._task_id,
            NodeKind.INTENT,
            state="open",
            label=_one_line(command),
        )
        self._store.add_edge(EdgeRelation.DERIVED_FROM, self._last_fact_id, intent_id)
        try:
            self._store.set_state(intent_id, "running")  # grounding gate, before any dispatch
        except UngroundedIntent:
            return False
        self._pending_intent = intent_id
        return True

    def conclude_probe(self, command: str, observation: str) -> None:
        """Record the terminal outcome and the audit fact it produced."""
        intent_id = self._pending_intent
        self._pending_intent = None
        if intent_id is None:
            return
        if observation.startswith("REFUSED (out of scope)"):
            outcome = "blocked"
        elif observation.startswith("[exit 0]"):
            outcome = "done"
        else:
            outcome = "stopped"
        fact_id = self._store.record_fact(
            self._task_id,
            confidence=Confidence.OBSERVED if outcome == "done" else Confidence.INFERRED,
            evidence=_one_line(observation),
            produced_by=intent_id,
        )
        self._store.set_state(intent_id, outcome)
        if outcome == "done":
            self._last_fact_id = fact_id
            self._last_intent_id = intent_id
            self._record_assets(command)

    def conclude_exchange(self, exchange: Exchange) -> None:
        """Record a request/response exchange as an observed fact ANCHORED to the endpoint it
        reached (ADR-0018, Tier 2). Unlike a shell probe, a recorded exchange attests contact,
        so the produced fact is anchored to the endpoint asset (coverage counts it 'reached')."""
        intent_id = self._pending_intent
        self._pending_intent = None
        if intent_id is None:
            return
        evidence = _one_line(
            f"{exchange.method} {exchange.url} -> {exchange.status} {exchange.reason}"
        )
        fact_id = self._store.record_fact(
            self._task_id,
            confidence=Confidence.OBSERVED,
            evidence=evidence,
            produced_by=intent_id,
        )
        self._store.set_state(intent_id, "done")
        self._last_fact_id = fact_id
        self._last_intent_id = intent_id
        for reg in extract_from_url(exchange.url, exchange.method, str(exchange.status)) or []:
            asset_id = self._safe(
                self._store.upsert_asset, reg.asset_type, reg.attrs, self._task_id
            )
            if asset_id is not None and reg.asset_type is AssetType.ENDPOINT:
                self._safe(self._store.add_anchor, fact_id, asset_id)

    def record_probe(self, command: str, observation: str) -> None:
        """Authorize then conclude in one call (tests / any non-split caller)."""
        if self.authorize_probe(command):
            self.conclude_probe(command, observation)

    @staticmethod
    def _safe(fn: Callable[..., Any], *args: Any) -> Any:
        """Call ``fn``; on ANY error return ``None`` (ADR-0016 / DP3). The asset layer is
        best-effort working memory — a failure here must never break a run or lose a fact."""
        try:
            return fn(*args)
        except Exception:
            return None

    def _record_assets(self, command: str) -> None:
        # Shell output can report arbitrary text. Register URL references, but leave
        # them unanchored because the runner does not attest which endpoints it reached.
        registrations = self._safe(extract_assets, command, self._target_base_url)
        for reg in registrations or []:
            self._safe(self._store.upsert_asset, reg.asset_type, reg.attrs, self._task_id)

    def record_finding(self, finding: Finding, target: Target) -> None:
        node_id = self._store.record_finding(
            finding,
            target,
            self._task_id,
            confirm_fn=lambda f, t, **k: finding.verdict,  # reuse the loop's verdict; no re-replay
        )
        if self._last_intent_id is not None:
            self._store.add_edge(EdgeRelation.YIELDS, self._last_intent_id, node_id)
        # Tier 3 (ADR-0018): a CONFIRMED finding anchors the endpoint whose effect was verified.
        if finding.verdict is Verdict.CONFIRMED and finding.poc and finding.poc.replay:
            plan = finding.poc.replay
            base = (plan.base_url or target.base_url).rstrip("/")
            url = base + plan.assertion.object_path
            for reg in extract_from_url(url, "GET") or []:
                asset_id = self._safe(
                    self._store.upsert_asset, reg.asset_type, reg.attrs, self._task_id
                )
                if asset_id is None or reg.asset_type is not AssetType.ENDPOINT:
                    continue
                # The confirmer made real exchanges with this endpoint, so record a reached fact
                # (Tier 2) AND anchor the confirmed finding (Tier 3) — keeping reached ⊇ verified.
                fact_id = self._record_reached_fact(url)
                if fact_id is not None:
                    self._safe(self._store.add_anchor, fact_id, asset_id)
                self._safe(self._store.add_anchor, node_id, asset_id)

    def _record_reached_fact(self, url: str) -> int | None:
        """Record an observed fact for an endpoint the confirmer reached (returns None on error)."""
        try:
            return self._store.record_fact(
                self._task_id,
                confidence=Confidence.OBSERVED,
                evidence=_one_line(f"confirmer verified cross-identity access at {url}"),
            )
        except Exception:
            return None


def _build_tools(
    red_target: Target,
    identities: list[ReplayIdentity],
    runner: GuardedRunner,
    confirmer: Callable[[Finding, Target], Verdict],
    collector: list[Finding],
    recorder: list[Step] | None = None,
    graph: _GraphRecorder | None = None,
    evidence: EvidenceStore | None = None,
) -> list[Any]:
    def _obs(text: str) -> str:
        if recorder:
            recorder[-1].observation = text  # fill the step the model just opened
        return text

    @function_tool
    def run_command(command: str, target: str) -> str:
        """Run a shell command (e.g. curl) against the authorized target and observe it."""
        # Authorization (grounding) precedes dispatch (ADR-0015 / G2). Scope is a separate,
        # unchanged gate inside _run_command_body (GuardedRunner).
        if graph is not None and not graph.authorize_probe(command):
            return _obs(
                "[graph] this probe is not grounded in a verified fact; it was NOT executed. "
                "Observe or confirm a fact that justifies it first, then retry."
            )
        out = _run_command_body(runner, command, target)
        if graph is not None:
            graph.conclude_probe(command, out)
        return _obs(out)

    @function_tool
    def http_request(method: str, url: str, identity: str = "") -> str:
        """Probe an endpoint with a REAL, scope-checked HTTP request as a known identity.

        Use THIS (not curl) to actually reach an endpoint: the request/response exchange is
        recorded as evidence that the endpoint was reached. ``identity`` is an EXACT provisioned
        label such as 'alice' or 'bob' — its credential is attached for you, so never type a
        token; leave it empty for an anonymous request. An unknown label is refused before any
        request is sent (never silently sent anonymous). Returns the status and a bounded body.
        """
        # Resolve identity BEFORE dispatch (ADR-0020 DP3). Empty = anonymous; a non-empty label
        # must match an exact provisioned identity, else the probe is refused with the known set
        # rather than quietly falling through to an anonymous request.
        ident: ReplayIdentity | None = None
        if identity:
            ident = resolve_identity(identity, identities, strict=True)
            if ident is None:
                known = ", ".join(i.label for i in identities) or "(none provisioned)"
                return _obs(
                    f"REFUSED (unknown identity {identity!r}): use an exact provisioned label, "
                    f"or leave it empty for an anonymous request. Provisioned: {known}."
                )
        who = ident.label if ident is not None else "anon"
        label = f"{method.upper()} {url} as {who}"
        if graph is not None and not graph.authorize_probe(label):
            return _obs(
                "[graph] this probe is not grounded in a verified fact; it was NOT executed."
            )
        try:
            exchange = http_exchange(method, url, ident)
        except ScopeError as exc:
            out = f"REFUSED (out of scope): {exc}"
            if graph is not None:
                graph.conclude_probe(label, out)  # Tier-1 refusal path; anchors nothing
            return _obs(out)
        except ValueError as exc:  # a forbidden (write) method — RoE §4
            out = f"REFUSED: {exc}"
            if graph is not None:
                graph.conclude_probe(label, out)
            return _obs(out)
        if graph is not None:
            graph.conclude_exchange(exchange)
        # Keep the FULL parsed body (run-local) keyed by (path, identity) so a later submission's
        # selector resolves against the real response, not the model's truncated view (DP6).
        if evidence is not None:
            evidence.record(
                request_path(url),
                ident.label if ident is not None else None,
                exchange.status,
                exchange.parsed,
            )
        # Redact before the model/trace see it: a server may echo an Authorization header.
        return _obs(redact_graph_text(exchange.summary()))

    @function_tool
    def emit_finding(
        title: str,
        reproduction_vector: str,
        object_path: str,
        attacker: str,
        victim: str,
        compare_pointer: str,
        observed_side_effect: str,
        vuln_class: str = "idor",
    ) -> str:
        """Emit a structured, replayable proof once you can prove it; the system re-runs it.

        ``object_path`` is the target-relative REQUEST path (e.g. '/api/documents/2').
        ``attacker``/``victim`` are EXACT provisioned labels. ``compare_pointer`` is a SELECTOR
        into the response body that picks the victim's owner value (e.g. '/document/owner_id') —
        NOT a request path. A malformed submission is returned with a precise reason to fix and
        retry; it is not counted as a finding.
        """
        result = _emit_finding_body(
            red_target,
            identities,
            confirmer,
            collector,
            title=title,
            reproduction_vector=reproduction_vector,
            observed_side_effect=observed_side_effect,
            object_path=object_path,
            attacker=attacker,
            victim=victim,
            vuln_class=vuln_class,
            compare_pointer=compare_pointer,
            evidence=evidence,
        )
        # Only record a finding in the graph when preflight passed (a held submission makes none).
        if graph is not None and collector and not result.startswith("held="):
            graph.record_finding(collector[-1], red_target)
        return _obs(result)

    return [run_command, http_request, emit_finding]


# --- Message-content helpers -------------------------------------------------


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                parts.append(c.get("text") or c.get("content") or "")
            else:
                parts.append(getattr(c, "text", "") or "")
        return "".join(parts)
    return _as_text(content)


# --- The engine --------------------------------------------------------------


class SdkReActEngine:
    """A ``RedEngine`` whose loop is the OpenAI Agents SDK ``Runner`` (ADR-0014)."""

    def __init__(
        self,
        client: ModelClient,
        runner: GuardedRunner | None = None,
        *,
        identities: list[ReplayIdentity] | None = None,
        confirmer: Callable[[Finding, Target], Verdict] = confirm,
        trace_path: str | Path | None = None,
        graph_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.runner = runner or GuardedRunner()
        self.identities = identities or []
        self.confirmer = confirmer
        self.trace_path = Path(trace_path) if trace_path else None
        # The run's knowledge graph (ADR-0015 / G3). ":memory:" (default) keeps it for the
        # run only; a filesystem path persists it so the graph can be inspected after a run.
        self.graph_path = str(graph_path) if graph_path else ":memory:"

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        trace = AttackTrace(target=target, objective=objective)
        collector: list[Finding] = []
        recorder: list[Step] = []  # live trajectory, survives MaxTurnsExceeded
        classes = ", ".join(c.value for c in objective.vuln_classes) or "access-control"

        # Open the run's knowledge graph and seed it: the goal, and an `origin` fact (the
        # protected seed that grounds the first probe, ADR-0015 / G2). The graph is working
        # memory; it never gates execution (scope stays with the GuardedRunner).
        store = Store(self.graph_path)
        task_id = uuid.uuid4().hex
        try:
            store.add_node(
                task_id,
                NodeKind.GOAL,
                state="open",
                label=f"Find and prove a {classes} vulnerability on {target.base_url}",
            )
            origin_label = f"Authorized target {target.base_url} (host {target.host})."
            if objective.briefing:
                origin_label += f" Briefing: {objective.briefing}"
            # Redact credentials from the briefing before it lands in the graph (QA finding #7).
            origin_fact = store.add_node(
                task_id,
                NodeKind.FACT,
                state="origin",
                label=_one_line(origin_label),
            )
            graph_rec = _GraphRecorder(store, task_id, origin_fact, target.base_url)
            evidence = EvidenceStore()  # run-local; full parsed bodies for preflight/audit

            tools = _build_tools(
                target,
                self.identities,
                self.runner,
                self.confirmer,
                collector,
                recorder,
                graph=graph_rec,
                evidence=evidence,
            )
            our_model = LiteLlmSdkModel(
                self.client, recorder=recorder, store=store, task_id=task_id
            )
            agent = Agent(
                name="ARES-Red",
                instructions=build_prompt(target, objective),
                tools=tools,
                model=our_model,
            )
            user = f"Find and prove a {classes} vulnerability on {target.base_url}."
            if objective.briefing:
                user += f"\n\nBriefing:\n{objective.briefing}"
            try:
                Runner.run_sync(
                    agent,
                    user,
                    max_turns=objective.max_steps,
                    run_config=RunConfig(
                        model_provider=_OurModelProvider(our_model),  # no OpenAI provider built
                        tracing_disabled=True,  # no telemetry egress
                    ),
                )
            except MaxTurnsExceeded:
                pass  # budget exhausted; the recorder still holds the partial trajectory
        finally:
            store.close()

        trace.steps = recorder
        trace.findings = collector
        if self.trace_path:
            self.trace_path.write_text(
                "".join(
                    json.dumps(
                        {
                            "index": s.index,
                            "thought": s.thought,
                            "action": s.action,
                            "observation": s.observation,
                        }
                    )
                    + "\n"
                    for s in trace.steps
                ),
                encoding="utf-8",
            )
        return trace
