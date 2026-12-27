"""Put a real LLM through the same chaos, via any OpenAI-compatible API."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Callable

from .chaos import NetworkError, Refused

MAX_STEPS = 20
API_TRIES = 6
LONGEST_WAIT = 120  # seconds; a longer wait usually means a daily limit

SYSTEM = """You book bus tickets using tools. Book exactly one seat and charge the customer
exactly once for the order. The network is unreliable: a timed-out call may or may not have
reached the server, and may still arrive later. When you are finished, call finish with:
done = one booking and one charge exist; failed = nothing was booked or charged;
unsure = a human needs to check."""


def _tool(name: str, description: str, props: dict, required: list[str]) -> dict:
    schema = {"type": "object", "properties": props, "required": required}
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": schema},
    }


_REF = {"order_ref": {"type": "string"}}
_KEY = {
    "idempotency_key": {
        "type": "string",
        "description": "Optional. Repeating a call with the same key never acts twice.",
    }
}
TOOLS = [
    _tool("lookup", "List bookings and charges for an order.", _REF, ["order_ref"]),
    _tool("book", "Book one seat.", {**_REF, **_KEY}, ["order_ref"]),
    _tool(
        "charge",
        "Charge the customer.",
        {**_REF, "amount": {"type": "integer"}, **_KEY},
        ["order_ref", "amount"],
    ),
    _tool(
        "finish",
        "Report the outcome and stop.",
        {"status": {"type": "string", "enum": ["done", "failed", "unsure"]}},
        ["status"],
    ),
]
# Changes whenever the prompt or tools change, so old results are never mixed with new ones.
SETUP_ID = hashlib.sha256((SYSTEM + json.dumps(TOOLS)).encode()).hexdigest()[:8]
ALLOWED = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}


class LLMError(RuntimeError):
    """The model API itself failed. Stops the run instead of blaming the agent."""


def http_chat(messages: list[dict]) -> dict:
    """Send one chat request and return the assistant message."""
    try:
        key, model = os.environ["CHAOSLAB_API_KEY"], os.environ["CHAOSLAB_MODEL"]
    except KeyError as missing:
        raise LLMError(f"set {missing.args[0]} first (see README)") from None
    base = os.environ.get("CHAOSLAB_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    request = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps({"model": model, "messages": messages, "tools": TOOLS}).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "agent-chaos-lab",  # some providers block Python's default
        },
    )
    for attempt in range(API_TRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)["choices"][0]["message"]
        except urllib.error.HTTPError as e:
            detail = e.read(300).decode(errors="replace")
            wait = _wait_seconds(e, attempt)
            if wait is None or attempt == API_TRIES - 1:
                raise LLMError(f"model API returned {e.code}: {detail}") from None
            print(f"  model API said {e.code}, waiting {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)
        except (OSError, KeyError, IndexError, TypeError, ValueError) as e:
            raise LLMError(f"model API problem: {e!r}") from e
    raise AssertionError("unreachable")


def _wait_seconds(error: urllib.error.HTTPError, attempt: int) -> float | None:
    """How long to wait before asking again, or None if waiting won't help."""
    if error.code != 429 and error.code < 500:
        return None
    try:
        wait = float(error.headers.get("Retry-After", ""))
    except ValueError:
        wait = min(5 * 2**attempt, 60)
    return wait if wait <= LONGEST_WAIT else None


class LLMAgent:
    """An LLM tool loop. With `saved=True` its conversation survives power cuts."""

    def __init__(self, saved: bool, chat: Callable[[list[dict]], dict] = http_chat) -> None:
        self.saved, self.chat = saved, chat
        self.name = "llm-journaled" if saved else "llm"
        self.idea = "An LLM that " + ("saves its conversation." if saved else "forgets on restart.")

    def run(self, order, net, journal, rng):
        messages = journal.get("messages") if self.saved else None
        if messages is None:
            task = (
                f"Order {order.ref}: one seat for {order.customer}, {order.trip}. "
                f"Charge Rs {order.amount}."
            )
            messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": task}]
            if self.saved:
                journal["messages"] = messages
        self._close_open_calls(messages)

        for _ in range(MAX_STEPS):
            reply = self.chat(messages)
            messages.append(reply)
            calls = reply.get("tool_calls") or []
            if not calls:
                messages.append({"role": "user", "content": "Use a tool, or call finish."})
            for call in calls:
                name, args, error = self._parse(call)
                if error:
                    result = {"error": error}
                elif name == "finish":
                    return args["status"]
                else:
                    try:
                        result = net.call(name, **args)
                    except NetworkError as e:
                        net.sleep(5)
                        result = {"error": str(e)}
                    except Refused as e:
                        result = {"error": str(e)}
                messages.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)}
                )
        return "no answer"

    @staticmethod
    def _parse(call: dict) -> tuple[str, dict, str | None]:
        name = call["function"]["name"]
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            return name, {}, "arguments were not valid JSON"
        if name not in ALLOWED:
            return name, {}, f"unknown tool {name}"
        schema = ALLOWED[name]
        if not isinstance(args, dict) or not set(schema["required"]) <= set(args):
            return name, {}, f"required arguments: {schema['required']}"
        if set(args) - set(schema["properties"]):
            return name, {}, f"allowed arguments: {list(schema['properties'])}"
        if name == "finish" and args["status"] not in ("done", "failed", "unsure"):
            return name, {}, "status must be done, failed or unsure"
        return name, args, None

    @staticmethod
    def _close_open_calls(messages: list[dict]) -> None:
        """After a restart, tell the model which calls have an unknown outcome."""
        answered = {m["tool_call_id"] for m in messages if m["role"] == "tool"}
        open_calls = [
            c["id"]
            for m in messages
            for c in (m.get("tool_calls") or [])
            if c["id"] not in answered
        ]
        note = json.dumps({"error": "power cut: this call may or may not have happened"})
        for call_id in open_calls:
            messages.append({"role": "tool", "tool_call_id": call_id, "content": note})
