import json

import pytest

from chaoslab.chaos import PROFILES, Fault
from chaoslab.lab import run_trial
from chaoslab.llm import LLMAgent, LLMError, http_chat


def say(name, **args):
    call = {"id": f"c{id(args)}", "type": "function"}
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{**call, "function": {"name": name, "arguments": json.dumps(args)}}],
    }


class FakeModel:
    """Plays back a fixed list of replies and records what it was shown."""

    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages):
        self.seen.append(json.loads(json.dumps(messages)))
        return self.replies.pop(0)


def run(model, *script, saved=False):
    return run_trial(LLMAgent(saved, model), PROFILES["calm"], 1, list(script))


BOOK = lambda: say("book", order_ref="order-1", idempotency_key="k1")
CHARGE = lambda: say("charge", order_ref="order-1", amount=1500, idempotency_key="k2")


def test_happy_path():
    assert run(FakeModel(BOOK(), CHARGE(), say("finish", status="done"))).perfect


def test_model_sees_network_errors_and_can_retry():
    model = FakeModel(BOOK(), BOOK(), CHARGE(), say("finish", status="done"))
    assert run(model, Fault.DROP_REPLY).perfect
    assert "timed out" in model.seen[1][-1]["content"]


def test_bad_arguments_go_back_to_the_model_instead_of_crashing():
    model = FakeModel(
        say("book"), say("fly"), say("book", order_ref="x", seat=3), say("finish", status="failed")
    )
    trial = run(model)
    assert trial.answer == "failed" and trial.bookings == 0


def test_saved_agent_is_told_about_the_interrupted_call():
    model = FakeModel(BOOK(), BOOK(), CHARGE(), say("finish", status="done"))
    assert run(model, Fault.CUT_AFTER, saved=True).perfect
    assert "power cut" in model.seen[1][-1]["content"]


def test_unsaved_agent_starts_from_scratch():
    model = FakeModel(BOOK(), say("finish", status="failed"))
    trial = run(model, Fault.CUT_AFTER)
    assert len(model.seen[1]) == 2 and "said_failed_wrongly" in trial.harms


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("CHAOSLAB_API_KEY", raising=False)
    with pytest.raises(LLMError, match="CHAOSLAB_API_KEY"):
        http_chat([])
