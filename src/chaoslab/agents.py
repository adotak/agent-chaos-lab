"""Six agents with the same job. Each one fixes a weakness of the one before.

Job: book exactly one seat, charge exactly once, and tell the user the truth.
An agent answers "done", "failed" (nothing happened) or "unsure" (a human
should check). Lying is a failure even when the ledger is fine.
"""

from __future__ import annotations

import random
from typing import Protocol

from .chaos import Network, NetworkError, Refused
from .world import Order

MAX_TRIES = 6


class Agent(Protocol):
    name: str
    idea: str

    def run(self, order: Order, net: Network, journal: dict, rng: random.Random) -> str:
        """Do the job. `journal` is the only thing that survives a power cut."""
        ...


def _backoff(net: Network, attempt: int) -> None:
    net.sleep(min(2**attempt, 30))


class OneShot:
    name = "one-shot"
    idea = "Call once. Any error means it failed."

    def run(self, order, net, journal, rng):
        try:
            net.call("book", order_ref=order.ref)
            net.call("charge", order_ref=order.ref, amount=order.amount)
        except (NetworkError, Refused):
            return "failed"
        return "done"


class Retry:
    name = "retry"
    idea = "If a call errors, call again."

    def run(self, order, net, journal, rng):
        for tool, extra in (("book", {}), ("charge", {"amount": order.amount})):
            for attempt in range(MAX_TRIES):
                try:
                    net.call(tool, order_ref=order.ref, **extra)
                    break
                except Refused:
                    return "failed"
                except NetworkError:
                    _backoff(net, attempt)
            else:
                return "failed"
        return "done"


class CheckFirst:
    name = "check-first"
    idea = "Look up the order before every write."

    def run(self, order, net, journal, rng):
        steps = (("book", "bookings", {}), ("charge", "charges", {"amount": order.amount}))
        for tool, kind, extra in steps:
            for attempt in range(MAX_TRIES):
                try:
                    if net.call("lookup", order_ref=order.ref)[kind]:
                        break
                    net.call(tool, order_ref=order.ref, **extra)
                    break
                except Refused:
                    return "failed"
                except NetworkError:
                    _backoff(net, attempt)
            else:
                return "unsure"
        return "done"


class Keyed:
    name = "keyed"
    idea = "Send an idempotency key, but keep it only in memory."

    def keys(self, journal: dict, rng: random.Random) -> dict[str, str]:
        return {tool: f"{rng.getrandbits(64):016x}" for tool in ("book", "charge")}

    def run(self, order, net, journal, rng):
        keys = self.keys(journal, rng)
        for tool, extra in (("book", {}), ("charge", {"amount": order.amount})):
            for attempt in range(MAX_TRIES):
                try:
                    net.call(tool, order_ref=order.ref, idempotency_key=keys[tool], **extra)
                    break
                except Refused:
                    return "failed"
                except NetworkError:
                    _backoff(net, attempt)
            else:
                return "unsure"
        return "done"


class Journaled(Keyed):
    name = "journaled"
    idea = "Save the idempotency keys to disk before the first call."

    def keys(self, journal, rng):
        if "keys" not in journal:
            journal["keys"] = super().keys(journal, rng)
        return journal["keys"]


class Saga(Journaled):
    name = "saga"
    idea = "Journaled, but cancels the order if it can't finish."

    def run(self, order, net, journal, rng):
        if "cancelling" not in journal:
            if super().run(order, net, journal, rng) == "done":
                return "done"
            # Save the decision before acting on it. After a power cut the agent
            # must carry on cancelling, not go back to booking.
            journal["cancelling"] = True
        for attempt in range(MAX_TRIES):
            try:
                net.call("cancel", order_ref=order.ref)
                return "failed"
            except NetworkError:
                _backoff(net, attempt)
        return "unsure"


AGENTS: dict[str, Agent] = {
    a.name: a for a in (OneShot(), Retry(), CheckFirst(), Keyed(), Journaled(), Saga())
}
