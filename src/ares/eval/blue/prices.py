"""Model prices for cost accounting and the spend cap (M2-fix: pinned prices).

Resolution order for a run's model (the source is recorded on every run record):

1. ``RunConfig.price``: an explicit table (source ``config``);
2. ``configs/prices.yaml``: the pinned table (source ``pinned:<model>@<retrieved>``).
   The ``current`` map routes a requested model name to the pin new runs use (for
   example ``deepseek/deepseek-chat`` -> ``deepseek-flash``, the model the provider
   reports answering); otherwise the model's own entry or an alias is used;
3. litellm's offline price map (source ``litellm``), a fallback only;
4. otherwise the model is ``unpriced``: cost 0, and a spend cap is refused (QA3-9).

Superseded pins stay in the file, so a recorded run is re-priced by its recorded
``price_source`` label (:func:`price_for_source`), never by today's rates. A pin
may carry peak and off-peak rates: the top-level rates are the PEAK (dearest)
ones and are what run costs and the spend-cap reservation use, so the cap stays
conservative; ``offpeak`` rates and the ``peak_utc`` windows are kept for
reporting (:attr:`ResolvedPrice.offpeak_cost`, :func:`is_peak`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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
class PeakWindow:
    """A UTC window, ``start <= minute-of-day < end``, on the given ISO weekdays."""

    start_min: int
    end_min: int
    weekdays: frozenset[int] = frozenset({1, 2, 3, 4, 5})


@dataclass(frozen=True)
class Pin:
    """One dated price pin from ``configs/prices.yaml``."""

    model: str
    label: str  # pinned:<model>@<retrieved>
    table: PriceTable  # the peak (dearest) rates when the pin has a peak schedule
    offpeak: PriceTable | None = None
    peak_utc: tuple[PeakWindow, ...] = ()


@dataclass(frozen=True)
class ResolvedPrice:
    source: str
    cost: Callable[[Usage], float]
    offpeak_cost: Callable[[Usage], float] | None = None  # reporting only, never the cap

    @property
    def priced(self) -> bool:
        return self.source != UNPRICED

    def worst_run(self, max_tokens: int) -> float:
        """The whole token budget billed at the dearer of the input and output rates."""
        return max(self.cost(Usage(tokens_in=max_tokens)), self.cost(Usage(tokens_out=max_tokens)))


_WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
_DAYS = {"weekdays": frozenset({1, 2, 3, 4, 5}), "daily": frozenset(range(1, 8))}


def _table(row: dict[str, object]) -> PriceTable:
    def f(key: str, default: float | None = None) -> float:
        val = row.get(key, default)
        if val is None:
            raise KeyError(key)
        num = float(val)  # type: ignore[arg-type]
        if num < 0:
            raise ValueError(f"{key} is negative")
        return num

    return PriceTable(input_per_mtok=f("input_per_mtok"), output_per_mtok=f("output_per_mtok"),
                      cached_per_mtok=f("cached_per_mtok", 0.0))


def _windows(row: dict[str, object]) -> tuple[PeakWindow, ...]:
    raw = row.get("peak_utc") or []
    days = _DAYS[str(row.get("peak_days", "weekdays"))]
    out = []
    for w in raw:  # type: ignore[attr-defined]
        m = _WINDOW.match(str(w))
        if not m:
            raise ValueError(f"peak_utc window {w!r} is not HH:MM-HH:MM")
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if not (0 <= start < end <= 24 * 60 and m1 < 60 and m2 < 60):
            raise ValueError(f"peak_utc window {w!r} is not a same-day range")
        out.append(PeakWindow(start, end, days))
    return tuple(out)


def _offpeak_not_dearer(model: str, peak: PriceTable, off: PriceTable) -> None:
    for name in ("input_per_mtok", "cached_per_mtok", "output_per_mtok"):
        if getattr(off, name) > getattr(peak, name):
            raise ValueError(f"{model}: offpeak {name} exceeds the peak rate; the top-level "
                             "rates must be the dearest (they back the spend cap)")


def load_pins(path: Path = PRICES_FILE) -> dict[str, Pin]:
    """Every pin in the file (current and superseded), keyed by model."""
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        out: dict[str, Pin] = {}
        for model, row in (data.get("models") or {}).items():
            table = _table(row)
            off = _table(row["offpeak"]) if row.get("offpeak") else None
            windows = _windows(row)
            if off is not None:
                _offpeak_not_dearer(str(model), table, off)
                if not windows:
                    raise ValueError(f"{model}: offpeak rates need peak_utc windows")
            out[str(model)] = Pin(str(model), f"pinned:{model}@{row.get('retrieved', '?')}",
                                  table, off, windows)
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise PriceError(f"invalid price file {path}: {exc}") from exc
    return out


def _routes(path: Path, pins: dict[str, Pin]) -> dict[str, Pin]:
    """``requested name -> pin``: model entries, then ``aliases``, then ``current``."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise PriceError(f"invalid price file {path}: {exc}") from exc
    out = dict(pins)
    for section in ("aliases", "current"):
        for name, target in (data.get(section) or {}).items():
            if str(target) not in pins:
                raise PriceError(f"{path}: {section} {name} -> unknown model {target}")
            out[str(name)] = pins[str(target)]
    return out


