"""The limit kind of a run, derived from usage against the study budget (design §7, task 4.1/4.2).

One pure function, used by the v2 arms (for the ``limit_stop: <kind>`` note) and by the
evaluator-side recorder (for the sidecar), identically for every arm. A run ended on a limit
when it did not submit and a dimension is at or over its limit (``calls``, ``tokens``,
``time``, ``cost``), or when the arm itself flagged a budget stop (then the dimension nearest
its limit is named: the loop can stop just before a token cap because the next prompt would
not fit). Ties are broken in the order ``calls``, ``tokens``, ``time``, ``cost``.

It does not use ``retest``, an oracle or case information.
"""

from __future__ import annotations

from ares.eval.blue.protocol import Budget, Usage

LIMIT_KINDS: tuple[str, ...] = ("time", "calls", "tokens", "cost")
_TIE_ORDER = ("calls", "tokens", "time", "cost")


def limit_fractions(usage: Usage, budget: Budget, *, cost_usd: float | None = None,
                    max_cost_usd: float | None = None) -> dict[str, float]:
    """Usage over limit, per dimension (``cost`` only when both cost figures are given)."""
    out = {
        "calls": usage.tool_calls / budget.max_tool_calls,
        "tokens": (usage.tokens_in + usage.tokens_out) / budget.max_tokens,
        "time": usage.wall_s / budget.max_wall_s,
    }
    if cost_usd is not None and max_cost_usd:
        out["cost"] = cost_usd / max_cost_usd
    return out


def _nearest(fractions: dict[str, float], among: list[str]) -> str:
    return max(among, key=lambda k: (fractions[k], -_TIE_ORDER.index(k)))


def derive_limit_kind(
    usage: Usage, budget: Budget, *, submitted: bool, flagged: bool = False,
    cost_usd: float | None = None, max_cost_usd: float | None = None,
    cost_ceiling_hit: bool = False,
) -> str | None:
    """``time`` / ``calls`` / ``tokens`` / ``cost`` for a run ended by a limit, else None.

    ``submitted``: the run ended through ``submit`` (never a limit stop). ``flagged``: the
    arm's own ``budget_exhausted``. ``cost_ceiling_hit``: the evaluator's cost watch refused
    a model call.
    """
    if submitted:
        return None
    fractions = limit_fractions(usage, budget, cost_usd=cost_usd, max_cost_usd=max_cost_usd)
    reached = [k for k, f in fractions.items() if f >= 1.0]
    if cost_ceiling_hit and "cost" not in reached:
        fractions["cost"] = max(fractions.get("cost", 0.0), 1.0)
        reached.append("cost")
    if reached:
        return _nearest(fractions, reached)
    if flagged:
        return _nearest(fractions, list(fractions))
    return None


def overshoot_s(usage: Usage, budget: Budget) -> float:
    """Wall seconds past the limit (a call in flight may overshoot); 0 when within it."""
    return max(0.0, usage.wall_s - budget.max_wall_s)
