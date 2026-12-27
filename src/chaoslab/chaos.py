"""The unreliable network between an agent and the ticket service."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum
from math import inf

from .world import Clock, TicketService

TIMEOUT_SECONDS = 30.0


class NetworkError(Exception):
    """The call failed. The agent cannot tell whether the server acted."""


class Refused(Exception):
    """The server answered, and the answer is no: the order is closed.

    Unlike a NetworkError this is certain. Nothing is booked or charged.
    """


class PowerCut(BaseException):
    """The agent's machine died.

    Derives from BaseException so an agent's `except Exception` cannot survive it.
    """


class Fault(str, Enum):
    NONE = "ok"
    DROP_REQUEST = "request lost"
    DROP_REPLY = "reply lost"
    LATE = "delivered late"
    DUPLICATE = "delivered twice"
    SERVER_ERROR = "server error"
    CUT_BEFORE = "power cut before sending"
    CUT_AFTER = "power cut after server acted"


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    rates: dict[Fault, float]

    def __post_init__(self) -> None:
        if sum(self.rates.values()) > 1 or min(self.rates.values(), default=0) < 0:
            raise ValueError("fault rates must be non-negative and sum to at most 1")


PROFILES = {
    p.name: p
    for p in [
        Profile("calm", "Nothing goes wrong", {}),
        Profile(
            "bad-internet",
            "Lost requests, lost replies, late and repeated delivery",
            {
                Fault.DROP_REQUEST: 0.10,
                Fault.DROP_REPLY: 0.10,
                Fault.LATE: 0.06,
                Fault.DUPLICATE: 0.04,
                Fault.SERVER_ERROR: 0.05,
            },
        ),
        Profile(
            "load-shedding",
            "The agent's machine loses power mid-task",
            {Fault.CUT_BEFORE: 0.12, Fault.CUT_AFTER: 0.12},
        ),
        Profile(
            "worst-day",
            "Bad internet and load-shedding together",
            {
                Fault.DROP_REQUEST: 0.10,
                Fault.DROP_REPLY: 0.10,
                Fault.LATE: 0.06,
                Fault.DUPLICATE: 0.04,
                Fault.SERVER_ERROR: 0.05,
                Fault.CUT_BEFORE: 0.07,
                Fault.CUT_AFTER: 0.08,
            },
        ),
    ]
}


@dataclass(frozen=True)
class Event:
    time: float
    what: str
    detail: str


@dataclass
class Network:
    """Carries tool calls to the service, injecting one fault (or none) per call.

    `script` forces faults for the first calls, which makes tests exact. After
    the script runs out, faults are drawn from `profile` with the seeded `rng`.
    """

    service: TicketService
    clock: Clock
    profile: Profile
    rng: random.Random
    script: list[Fault] = field(default_factory=list)
    log: list[Event] = field(default_factory=list)
    calls: int = 0
    _late: list[tuple[float, str, dict]] = field(default_factory=list)

    def note(self, what: str, detail: str = "") -> None:
        self.log.append(Event(self.clock.now, what, detail))

    def sleep(self, seconds: float) -> None:
        """Pass time, letting late requests and seat releases happen in order."""
        end = self.clock.now + seconds
        while (at := self._next_event()) <= end:
            self.clock.sleep(at - self.clock.now)
            for ref in self.service.release_expired():
                self.note("SEAT RELEASED", f"{ref} was not paid in time")
            for message in [m for m in self._late if m[0] <= at]:
                self._late.remove(message)
                _, tool, args = message
                self.note("late request arrives", f"{tool} -> {self.service.handle(tool, args)}")
        self.clock.sleep(end - self.clock.now)

    def _next_event(self) -> float:
        return min([m[0] for m in self._late] + [self.service.next_expiry()])

    def settle(self) -> None:
        """Wait until nothing is left in flight and every hold has ended."""
        while (at := self._next_event()) < inf:
            self.sleep(at - self.clock.now)

    def _pick(self) -> Fault:
        # Always draw both numbers so every call uses the same amount of randomness.
        roll, self._delay = self.rng.random(), self.rng.uniform(31, 120)
        if self.script:
            return self.script.pop(0)
        for fault, rate in self.profile.rates.items():
            if roll < rate:
                return fault
            roll -= rate
        return Fault.NONE

    def call(self, tool: str, **args) -> dict:
        self.calls += 1
        self.sleep(1)
        fault = self._pick()
        self.note(f"call {tool}", fault.value)

        if fault is Fault.CUT_BEFORE:
            raise PowerCut
        if fault is Fault.SERVER_ERROR:
            raise NetworkError("503 service unavailable")
        if fault is Fault.DROP_REQUEST:
            self.sleep(TIMEOUT_SECONDS)
            raise NetworkError("timed out")
        if fault is Fault.LATE:
            self._late.append((self.clock.now + self._delay, tool, args))
            self.sleep(TIMEOUT_SECONDS)
            raise NetworkError("timed out")

        result = self.service.handle(tool, args)
        if fault is Fault.DUPLICATE:
            self.service.handle(tool, args)
        if fault is Fault.CUT_AFTER:
            raise PowerCut
        if fault is Fault.DROP_REPLY:
            self.sleep(TIMEOUT_SECONDS)
            raise NetworkError("timed out")
        if "error" in result:
            raise Refused(result["error"])
        return result
