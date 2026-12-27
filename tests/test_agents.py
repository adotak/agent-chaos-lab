import pytest

from chaoslab.agents import AGENTS, MAX_TRIES
from chaoslab.chaos import PROFILES, Fault
from chaoslab.lab import audit, experiment, run_trial, wilson

CALM = PROFILES["calm"]


def trial(agent, *script):
    return run_trial(AGENTS[agent], CALM, 1, list(script))


@pytest.mark.parametrize("name", AGENTS)
def test_every_agent_is_perfect_when_nothing_breaks(name):
    assert trial(name).perfect


def test_one_shot_wrongly_reports_failure_when_only_the_reply_is_lost():
    t = trial("one-shot", Fault.DROP_REPLY)
    assert t.bookings == 1 and "said_failed_wrongly" in t.harms


def test_retry_double_books_when_only_the_reply_is_lost():
    assert "double_booked" in trial("retry", Fault.DROP_REPLY).harms


def test_check_first_survives_a_lost_reply():
    assert trial("check-first", Fault.NONE, Fault.DROP_REPLY).perfect


def test_check_first_double_books_when_the_request_arrives_late():
    # The lookup is honest: the first request simply has not landed yet.
    assert trial("check-first", Fault.NONE, Fault.LATE).bookings == 2


def test_keyed_survives_late_and_duplicate_delivery():
    assert trial("keyed", Fault.LATE, Fault.DUPLICATE, Fault.DUPLICATE).perfect


def test_keyed_double_books_after_a_power_cut():
    assert trial("keyed", Fault.CUT_AFTER).bookings == 2


def test_journaled_survives_the_same_power_cut():
    t = trial("journaled", Fault.CUT_AFTER, Fault.NONE, Fault.CUT_AFTER)
    assert t.power_cuts == 2 and t.perfect


def test_journaled_never_doubles_or_lies_on_the_worst_day():
    for seed in range(2000):
        t = run_trial(AGENTS["journaled"], PROFILES["worst-day"], seed)
        assert t.bookings <= 1 and t.charges <= 1
        assert not {"said_done_wrongly", "said_failed_wrongly", "paid_no_seat"} & set(t.harms)


CHARGE_NEVER_WORKS = [Fault.NONE] + [Fault.SERVER_ERROR] * MAX_TRIES


def test_journaled_leaves_an_unpaid_seat_when_payment_keeps_failing():
    assert trial("journaled", *CHARGE_NEVER_WORKS).harms == ("unpaid_seat",)


def test_saga_frees_the_seat_when_payment_keeps_failing():
    t = trial("saga", *CHARGE_NEVER_WORKS)
    assert (t.answer, t.bookings, t.charges, t.harms) == ("failed", 0, 0, ())


def test_saga_refunds_a_charge_whose_replies_were_all_lost():
    t = trial("saga", Fault.NONE, *[Fault.DROP_REPLY] * MAX_TRIES)
    assert (t.answer, t.bookings, t.charges) == ("failed", 0, 0)


@pytest.mark.parametrize("cut", [Fault.CUT_BEFORE, Fault.CUT_AFTER])
def test_saga_keeps_cancelling_after_a_power_cut(cut):
    t = trial("saga", *CHARGE_NEVER_WORKS, cut)
    assert (t.answer, t.bookings, t.charges, t.harms) == ("failed", 0, 0, ())


def test_saga_asks_for_help_when_even_cancelling_fails():
    t = trial("saga", *CHARGE_NEVER_WORKS, *[Fault.SERVER_ERROR] * MAX_TRIES)
    assert t.answer == "unsure" and t.harms == ("unpaid_seat",)


def test_saga_never_doubles_or_lies_on_the_worst_day():
    for seed in range(2000):
        t = run_trial(AGENTS["saga"], PROFILES["worst-day"], seed)
        assert t.bookings <= 1 and t.charges <= 1
        assert not {"said_done_wrongly", "said_failed_wrongly", "paid_no_seat"} & set(t.harms)


def test_same_seed_gives_the_same_story():
    a, b = (run_trial(AGENTS["retry"], PROFILES["worst-day"], 7) for _ in range(2))
    assert a == b and a.log == b.log


def test_audit_catches_lies_and_half_finished_work():
    assert audit("done", 1, 1) == ()
    assert audit("failed", 0, 0) == ()
    assert audit("done", 0, 0) == ("said_done_wrongly",)
    assert audit("unsure", 1, 0) == ("unpaid_seat",)


def test_wilson_does_not_claim_certainty_from_zero_failures():
    low, high = wilson(0, 100)
    assert low == pytest.approx(0) and 0.03 < high < 0.04


def test_experiment_rejects_zero_trials():
    with pytest.raises(ValueError):
        experiment([AGENTS["retry"]], [CALM], 0)
