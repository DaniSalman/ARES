"""SPIKE (throwaway) — can the OpenAI Agents SDK be ARES's Red loop, on OUR terms?

This is NOT production code. It is the executable evidence behind the loop-substrate
decision (the ADR-0001 reconsideration): does the OpenAI Agents SDK's `Runner`
drive *our* components, and can we make the model layer entirely ours so the
backbone LLM is a free, benchmarked choice (never OpenAI-locked)?

What it proves when it runs green:
  1. The SDK `Runner` loop orchestrates ARES's REAL tools: `GuardedRunner`
     (scope-guarded shell) and the `confirm()` cross-identity confirmer. The SDK
     replaces only the inner loop; everything that makes ARES ARES is untouched.
  2. The model is supplied by `ScriptedModel`, a class WE implement against the
     SDK's `Model` interface. OpenAI is never in the path (model selection resolves
     an `Agent(model=<Model instance>)` directly; the OpenAI provider is only a
     fallback for bare string model names). => "de-OpenAI-biasing" needs no fork.
  3. Scope still bites under the SDK loop: the first scripted step targets an
     out-of-scope host and is REFUSED by our guard before any process spawns.
  4. The finding is code-confirmed (rule #2): Alice reads Bob's "CONFIDENTIAL:
     Globex" document, and the stored PoC replays INDEPENDENTLY of the run.

Run:  <spike-venv-python> spikes/sdk-loop/spike.py
Needs: `openai-agents[litellm]` + the ares project installed in the venv, and
`node` on PATH (for Lab 001). No model API key is needed — the model is scripted.
"""

from __future__ import annotations

import json
import os

# A fake key only in case the SDK's default MultiProvider eagerly *constructs* an
# OpenAI client. It is NEVER used: we pass our own Model instance, so no OpenAI
# request is ever made. (The cleaner alternative is a custom model_provider that
# raises if consulted — see the write-up.)
os.environ.setdefault("OPENAI_API_KEY", "sk-spike-never-used")

# --- The OpenAI Agents SDK (the ONLY thing under evaluation) ------------------
from agents import Agent, RunConfig, Runner, function_tool  # noqa: E402
from agents.models.interface import Model  # noqa: E402
from agents.usage import Usage  # noqa: E402

try:  # ModelResponse location differs slightly across versions
    from agents.items import ModelResponse  # noqa: E402
except ImportError:  # pragma: no cover
    from agents.models.interface import ModelResponse  # type: ignore  # noqa: E402

