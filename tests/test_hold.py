"""The ticket service releasing seats that nobody paid for."""

import random

import pytest

from chaoslab.agents import AGENTS, MAX_TRIES
from chaoslab.chaos import PROFILES, Fault, Network, NetworkError, Refused
from chaoslab.cli import main
from chaoslab.lab import run_trial
from chaoslab.world import Clock, TicketService

HOUR = 3600


def make(hold, *script):
    clock = Clock()
    service = TicketService(clock, hold)
    return Network(service, clock, PROFILES["calm"], random.Random(0), list(script))


def trial(agent, hold, *script):
    return run_trial(AGENTS[agent], PROFILES["calm"], 1, list(script), hold)


def test_unpaid_seat_is_released_exactly_when_the_hold_ends():
    net = make(100)
    net.call("book", order_ref="o1")
    net.sleep(99)
    assert len(net.service.bookings) == 1
    net.sleep(1)
    assert net.service.bookings == []


def test_paid_seat_is_never_released():
    net = make(100)
    net.call("book", order_ref="o1")
    net.call("charge", order_ref="o1", amount=1500)
    net.sleep(10_000)
    assert len(net.service.bookings) == len(net.service.charges) == 1


def test_retrying_the_booking_does_not_extend_the_hold():
    net = make(100)
    net.call("book", order_ref="o1", idempotency_key="k")
    net.sleep(60)
    net.call("book", order_ref="o1", idempotency_key="k")
    net.sleep(40)
    assert net.service.bookings == []


@pytest.mark.parametrize("tool, extra", [("book", {}), ("charge", {"amount": 1500})])
def test_a_released_order_refuses_new_requests_even_with_the_old_key(tool, extra):
    net = make(100)
    net.call("book", order_ref="o1", idempotency_key="k")
    net.sleep(200)
    with pytest.raises(Refused):
        net.call(tool, order_ref="o1", idempotency_key="k", **extra)
    assert net.service.bookings == [] and net.service.charges == []


def test_a_refusal_whose_reply_is_lost_looks_like_any_timeout():
    net = make(100, Fault.NONE, Fault.DROP_REPLY)
    net.call("book", order_ref="o1")
    net.sleep(200)
    with pytest.raises(NetworkError):
        net.call("charge", order_ref="o1", amount=1500)


def test_late_charge_and_release_happen_in_the_order_they_are_due():
    # The charge is due 31-120s after it is sent. Both cases pass in one long sleep.
    for hold, paid in ((20, 0), (500, 1)):
        net = make(hold, Fault.NONE, Fault.LATE)
        net.call("book", order_ref="o1")
        with pytest.raises(NetworkError):
            net.call("charge", order_ref="o1", amount=1500)
        net.sleep(HOUR)
        assert len(net.service.bookings) == len(net.service.charges) == paid


def test_hold_cleans_up_after_an_agent_that_never_comes_back():
    script = [Fault.CUT_AFTER] + [Fault.CUT_BEFORE] * 5
    assert trial("saga", None, *script).harms == ("unpaid_seat",)
    assert trial("saga", 24 * HOUR, *script).harms == ()


def test_short_hold_loses_an_order_that_a_long_hold_saves():
    # The power is out for an hour, so a 15-minute hold ends before it is back.
    script = [Fault.CUT_AFTER]
    short, long = trial("journaled", HOUR / 4, *script), trial("journaled", 2 * HOUR, *script)
    assert (short.answer, short.bookings, short.harms) == ("failed", 0, ())
    assert long.perfect


@pytest.mark.parametrize("hold", [60, HOUR / 4, 2 * HOUR, 24 * HOUR])
@pytest.mark.parametrize("name", ["journaled", "saga"])
def test_no_harm_on_the_worst_day_with_any_hold(name, hold):
    for seed in range(1500):
        assert run_trial(AGENTS[name], PROFILES["worst-day"], seed, hold_seconds=hold).harms == ()


def test_saga_still_answers_honestly_when_payment_never_works():
    t = trial("saga", 24 * HOUR, Fault.NONE, *[Fault.SERVER_ERROR] * MAX_TRIES)
    assert (t.answer, t.bookings, t.charges) == ("failed", 0, 0)


def test_hold_works_from_the_command_line(tmp_path, capsys):
    assert main(["run", "--trials", "20", "--hold", "24", "--out", str(tmp_path)]) == 0
    assert "after 24 hours" in (tmp_path / "report.html").read_text()
    main(["replay", "saga", "worst-day", "2545", "--hold", "24"])
    assert "SEAT RELEASED" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf"])
def test_silly_hold_times_are_refused(bad):
    with pytest.raises(SystemExit):
        main(["run", "--hold", bad])
