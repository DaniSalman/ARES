"""Budget reservations and settlement for the adversarial repair loop (R02).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md`` (§5.3, §14).

Every costed action the controller runs (an ARTEX task, a steer, a Blue repair,
a candidate build) is bracketed by a **reservation** taken *before* the action
and a **settlement** written *after* it. Reserving first is what keeps a run
inside its cap even when several actions are in flight: available budget already
subtracts outstanding reservations, so two concurrent actions cannot both spend
the last of the cap.

Resources are named (e.g. ``"usd"``, ``"tokens"``, ``"wall_seconds"``) and each
has its own cap; amounts are :class:`~decimal.Decimal` to avoid float drift on
money. This module is pure bookkeeping — it holds no budget itself and reaches
nothing; the controller settles against the real figures the adapters report.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from pydantic import Field

from ares.game.contracts import Id, Label, _Record

if TYPE_CHECKING:
    from collections.abc import Mapping


class BudgetError(RuntimeError):
    """A reservation would exceed a cap, or a reservation id is unknown/settled."""


class Reservation(_Record):
    """An outstanding hold on part of one resource's cap.

    Immutable: a reservation is settled or released, never mutated. ``amount`` is
    the estimate held; settlement supplies the actual figure.
    """

    reservation_id: Id
    resource: Label
    amount: Decimal = Field(ge=0)
    purpose: Label


class Settlement(_Record):
    """The record that one reservation was settled with an actual figure."""

    reservation_id: Id
    resource: Label
    reserved: Decimal = Field(ge=0)
    actual: Decimal = Field(ge=0)
    purpose: Label


class Budget:
    """A set of capped resources with reserve / settle / release bookkeeping.

    Invariants, for every resource:

    * ``committed + reserved <= cap`` always holds;
    * :meth:`reserve` refuses (``BudgetError``) when the held amount would break
      that, so the cap is enforced *before* the action, never after;
    * :meth:`settle` moves a reservation's hold into ``committed`` at the
      **actual** figure, re-checking the cap (an overrun past the cap is refused
      and the reservation stays open for the caller to handle).
    """

    def __init__(self, caps: Mapping[str, Decimal | int | str], run_id: str = "") -> None:
        self._caps: dict[str, Decimal] = {r: Decimal(str(c)) for r, c in caps.items()}
        self._run_id = run_id
        self._committed: dict[str, Decimal] = dict.fromkeys(self._caps, Decimal(0))
        self._open: dict[str, Reservation] = {}
        self._settlements: list[Settlement] = []
        self._counter = 0

    # -- queries -----------------------------------------------------------
    def cap(self, resource: str) -> Decimal:
        return self._caps[resource]

    def committed(self, resource: str) -> Decimal:
        return self._committed[resource]

    def reserved(self, resource: str) -> Decimal:
        return sum(
            (r.amount for r in self._open.values() if r.resource == resource),
            Decimal(0),
        )

    def available(self, resource: str) -> Decimal:
        """Cap minus what is already committed and what is currently held."""
        return self._caps[resource] - self._committed[resource] - self.reserved(resource)

    @property
    def open_reservations(self) -> tuple[Reservation, ...]:
        return tuple(self._open.values())

    @property
    def settlements(self) -> tuple[Settlement, ...]:
        return tuple(self._settlements)

    # -- bookkeeping -------------------------------------------------------
    def reserve(self, resource: str, amount: Decimal | int | str, purpose: str) -> Reservation:
        """Hold ``amount`` of ``resource`` for an action about to run."""
        if resource not in self._caps:
            raise BudgetError(f"unknown resource {resource!r}")
        held = Decimal(str(amount))
        if held < 0:
            raise BudgetError("a reservation amount cannot be negative")
        if held > self.available(resource):
            raise BudgetError(
                f"reserving {held} {resource} would exceed the cap "
                f"(available {self.available(resource)} of {self._caps[resource]})"
            )
        self._counter += 1
        prefix = f"{self._run_id}-" if self._run_id else ""
        reservation = Reservation(
            reservation_id=f"{prefix}res-{self._counter:06d}",
            resource=resource,
            amount=held,
            purpose=purpose,
        )
        self._open[reservation.reservation_id] = reservation
        return reservation

    def settle(self, reservation_id: str, actual: Decimal | int | str) -> Settlement:
        """Close a reservation, committing the ``actual`` figure spent."""
        reservation = self._open.get(reservation_id)
        if reservation is None:
            raise BudgetError(f"no open reservation {reservation_id!r}")
        spent = Decimal(str(actual))
        if spent < 0:
            raise BudgetError("a settled amount cannot be negative")
        # Re-check the cap against the actual figure, counting this hold released.
        already = self._committed[reservation.resource] + self.reserved(reservation.resource)
        if already - reservation.amount + spent > self._caps[reservation.resource]:
            raise BudgetError(
                f"settling {spent} {reservation.resource} would exceed the cap; "
                "reservation left open for the caller to handle"
            )
        del self._open[reservation_id]
        self._committed[reservation.resource] += spent
        settlement = Settlement(
            reservation_id=reservation_id,
            resource=reservation.resource,
            reserved=reservation.amount,
            actual=spent,
            purpose=reservation.purpose,
        )
        self._settlements.append(settlement)
        return settlement

    def release(self, reservation_id: str) -> None:
        """Drop an outstanding reservation without committing anything."""
        if self._open.pop(reservation_id, None) is None:
            raise BudgetError(f"no open reservation {reservation_id!r}")