def load_pinned(path: Path = PRICES_FILE) -> dict[str, tuple[PriceTable, str]]:
    """``requested model -> (table, source label)`` for new runs (aliases and the
    ``current`` routes applied)."""
    if not path.is_file():
        return {}
    return {name: (pin.table, pin.label) for name, pin in _routes(path, load_pins(path)).items()}


def price_for_source(label: str, path: Path = PRICES_FILE) -> ResolvedPrice:
    """Re-price a recorded run by its recorded ``price_source`` label (superseded pins
    included), so old ledgers reconcile under the rates they were charged at."""
    for pin in load_pins(path).values():
        if pin.label == label:
            return _resolved(pin)
    raise PriceError(f"no pin with label {label!r} in {path}")


def is_peak(when: datetime, pin: Pin) -> bool:
    """Whether ``when`` (aware, or naive UTC) falls in one of the pin's peak windows."""
    utc = when.astimezone(UTC) if when.tzinfo else when
    minute = utc.hour * 60 + utc.minute
    return any(utc.isoweekday() in w.weekdays and w.start_min <= minute < w.end_min
               for w in pin.peak_utc)


def _resolved(pin: Pin) -> ResolvedPrice:
    table, off = pin.table, pin.offpeak
    return ResolvedPrice(pin.label, lambda u: cost_of(u, table),
                         (lambda u: cost_of(u, off)) if off is not None else None)


# QA7-1: model names that cost nothing (local servers and the test fakes). Any other
# name without a price is refused by the CLI unless --allow-unpriced is given.
FREE_MODEL_PREFIXES = ("ollama/", "ollama_chat/", "fake/")


def normalize_model(model: str) -> str:
    """The lookup key for a model name: surrounding whitespace and case removed."""
    return model.strip().lower()


def is_free_model(model: str) -> bool:
    """No model at all, or a local/fake model that cannot bill (QA7-1 allowlist)."""
    key = normalize_model(model)
    return not key or key.startswith(FREE_MODEL_PREFIXES)


def dearest_pin(path: Path = PRICES_FILE) -> Pin:
    """The pin with the highest per-token rate: the estimate for an allowed unpriced
    model (QA7-1), so its spend-cap reservation is at least any known model's."""
    pins = load_pins(path)
    if not pins:
        raise PriceError(f"{path}: no pinned prices to estimate an unpriced model from")
    return max(pins.values(), key=lambda p: (max(p.table.input_per_mtok,
                                                 p.table.output_per_mtok), p.label))


def resolve_price(model: str, explicit: PriceTable | None = None,
                  path: Path | None = PRICES_FILE, *,
                  allow_unpriced: bool = False) -> ResolvedPrice:
    """How runs of ``model`` are priced (see the module docstring).

    With ``allow_unpriced`` (``--allow-unpriced``), a non-free model that would be
    ``unpriced`` is estimated at :func:`dearest_pin` (source ``estimated:<label>``),
    so a cap on it still binds.
    """
    if explicit is not None:
        return ResolvedPrice("config", lambda u: cost_of(u, explicit))
    key = normalize_model(model)
    if not key:
        return ResolvedPrice(UNPRICED, lambda _u: 0.0)
    routes = _routes(path, load_pins(path)) if path is not None and path.is_file() else {}
    routes = {normalize_model(k): v for k, v in routes.items()}
    if key in routes:
        return _resolved(routes[key])
    from ares.blue.llm_litellm import cost_usd

    if cost_usd(key, 1_000_000, 0) > 0 or cost_usd(key, 0, 1_000_000) > 0:
        return ResolvedPrice("litellm", lambda u: cost_usd(key, u.tokens_in, u.tokens_out,
                                                          u.tokens_cached))
    if allow_unpriced and not is_free_model(key) and path is not None and path.is_file():
        pin = dearest_pin(path)
        table = pin.table
        return ResolvedPrice(f"estimated:{pin.label}", lambda u: cost_of(u, table))
    return ResolvedPrice(UNPRICED, lambda _u: 0.0)
