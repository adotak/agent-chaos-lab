import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from chaoslab import llm
from chaoslab.cli import main


@pytest.fixture
def api(monkeypatch):
    """A tiny local model API. `api.plan` holds status codes to return first."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.requests += 1
            status = server.plan.pop(0) if server.plan else 200
            tools_used = [m for m in body["messages"] if m["role"] == "tool"]
            ok = [m for m in tools_used if "_id" in m["content"]]
            step = [
                ("book", {"order_ref": "o"}),
                ("charge", {"order_ref": "o", "amount": 1500}),
                ("finish", {"status": "done"}),
            ][min(len(ok), 2)]
            function = {"name": step[0], "arguments": json.dumps(step[1])}
            call = {"id": f"c{server.requests}", "type": "function", "function": function}
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
            data = json.dumps({"choices": [{"message": message}]}).encode()
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", server.retry_after)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.requests, server.plan, server.retry_after = 0, [], "0"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("CHAOSLAB_API_KEY", "test")
    monkeypatch.setenv("CHAOSLAB_MODEL", "fake")
    monkeypatch.setenv("CHAOSLAB_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1/")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    yield server
    server.shutdown()


def go(tmp_path, *extra):
    return main(["llm", "--trials", "3", "--out", str(tmp_path), *extra])


def test_full_run_then_rerun_asks_the_model_nothing(api, tmp_path, capsys):
    assert go(tmp_path) == 0
    used = api.requests
    assert "3 orders each" in capsys.readouterr().out
    assert go(tmp_path) == 0
    assert api.requests == used


def test_short_rate_limit_is_waited_out(api, tmp_path):
    api.plan = [429, 503]
    llm_sleep, llm.time.sleep = llm.time.sleep, lambda s: None
    try:
        assert go(tmp_path, "--profile", "calm") == 0
    finally:
        llm.time.sleep = llm_sleep


def test_daily_limit_keeps_finished_orders_and_resumes(api, tmp_path, capsys):
    api.retry_after = "9999"
    api.plan = [200] * 6 + [429]  # two finished orders, then the limit
    assert go(tmp_path, "--profile", "calm") == 2
    captured = capsys.readouterr()
    assert "1 orders each" in captured.out and "Run the same command" in captured.err
    assert go(tmp_path, "--profile", "calm") == 0
    assert "3 orders each" in capsys.readouterr().out


def test_bad_key_stops_immediately(api, tmp_path, capsys):
    api.plan = [401]
    assert go(tmp_path) == 2
    assert api.requests == 1 and "401" in capsys.readouterr().err


def test_results_from_another_model_are_not_mixed_in(api, tmp_path, monkeypatch):
    go(tmp_path, "--profile", "calm")
    used = api.requests
    monkeypatch.setenv("CHAOSLAB_MODEL", "other")
    go(tmp_path, "--profile", "calm")
    assert api.requests == 2 * used
