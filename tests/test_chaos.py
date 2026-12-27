import random

import pytest

from chaoslab.chaos import PROFILES, Fault, Network, NetworkError, PowerCut, Profile
from chaoslab.world import Clock, TicketService


def make(*script):
    return Network(TicketService(), Clock(), PROFILES["calm"], random.Random(0), list(script))


@pytest.mark.parametrize(
    "fault, error, booked",
    [
        (Fault.NONE, None, 1),
        (Fault.DROP_REQUEST, NetworkError, 0),
        (Fault.SERVER_ERROR, NetworkError, 0),
        (Fault.DROP_REPLY, NetworkError, 1),
        (Fault.DUPLICATE, None, 2),
        (Fault.CUT_BEFORE, PowerCut, 0),
        (Fault.CUT_AFTER, PowerCut, 1),
    ],
)
def test_each_fault_leaves_the_right_ledger(fault, error, booked):
    net = make(fault)
    if error:
        with pytest.raises(error):
            net.call("book", order_ref="o1")
    else:
        net.call("book", order_ref="o1")
    assert len(net.service.bookings) == booked


def test_late_request_lands_after_the_timeout():
    net = make(Fault.LATE)
    with pytest.raises(NetworkError):
        net.call("book", order_ref="o1")
    assert net.service.bookings == []
    net.sleep(200)
    assert len(net.service.bookings) == 1


def test_same_key_acts_once_even_when_delivered_twice():
    net = make(Fault.DUPLICATE)
    first = net.call("book", order_ref="o1", idempotency_key="k")
    assert net.call("book", order_ref="o1", idempotency_key="k") == first
    assert len(net.service.bookings) == 1


def test_charge_that_lands_after_a_cancel_is_refused():
    net = make(Fault.NONE, Fault.LATE)
    net.call("book", order_ref="o1")
    with pytest.raises(NetworkError):
        net.call("charge", order_ref="o1", amount=1500)
    net.call("cancel", order_ref="o1")
    net.deliver_late(everything=True)
    assert net.service.bookings == [] and net.service.charges == []


def test_cancelling_one_order_leaves_others_alone():
    net = make()
    net.call("book", order_ref="o1")
    net.call("book", order_ref="o2")
    net.call("cancel", order_ref="o1")
    net.call("cancel", order_ref="o1")
    assert [r.order_ref for r in net.service.bookings] == ["o2"]


def test_power_cut_is_not_caught_by_except_exception():
    assert not issubclass(PowerCut, Exception)


def test_rates_over_one_are_rejected():
    with pytest.raises(ValueError):
        Profile("bad", "", {Fault.LATE: 0.7, Fault.DROP_REPLY: 0.7})
