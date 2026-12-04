"""The v2 study's run order (openspec add-blue-v2-budget-efficiency, design §2.5, task 6.4).

Wall-clock time is the binding limit and model-API latency drifts by the hour, so the study runs
INTERLEAVED: case, then exposure, then repetition, then arm, and inside each cell (one case, one
repetition) the arm order is a ROTATION of the pre-registered arm list by the cell index. No arm
then systematically runs in the slow or the fast period, and a spend stop between two cells
leaves every arm with the same cells.

One function (:func:`rotated`) is used both by the evaluator loop (``RunConfig.rotate_arms``)
and by the pre-registration tooling (:func:`run_order`, ``labs/blue/tools/v2_preflight.py``), so
the order that is registered is the order that runs. The rotation is a pure function of the arm
list and the cell index (no clock, no randomness): the first arm of cell ``i`` is
``arms[i % len(arms)]`` and the rest follow in list order, wrapping round.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass


def rotated[T](arms: Sequence[T], cell_index: int) -> list[T]:
    """``arms`` rotated left by ``cell_index`` (mod the length): cell 0 keeps the listed order."""
    if cell_index < 0:
        raise ValueError("a cell index is not negative")
    items = list(arms)
    if not items:
        return items
    k = cell_index % len(items)
    return items[k:] + items[:k]


@dataclass(frozen=True)
class Cell:
    """One (case, exposure, repetition) cell with the arm order it runs in."""

    index: int
    case_id: str
    exposure: str
    repetition: int
    arms: tuple[str, ...]


def run_order(cases: Iterable[str], arms: Sequence[str], *, repetitions: int,
              exposures: Sequence[str] = ("blind",)) -> list[Cell]:
    """Every cell in run order, with its rotated arm list.

    The nesting is the evaluator's (``ares.eval.blue.run.run_eval``): case, exposure,
    repetition; the cell index counts the cells in that order, starting at 0.
    """
    if repetitions < 1:
        raise ValueError("repetitions must be at least 1")
    if len(set(arms)) != len(list(arms)):
        raise ValueError("an arm is listed twice")
    if not exposures:
        raise ValueError("at least one exposure is needed")
    cells: list[Cell] = []
    for case_id in cases:
        for exposure in exposures:
            for rep in range(repetitions):
                i = len(cells)
                cells.append(Cell(i, case_id, exposure, rep, tuple(rotated(arms, i))))
    return cells


def flat_runs(cells: Iterable[Cell]) -> list[tuple[str, str, int, str]]:
    """``(case, exposure, repetition, arm)`` in the exact order the runs execute."""
    return [(c.case_id, c.exposure, c.repetition, arm) for c in cells for arm in c.arms]
