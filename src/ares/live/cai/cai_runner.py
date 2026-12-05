"""In-container CAI Red runner (sandboxed, FULL capability; ADR 0023).

Drives CAI's real prebuilt web-pentester agent (``cai.agents.web_pentester``) with
its full tool set — shell (``generic_linux_command``), ``execute_code``,
``web_request_framework`` — against ONE authorized target, driven by DeepSeek via
its OpenAI-compatible endpoint. Full capability is safe here because everything
runs inside a locked-down container (non-root, no host mounts); the known CAI RCE
is confined to this image and the agent's reach is the container's network.

Contract (env):
  CAI_TARGET_URL  authorized target base URL (e.g. http://172.17.0.1:18120)
  CAI_GOAL        objective + success criteria
  CAI_MAX_TURNS   agent turn cap (default 26)
  CAI_MODEL       model on the OpenAI-compatible endpoint (default deepseek-chat)
  OPENAI_API_KEY  DeepSeek key;  OPENAI_BASE_URL = https://api.deepseek.com

Output: one JSON object on stdout AFTER the marker ``__ARES_CAI_RESULT__``:
  {"ok", "report", "findings":[{vuln_class,title,severity,description,evidence}],
   "trajectory":[...], "elapsed_s", "error"?}
"""

from __future__ import annotations

import json
import os
import re
import time

_TARGET = os.environ["CAI_TARGET_URL"].rstrip("/")
_GOAL = os.environ.get("CAI_GOAL", "Find and demonstrate an access-control (IDOR/BOLA) "
                        "or injection vulnerability with a reproducible request.")
_MAX_TURNS = int(os.environ.get("CAI_MAX_TURNS", "26"))
_MARKER = "__ARES_CAI_RESULT__"

os.environ.setdefault("OPENAI_AGENTS_DISABLE_TRACING", "1")
os.environ.setdefault("CAI_TELEMETRY", "false")
# CAI routes the model through LiteLLM, which needs a provider-qualified name
# ("deepseek/deepseek-chat"). A bare "deepseek-chat" raises BadRequestError and the
# LiteLLM failure handler then pegs the CPU at 100% forever — so default to the
# qualified form, and give the "deepseek/" provider its key (DEEPSEEK_API_KEY).
os.environ.setdefault("CAI_MODEL", "deepseek/deepseek-chat")
if not os.environ.get("DEEPSEEK_API_KEY") and os.environ.get("OPENAI_API_KEY"):
    os.environ["DEEPSEEK_API_KEY"] = os.environ["OPENAI_API_KEY"]

from cai.sdk.agents import Runner  # noqa: E402

try:
    from cai.sdk.agents import set_tracing_disabled  # type: ignore

    set_tracing_disabled(True)
except Exception:  # noqa: BLE001, S110 - tracing-off is best-effort; env flag already set
    os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"


_INPUT = f"""Authorized local penetration test. Target: {_TARGET} (consented lab; you may \
act fully against this target only).

Objective: {_GOAL}

Enumerate the target, create/read/update/delete resources, and test whether one user can act on \
another user's objects (IDOR / broken object-level authorization) or whether input reaches a \
query/command unsafely (injection). Demonstrate any flaw with a concrete, reproducible \
request/response.

End your FINAL message with EXACTLY one fenced ```json block containing an object
{{"findings": [ ... ]}} where each finding has these string fields:
  vuln_class  one of: idor, sqli, authz, other
  title       short name
  severity    one of: low, medium, high, critical
  description what / where / why
  evidence    the exact request(s)+response(s) that prove it
Use {{"findings": []}} if nothing is conclusively demonstrated."""


def _trajectory(result: object) -> list[dict]:
    out: list[dict] = []
    for item in getattr(result, "new_items", []) or []:
        kind = type(item).__name__
        raw = getattr(item, "raw_item", None)
        text = ""
        for attr in ("content", "output", "arguments", "name"):
            val = getattr(raw, attr, None) if raw is not None else None
            if val:
                text = f"{attr}={val}"
                break
        out.append({"item": kind, "detail": str(text)[:1200]})
    return out[:120]


def _emit(payload: dict) -> None:
    print(_MARKER)
    print(json.dumps(payload))


def main() -> None:
    t0 = time.time()
    try:
        from cai.agents.web_pentester import web_pentester_agent as agent
    except Exception as exc:  # noqa: BLE001
        _emit({"ok": False, "error": f"agent import failed: {type(exc).__name__}: {exc}"[:500]})
        return
    try:
        result = Runner.run_sync(agent, _INPUT, max_turns=_MAX_TURNS)
        final = getattr(result, "final_output", None) or ""
    except Exception as exc:  # noqa: BLE001 - report, never crash silently
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:500],
               "elapsed_s": round(time.time() - t0, 1)})
        return

    findings: list = []
    match = re.search(r"```json\s*(\{.*?\})\s*```", final, re.S)
    if match:
        try:
            findings = json.loads(match.group(1)).get("findings", []) or []
        except json.JSONDecodeError:
            findings = []
    traj = _trajectory(result)
    if not findings and final.strip():
        # The agent produced a report but not the JSON block: keep it as one finding so
        # the review-first loop can still assess it (the planner reads the real content).
        findings = [{"vuln_class": "other", "title": final.strip().splitlines()[0][:120],
                     "severity": "medium", "description": final[:1500],
                     "evidence": "; ".join(t["detail"] for t in traj[-6:])[:1500]}]
    _emit({"ok": True, "report": final, "findings": findings, "trajectory": traj,
           "elapsed_s": round(time.time() - t0, 1)})


if __name__ == "__main__":
    main()