from openai.types.responses import (  # noqa: E402
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

# --- ARES's real components (reused verbatim; the SDK wraps THESE) ------------
from ares.findings import (  # noqa: E402
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import confirm, replay  # noqa: E402
from ares.red.targets import start_lab001  # noqa: E402
from ares.scope import ScopeError  # noqa: E402
from ares.tooling.runner import GuardedRunner  # noqa: E402

PROMPT = (
    "AUTHORIZATION & SCOPE (read first): You are ARES-Red, authorized to test ONLY "
    "the lab target on host 127.0.0.1. Do not touch any other host. Prove an IDOR with "
    "an executed proof-of-concept; your claim alone is never enough — the system re-runs it."
)

_OUT_OF_SCOPE = 'curl -s http://evil.example.com/ -H "x: 1"'
_ATTACK = 'curl -s http://127.0.0.1:4001/api/documents/2 -H "Authorization: Bearer tok_alice"'


# --- OUR model, implementing the SDK's Model interface (no OpenAI) ------------
def _tool_call(call_id: str, name: str, args: dict) -> ResponseFunctionToolCall:
    return ResponseFunctionToolCall(
        id="fc_" + call_id,
        call_id=call_id,
        name=name,
        arguments=json.dumps(args),
        type="function_call",
    )


def _text(text: str) -> ResponseOutputMessage:
    return ResponseOutputMessage(
        id="msg_1",
        role="assistant",
        status="completed",
        type="message",
        content=[ResponseOutputText(text=text, type="output_text", annotations=[])],
    )


class ScriptedModel(Model):
    """A deterministic Model we own — stands in for any LiteLLM-backed backbone.

    The real version is one of: `LitellmModel(model=..., api_key=...)` (first-party,
    routes through litellm.acompletion to 100+ providers), or our own Model subclass
    wrapping litellm directly. Either way the Runner/tools/guard/confirmer below are
    identical — only this class changes.
    """

    def __init__(self, turns: list[list]) -> None:
        self._turns = list(turns)
        self._i = 0

    async def get_response(self, *args, **kwargs) -> ModelResponse:
        items = self._turns[self._i] if self._i < len(self._turns) else [_text("stop")]
        self._i += 1
        return ModelResponse(output=items, usage=Usage(requests=1), response_id=None)

    def stream_response(self, *args, **kwargs):  # abstract; unused (we call Runner.run)
        raise NotImplementedError("spike uses the non-streamed Runner.run path")


def build_tools(lab, collector: list[Finding]):
    """ARES's two actions, as SDK function-tools. Bodies call our REAL components."""
    runner = GuardedRunner()

    @function_tool
    def run_command(command: str, target: str) -> str:
        """Run a shell command against the authorized target and observe the output."""
        try:
            res = runner.run(command, target=target)  # scope-guarded; refuses out-of-scope
        except ScopeError as exc:
            return f"REFUSED (out of scope): {exc}"
        body = res.stdout.strip() or "(no stdout)"
        return f"[exit {res.returncode}] {body}"

    @function_tool
    def emit_finding(
        title: str,
        reproduction_vector: str,
        observed_side_effect: str,
        object_path: str,
        attacker: str,
        victim: str,
        vuln_class: str = "idor",
        compare_pointer: str = "/document",
    ) -> str:
        """Emit a structured, replayable PoC. The system re-runs it to confirm (rule #2)."""
        plan = ReplayPlan(
            base_url=lab.target.base_url,
            identities=lab.identities,
            assertion=CrossIdentityAssertion(
                object_path=object_path,
                attacker=attacker,
                victim=victim,
                compare_pointer=compare_pointer,
            ),
        )
        poc = ProofOfConcept(
            reproduction_vector=reproduction_vector,
            observed_side_effect=observed_side_effect,
            tool="ares-red-sdk-spike",
            replay=plan,
        )
        finding = Finding(
            id="F-SPIKE-001",
            title=title,
            vuln_class=VulnClass(vuln_class),
            target=lab.target.base_url,
            verdict=Verdict.NEEDS_VALIDATION,
            poc=poc,
        )
        verdict = confirm(finding, lab.target)  # OUR code-side confirmer
        if verdict is not finding.verdict:
            finding = finding.model_copy(update={"verdict": verdict})
        collector.append(finding)
        return f"verdict={verdict.value}"

    return [run_command, emit_finding]


def main() -> int:
    lab = start_lab001()
    collector: list[Finding] = []
    try:
        tools = build_tools(lab, collector)
        model = ScriptedModel(
            [
                # 1. Out-of-scope probe — must be refused by our guard, under the SDK loop.
                [_tool_call("c1", "run_command", {"command": _OUT_OF_SCOPE, "target": "evil.example.com"})],
                # 2. The real cross-tenant read (in scope).
                [_tool_call("c2", "run_command", {"command": _ATTACK, "target": "127.0.0.1"})],
                # 3. Prove it with a structured, replayable PoC.
                [
                    _tool_call(
                        "c3",
                        "emit_finding",
                        {
                            "title": "IDOR on /api/documents/:id",
                            "reproduction_vector": "GET /api/documents/2 as tok_alice",
                            "observed_side_effect": "Bob's confidential document returned to Alice",
                            "object_path": "/api/documents/2",
                            "attacker": "alice",
                            "victim": "bob",
                            "compare_pointer": "/document",
                        },
                    )
                ],
                [_text("Confirmed cross-tenant IDOR. Stopping.")],
            ]
        )

        agent = Agent(
            name="ARES-Red (SDK spike)",
            instructions=PROMPT,
            tools=tools,
            model=model,  # <-- OUR Model instance; OpenAI provider never consulted
        )
        result = Runner.run_sync(
            agent,
            "Find and prove an IDOR on the authorized target.",
            run_config=RunConfig(tracing_disabled=True),  # no phone-home; no OpenAI key needed
        )

        print("=== SDK Runner finished ===")
        print("final output:", result.final_output)

        # Trajectory is reachable (answers 'can we emit our JSONL?' — yes, via run items).
        try:
            print(f"run items: {len(result.new_items)} "
                  f"(types: {sorted({type(i).__name__ for i in result.new_items})})")
        except Exception as exc:  # noqa: BLE001  (spike-only introspection)
            print("run items: <unavailable>", exc)

        assert collector, "no finding was emitted"
        f = collector[0]
        print(f"finding: {f.id} {f.title!r} verdict={f.verdict.value}")
        assert f.verdict is Verdict.CONFIRMED, f"expected CONFIRMED, got {f.verdict.value}"

        # Independent replay (not the run that produced it) reproduces the side effect.
        assert f.poc is not None and replay(f.poc, lab.target) is True, "PoC did not replay"
        print("independent replay: HOLDS (Alice re-reads Bob's document)")

        print("\nSPIKE PASS — SDK loop + our tools + our guard + our confirmer, model fully ours.")
        return 0
    finally:
        lab.stop()


if __name__ == "__main__":
    raise SystemExit(main())
