"""Model prices for cost accounting and the spend cap (M2-fix: pinned prices).

Resolution order for a run's model (the source is recorded on every run record):

1. ``RunConfig.price``: an explicit table (source ``config``);
2. ``configs/prices.yaml``: the pinned table (source ``pinned:<model>@<retrieved>``);
3. litellm's offline price map (source ``litellm``), a fallback only;
4. otherwise the model is ``unpriced``: cost 0, and a spend cap is refused (QA3-9).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.metrics import PriceTable, cost_of
from ares.eval.blue.protocol import Usage

PRICES_FILE = REPO_ROOT / "configs" / "prices.yaml"
UNPRICED = "unpriced"


class PriceError(ValueError):
    """The price file is invalid."""


@dataclass(frozen=True)
class ResolvedPrice:
    source: str
    cost: Callable[[Usage], float]

    @property
    def priced(self) -> bool:
        return self.source != UNPRICED

    def worst_run(self, max_tokens: int) -> float:
        """The whole token budget billed at the dearer of the input and output rates."""
        return max(self.cost(Usage(tokens_in=max_tokens)), self.cost(Usage(tokens_out=max_tokens)))


def load_pinned(path: Path = PRICES_FILE) -> dict[str, tuple[PriceTable, str]]:
    """``model -> (table, source label)`` from the pinned price file (aliases included)."""
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out: dict[str, tuple[PriceTable, str]] = {}
        for model, row in (data.get("models") or {}).items():
            table = PriceTable(input_per_mtok=float(row["input_per_mtok"]),
                               output_per_mtok=float(row["output_per_mtok"]),
                               cached_per_mtok=float(row.get("cached_per_mtok", 0.0)))
            out[str(model)] = (table, f"pinned:{model}@{row.get('retrieved', '?')}")
        for alias, target in (data.get("aliases") or {}).items():
            if str(target) not in out:
                raise PriceError(f"{path}: alias {alias} -> unknown model {target}")
            out[str(alias)] = out[str(target)]
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise PriceError(f"invalid price file {path}: {exc}") from exc
    return out


def resolve_price(model: str, explicit: PriceTable | None = None,
                  path: Path | None = PRICES_FILE) -> ResolvedPrice:
    """How runs of ``model`` are priced (see the module docstring)."""
    if explicit is not None:
        return ResolvedPrice("config", lambda u: cost_of(u, explicit))
    if not model:
        return ResolvedPrice(UNPRICED, lambda _u: 0.0)
    pinned = load_pinned(path) if path is not None else {}
    if model in pinned:
        table, label = pinned[model]
        return ResolvedPrice(label, lambda u: cost_of(u, table))
    from ares.blue.llm_litellm import cost_usd

    if cost_usd(model, 1_000_000, 0) > 0 or cost_usd(model, 0, 1_000_000) > 0:
        return ResolvedPrice("litellm", lambda u: cost_usd(model, u.tokens_in, u.tokens_out,
                                                          u.tokens_cached))
    return ResolvedPrice(UNPRICED, lambda _u: 0.0)
