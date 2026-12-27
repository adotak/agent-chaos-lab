"""The simulated world: a clock, and a ticket service that keeps the true ledger."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import count


class Clock:
    """Virtual time, so a 30-second timeout costs nothing to simulate."""

    def __init__(self) -> None:
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@dataclass(frozen=True)
class Order:
    ref: str
    customer: str
    trip: str
    amount: int


@dataclass(frozen=True)
class Record:
    id: str
    order_ref: str
    amount: int = 0


class TicketService:
    """Books seats, charges money and cancels orders.

    A write with an idempotency key it has already seen returns the first
    result instead of acting again. A write without a key always acts.

    Cancelling frees the seat, refunds the money and closes the order for good,
    so a delayed book or charge that lands afterwards is refused.
    """

    WRITES = {"book", "charge", "cancel"}

    def __init__(self) -> None:
        self.bookings: list[Record] = []
        self.charges: list[Record] = []
        self.cancelled: set[str] = set()
        self._ids = count(1)
        self._seen: dict[tuple[str, str], dict] = {}

    def handle(self, tool: str, args: dict) -> dict:
        if tool == "lookup":
            ref = args["order_ref"]
            return {
                "bookings": [r.id for r in self.bookings if r.order_ref == ref],
                "charges": [r.id for r in self.charges if r.order_ref == ref],
            }
        if tool not in self.WRITES:
            raise ValueError(f"unknown tool: {tool}")

        ref = args["order_ref"]
        if tool == "cancel":
            # Naturally idempotent: cancelling twice leaves the same ledger.
            self.cancelled.add(ref)
            self.bookings = [r for r in self.bookings if r.order_ref != ref]
            self.charges = [r for r in self.charges if r.order_ref != ref]
            return {"cancelled": ref}
        if ref in self.cancelled:
            return {"error": "order was cancelled"}

        key = args.get("idempotency_key")
        if key and (tool, key) in self._seen:
            return self._seen[(tool, key)]

        if tool == "book":
            record = Record(f"B{next(self._ids)}", ref)
            self.bookings.append(record)
            result = {"booking_id": record.id}
        else:
            record = Record(f"C{next(self._ids)}", ref, args["amount"])
            self.charges.append(record)
            result = {"charge_id": record.id}

        if key:
            self._seen[(tool, key)] = result
        return result
