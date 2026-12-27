"""The simulated world: a clock, and a ticket service that keeps the true ledger."""

from __future__ import annotations

from dataclasses import dataclass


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
    """Books seats and charges money.

    A write with an idempotency key it has already seen returns the first
    result instead of acting again. A write without a key always acts.
    """

    WRITES = {"book", "charge"}

    def __init__(self) -> None:
        self.bookings: list[Record] = []
        self.charges: list[Record] = []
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

        key = args.get("idempotency_key")
        if key and (tool, key) in self._seen:
            return self._seen[(tool, key)]

        if tool == "book":
            record = Record(f"B{len(self.bookings) + 1}", args["order_ref"])
            self.bookings.append(record)
            result = {"booking_id": record.id}
        else:
            record = Record(f"C{len(self.charges) + 1}", args["order_ref"], args["amount"])
            self.charges.append(record)
            result = {"charge_id": record.id}

        if key:
            self._seen[(tool, key)] = result
        return result
