"""Journal-driven console views for the operator UI (handoff R08, §15.1).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

Ibrahim's console consumes a fixed event contract (``ares.app.events``). R08 does
not invent a second source of truth: it **projects the committed journal** into
those same events. The journal is the one state writer; this is a derived view.
On reconnect/restart the same journal replays the same events, so campaign
history is never lost and never re-fabricated (§15.1).

The projection's job is to keep the distinctions §15.1 insists on visible, and
never to dress a weaker claim as a stronger one:

* **reported** (a native ARTEX finding) vs **review-accepted** (the planner read
  it) vs **executed / independently confirmed** (nothing here ever is — review
  acceptance is not confirmation);
* **native ARTEX verdict** vs **ARES confirmation**;
* **Blue diff produced** vs **planner-reviewed** vs **candidate built/challenged**
  vs **review-selected working source** vs **verified repair** (the last never
  reached in the review-first profile).

Every note this module emits states the weaker truth explicitly; it never maps a
``review_selected`` event to a "verified"/"fixed"/"secure" label, and it does not
turn a native "fixed" verdict into an ARES confirmation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ares.app import events

if TYPE_CHECKING:
    from ares.app.events import Event
    from ares.game.journal import Journal

# Phrases reused so the weaker claim is stated the same way everywhere.
_NOT_VERIFIED = "review_accepted; NOT independently verified"
_NATIVE_NOT_PROOF = "native ARTEX verdict — not an ARES confirmation"
_SELECTED_NOTE = "review-selected working source — NOT a verified or secure repair"


def _finding_id(entry: object, default: str = "campaign") -> str:
    payload = getattr(entry, "payload", {}) or {}
    for key in ("finding_id", "candidate_id", "record_id", "task_id"):
        value = payload.get(key)
        if value is not None:
            return str(value)
    return default


def project_events(journal: Journal, *, artex_base_url: str | None = None) -> list[Event]:
    """Project the committed journal into operator-console events (§15.1).

    Deterministic and *prefix-stable*: each journal entry maps to a fixed set of
    events (a RESULT's action is resolved from an intent that always precedes it),
    so projecting a longer journal only appends. That lets the live bridge
    broadcast new events as a delta, and a reconnecting client is restored to
    journal-backed state by replaying the whole projection.

    ``artex_base_url`` turns a created assessment into a link to ARTEX's own task
    view (graph/workers/detailed investigation), which the demo keeps alongside
    the ARES console rather than rebuilding (§15.3).
    """
    out: list[Event] = []
    # A RESULT entry carries no action of its own — it names the intent it settles.
    # Resolve that intent's action so result branches (build ok/failed) can fire.
    intent_action = {
        e.entry_id: (e.action or "") for e in journal.entries if e.kind.value == "intent"
    }
    for entry in journal.entries:
        action = entry.action or (intent_action.get(entry.settles or "", ""))
        payload = entry.payload or {}
        fid = _finding_id(entry)

        if action == "artex_create_task" and entry.kind.value == "intent":
            out.append(events.handoff(
                "orchestrator", "red", "assessment",
                directive="Start the scoped Red assessment",
            ))
            out.append(events.agent_status(
                "orchestrator", "waiting", activity="Waiting for Red assessment",
            ))
            out.append(events.agent_status("red", "thinking", activity="ARTEX assessment running"))
        elif action == "artex_create_task" and entry.kind.value == "result":
            task_id = payload.get("task_id")
            if task_id:
                where = (
                    f"{artex_base_url.rstrip('/')}/tasks/{task_id}"
                    if artex_base_url else f"task {task_id}"
                )
                out.append(events.log(
                    "info",
                    f"ARTEX assessment created: {where} "
                    "(open ARTEX's native view for the graph, workers and traffic).",
                    agent="red",
                ))
        elif action == "cai_run":
            # The sandboxed CaiRedEngine runs one-shot: the intent commits before the
            # (long) run, so the Red card shows "thinking" live; the result settles it.
            if entry.kind.value == "intent":
                out.append(events.handoff(
                    "orchestrator", "red", "discovery",
                    directive="Start the scoped Red assessment",
                ))
                out.append(events.agent_status(
                    "orchestrator", "waiting", activity="Waiting for Red discovery",
                ))
                out.append(events.agent_status(
                    "red", "thinking",
                    activity="CAI redteam discovery running "
                             f"({payload.get('target_host', 'target')}, sandboxed/DeepSeek)",
                ))
                out.append(events.log(
                    "info",
                    "CAI Red assessment started in the hardened sandbox; this phase runs to "
                    "completion before findings import (no intermediate native stream).",
                    agent="red",
                ))
            else:
                err = payload.get("error")
                if err:
                    out.append(events.agent_status("red", "done", activity="CAI run failed"))
                    out.append(events.log("error", f"CAI Red run failed: {err}", agent="red"))
                else:
                    n = payload.get("findings", 0)
                    out.append(events.agent_status(
                        "red", "done",
                        activity=f"CAI discovery complete: {n} native finding(s)"))
                    out.append(events.log(
                        "info",
                        f"CAI Red discovery complete: {n} native finding(s) over "
                        f"{payload.get('steps', 0)} step(s) — native claim only, not ARES proof.",
                        agent="red",
                    ))
        elif action == "cai_activity":
            out.append(events.log(
                "info",
                f"CAI trajectory captured ({payload.get('steps', 0)} step(s)) and persisted "
                "as evidence.",
                agent="red",
            ))
        elif action == "finding_detail":
            # A real imported finding, so the console's Finding card / graph populate
            # on a live run (not just the mock). Native claim only — the verdict stays
            # needs_validation; the loop never shows "confirmed" without executed proof.
            vc = str(payload.get("vuln_class") or "other").lower()
            out.append({
                "type": "finding",
                "id": str(payload.get("id") or "?"),
                "title": str(payload.get("title") or "finding"),
                "vuln_class": vc if vc in ("ssrf", "idor", "sqli", "other") else "other",
                "target": str(payload.get("target") or ""),
                "component": payload.get("component"),
                "severity": str(payload.get("severity") or "medium"),
                "verdict": "needs_validation",
            })
        elif action == "artex_runtime_config":
            out.append(events.log(
                "info",
                f"ARTEX runtime config observed (capture_ready={payload.get('capture_ready')}, "
                f"variant={payload.get('variant')}); native capture is not ARES proof.",
                agent="red",
            ))
        elif action == "planner_review":
            decision = str(payload.get("decision", "?"))
            accepted = bool(payload.get("accepted"))
            subject = str(payload.get("subject", "finding"))
            note = f"planner review: {decision} ({_NOT_VERIFIED})" if accepted \
                else f"planner review: {decision}"
            if subject == "blue_candidate":
                out.append(events.loop_state(fid, "patch", note=note))
                candidate_id = str(payload.get("candidate_id", ""))
                if candidate_id:
                    out.append(events.candidate(candidate_id, fid, "reviewed"))
            else:
                out.append(events.loop_state(fid, "exploit", note=note))
            out.append(events.agent_status(
                "orchestrator", "done", activity=f"{decision} for {fid}",
            ))
        elif action == "clarification_pending":
            out.append(events.agent_status(
                "red", "waiting",
                activity=f"clarification sent for {fid}; 202 ack is not an answer",
            ))
        elif action == "clarification_round":
            out.append(events.log(
                "info",
                f"clarification round {payload.get('round')} for {fid}: "
                f"turn_complete={payload.get('turn_complete')}, "
                f"{payload.get('new_evidence', 0)} new evidence artifact(s)",
                agent="red",
            ))
        elif action == "finding_outcome":
            decision = str(payload.get("decision", "?"))
            accepted = bool(payload.get("accepted"))
            note = f"finding {decision}" + (f" ({_NOT_VERIFIED})" if accepted else "")
            out.append(events.loop_state(fid, "exploit", note=note))
        elif action == "blue_remediate":
            # An intent (action set) means a Blue repair was launched this round.
            if entry.kind.value == "intent":
                out.append(events.handoff(
                    "orchestrator", "blue", "repair",
                    directive=f"repair finding {fid} on the current accepted source",
                ))
                out.append(events.agent_status(
                    "orchestrator", "waiting", activity=f"Waiting for Blue repair on {fid}",
                ))
                out.append(events.loop_state(fid, "patch", note="Blue diff requested"))
                out.append(events.agent_status(
                    "blue", "thinking", activity=f"Building a repair for {fid}",
                ))
            else:
                out.append(events.agent_status(
                    "blue", "done", activity=f"Repair attempt finished for {fid}",
                ))
        elif action == "blue_candidate":
            out.append(events.candidate(
                str(payload.get("candidate_id", "")), fid, "generated",
                source_commit=str(payload.get("parent_commit", "")),
            ))
        elif action == "candidate_build":
            if entry.kind.value == "result":
                ok = bool(payload.get("ok"))
                out.append(events.candidate(
                    str(payload.get("candidate_id", "")), fid,
                    "built" if ok else "build_failed",
                ))
                out.append(events.loop_state(
                    fid, "patch",
                    note=f"candidate build {'ok' if ok else 'FAILED'} "
                         f"(deployment {payload.get('deployment_id')})",
                ))
        elif action == "candidate_challenge":
            out.append(events.candidate(
                str(payload.get("candidate_id", "")), fid, "challenged",
            ))
            out.append(events.loop_state(
                fid, "retest",
                note=f"candidate-bound ARTEX challenge: {payload.get('findings', 0)} finding(s), "
                     f"turn_complete={payload.get('turn_complete')} — {_NATIVE_NOT_PROOF}",
            ))
        elif action == "review_selected":
            out.append(events.candidate(
                str(payload.get("candidate_id", "")), fid, "review_selected",
                selected_commit=str(payload.get("accepted_commit", "")),
            ))
            out.append(events.loop_state(fid, "closed", note=_SELECTED_NOTE))
            out.append(events.handoff(
                "blue", "orchestrator", "review-selected",
                directive=f"{fid} selected as working source @ "
                          f"{payload.get('accepted_commit')}; verification "
                          f"{payload.get('verification_status')}",
            ))
        elif action == "challenge_outcome":
            out.append(events.loop_state(
                fid, "closed",
                note=f"not selected: {payload.get('stage')} ({payload.get('decision')})",
            ))
        elif action == "blue_budget_overshoot":
            out.append(events.log(
                "warn", f"Blue overshot its reservation on {fid}; recorded", agent="blue",
            ))
    return out


def usage_event(
    spend: dict[str, str],
    *,
    cost_usd: float = 0.0,
    elapsed_s: int = 0,
    steps: int = 0,
) -> Event:
    """A ``usage`` event from a resource→amount spend map (token/dollar kept apart, §14.1).

    Only ``*_tokens`` resources feed the token counters; other resources (builds,
    challenges, clarifications) are counted as steps, never silently billed as
    tokens or dollars.
    """
    tokens = 0
    other_steps = steps
    for resource, amount in spend.items():
        try:
            value = int(float(amount))
        except (TypeError, ValueError):
            continue
        if resource.endswith("tokens"):
            tokens += value
        else:
            other_steps += value
    return events.usage(tokens, 0, cost_usd, elapsed_s, other_steps)
