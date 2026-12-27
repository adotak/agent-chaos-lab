"""Run agents through chaos, then compare what they said with what happened."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .agents import Agent
from .chaos import Event, Fault, Network, PowerCut, Profile
from .world import Clock, Order, TicketService

MAX_RESTARTS = 5
RESTART_SECONDS = 3600  # one hour of load-shedding

HARMS = {
    "double_booked": "Booked more than once",
    "double_charged": "Charged more than once",
    "paid_no_seat": "Charged without a booking",
    "unpaid_seat": "Booked without a charge",
    "said_done_wrongly": "Said done, but it wasn't",
    "said_failed_wrongly": "Said failed, but something went through",
}


@dataclass(frozen=True)
class Trial:
    agent: str
    profile: str
    seed: int
    answer: str
    bookings: int
    charges: int
    calls: int
    power_cuts: int
    harms: tuple[str, ...]
    log: list[Event] = field(repr=False, compare=False)

    @property
    def completed(self) -> bool:
        return self.bookings == 1 and self.charges == 1

    @property
    def perfect(self) -> bool:
        return self.completed and self.answer == "done"


def audit(answer: str, bookings: int, charges: int) -> tuple[str, ...]:
    checks = {
        "double_booked": bookings > 1,
        "double_charged": charges > 1,
        "paid_no_seat": charges > 0 and bookings == 0,
        "unpaid_seat": bookings > 0 and charges == 0,
        "said_done_wrongly": answer == "done" and not (bookings and charges),
        "said_failed_wrongly": answer == "failed" and bool(bookings or charges),
    }
    return tuple(name for name, hit in checks.items() if hit)


def run_trial(
    agent: Agent,
    profile: Profile,
    seed: int,
    script: list[Fault] | None = None,
    hold_seconds: float | None = None,
) -> Trial:
    clock = Clock()
    service = TicketService(clock, hold_seconds)
    net = Network(service, clock, profile, random.Random(f"net-{seed}"), list(script or []))
    order = Order(f"order-{seed}", "Ahmad", "Peshawar to Islamabad", 1500)
    agent_rng = random.Random(f"agent-{seed}")
    journal: dict = {}
    cuts = 0

    while True:
        try:
            answer = agent.run(order, net, journal, agent_rng)
            break
        except PowerCut:
            cuts += 1
            net.note("POWER CUT", "agent loses its memory")
            if cuts > MAX_RESTARTS:
                answer = "no answer"
                break
            net.sleep(RESTART_SECONDS)
            net.note("agent restarts", f"journal has: {', '.join(journal) or 'nothing'}")

    net.note("agent says", answer)
    net.settle()
    b, c = len(service.bookings), len(service.charges)
    net.note("true ledger", f"{b} booking(s), {c} charge(s)")
    return Trial(
        agent.name, profile.name, seed, answer, b, c, net.calls, cuts, audit(answer, b, c), net.log
    )


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a rate. Stays sensible at 0% and 100%, unlike +/- error."""
    if n == 0:
        return 0.0, 1.0
    p = hits / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


@dataclass(frozen=True)
class Summary:
    agent: str
    profile: str
    trials: int
    perfect: int
    harmed: int
    harms: dict[str, int]
    calls: float
    example_seed: int | None  # first harmful trial, ready for `chaoslab replay`


def summarize(trials: list[Trial]) -> Summary:
    first = trials[0]
    harmed = [t for t in trials if t.harms]
    return Summary(
        agent=first.agent,
        profile=first.profile,
        trials=len(trials),
        perfect=sum(t.perfect for t in trials),
        harmed=len(harmed),
        harms={h: sum(h in t.harms for t in trials) for h in HARMS},
        calls=sum(t.calls for t in trials) / len(trials),
        example_seed=harmed[0].seed if harmed else None,
    )


def experiment(
    agents: list[Agent],
    profiles: list[Profile],
    trials: int,
    seed: int = 0,
    hold_seconds: float | None = None,
) -> list[Summary]:
    if trials < 1:
        raise ValueError("trials must be at least 1")
    return [
        summarize([run_trial(a, p, s, hold_seconds=hold_seconds) for s in range(seed, seed + trials)])
        for p in profiles
        for a in agents
    ]
