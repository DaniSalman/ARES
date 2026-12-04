"""Dated price pins (configs/prices.yaml): superseded pins stay, new runs move.

The dev screen was charged under ``pinned:deepseek/deepseek-chat@2026-11-24``; the
provider reports ``deepseek-flash`` answering, so new runs of the unchanged
requested name are priced at the ``deepseek-flash`` pin, whose top-level (peak)
rates back the spend cap, with off-peak rates kept for reporting.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ares.eval.blue.prices import (
    PRICES_FILE,
    PriceError,
    is_peak,
    load_pins,
    price_for_source,
    resolve_price,
)
from ares.eval.blue.protocol import RunRecord, read_jsonl

REPO = Path(__file__).resolve().parents[3]
SCREEN = REPO / "results" / "blue" / "dev-screen"
OLD = "pinned:deepseek/deepseek-chat@2026-11-24"
NEW = "pinned:deepseek-flash@2026-11-26"


def test_the_old_pin_is_intact() -> None:
    pin = load_pins()["deepseek/deepseek-chat"]
    assert pin.label == OLD and pin.offpeak is None
    assert (pin.table.input_per_mtok, pin.table.cached_per_mtok,
            pin.table.output_per_mtok) == (0.28, 0.028, 0.42)


def test_the_new_pin_has_peak_and_offpeak_rates() -> None:
    pin = load_pins()["deepseek-flash"]
    assert pin.label == NEW and pin.offpeak is not None
    assert (pin.table.input_per_mtok, pin.table.cached_per_mtok,
            pin.table.output_per_mtok) == (0.30, 0.006, 1.20)
    assert (pin.offpeak.input_per_mtok, pin.offpeak.cached_per_mtok,
            pin.offpeak.output_per_mtok) == (0.15, 0.003, 0.60)


@pytest.mark.parametrize("model", ["deepseek/deepseek-chat", "deepseek-chat", "deepseek-flash"])
def test_new_runs_use_the_new_pin_at_peak_rates(model: str) -> None:
    price = resolve_price(model)
    assert price.source == NEW
    assert price.worst_run(1_000_000) == pytest.approx(1.20)  # the cap reserves peak


def _screen_records() -> list[RunRecord]:
    return [r for f in sorted(SCREEN.glob("*/runs.jsonl")) for r in read_jsonl(f)]


def test_dev_screen_ledger_reconciles_under_its_original_pin() -> None:
    records = _screen_records()
    assert len(records) == 36 and {r.price_source for r in records} == {OLD}
    for r in records:  # every record re-prices exactly under the label it names
        assert price_for_source(r.price_source or "").cost(r.result.usage) == pytest.approx(
            r.cost_usd, abs=1e-12), r.run_id
    ledger = [json.loads(ln) for ln in (SCREEN / "spend-ledger.jsonl").read_text().splitlines()]
    assert {e["price_source"] for e in ledger} == {OLD}
    by_run = {e["run_id"]: e["cost_usd"] for e in ledger}
    assert by_run == pytest.approx({r.run_id: r.cost_usd for r in records})
    assert sum(by_run.values()) == pytest.approx(0.227025512)


def test_the_screen_would_cost_more_under_the_new_peak_pin() -> None:
    usage = [r.result.usage for r in _screen_records()]
    old = sum(price_for_source(OLD).cost(u) for u in usage)
    new = resolve_price("deepseek/deepseek-chat")
    assert new.offpeak_cost is not None
    assert sum(new.cost(u) for u in usage) > sum(new.offpeak_cost(u) for u in usage)
    assert old == pytest.approx(0.227025512)


def test_unknown_source_label_is_refused() -> None:
    with pytest.raises(PriceError, match="no pin"):
        price_for_source("pinned:nope@2020-01-01")


@pytest.mark.parametrize(("when", "peak"), [
    (datetime(2026, 11, 26, 2, 30, tzinfo=UTC), True),    # Thursday, 01-04
    (datetime(2026, 11, 26, 4, 0, tzinfo=UTC), False),    # end is exclusive
    (datetime(2026, 11, 26, 9, 59, tzinfo=UTC), True),    # 06-10
    (datetime(2026, 11, 26, 12, 0, tzinfo=UTC), False),
    (datetime(2026, 11, 28, 2, 30, tzinfo=UTC), False),   # Saturday
    (datetime(2026, 11, 26, 4, 30, tzinfo=timezone(timedelta(hours=2))), True),  # 02:30 UTC
])
def test_peak_windows(when: datetime, peak: bool) -> None:
    assert is_peak(when, load_pins()["deepseek-flash"]) is peak


BAD = {
    "offpeak dearer": ("m:\n    input_per_mtok: 1\n    output_per_mtok: 1\n"
                       "    offpeak: {input_per_mtok: 2, output_per_mtok: 1}\n"
                       "    peak_utc: ['01:00-02:00']\n", "exceeds the peak"),
    "offpeak without windows": ("m:\n    input_per_mtok: 1\n    output_per_mtok: 1\n"
                                "    offpeak: {input_per_mtok: 1, output_per_mtok: 1}\n",
                                "need peak_utc"),
    "bad window": ("m:\n    input_per_mtok: 1\n    output_per_mtok: 1\n"
                   "    offpeak: {input_per_mtok: 1, output_per_mtok: 1}\n"
                   "    peak_utc: ['10:00-09:00']\n", "same-day"),
    "negative": ("m:\n    input_per_mtok: -1\n    output_per_mtok: 1\n", "negative"),
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_invalid_pins_are_refused(name: str, tmp_path: Path) -> None:
    body, match = BAD[name]
    path = tmp_path / "prices.yaml"
    path.write_text("models:\n  " + body, encoding="utf-8")
    with pytest.raises(PriceError, match=match):
        load_pins(path)


def test_current_route_to_an_unknown_pin_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "prices.yaml"
    path.write_text("models:\n  a:\n    input_per_mtok: 1\n    output_per_mtok: 1\n"
                    "current:\n  x: b\n", encoding="utf-8")
    with pytest.raises(PriceError, match="current x -> unknown model b"):
        resolve_price("x", None, path)


def test_file_comment_says_to_run_offpeak() -> None:
    assert "Run the evaluation OFF-PEAK" in PRICES_FILE.read_text(encoding="utf-8")

