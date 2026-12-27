import json

import pytest

from chaoslab.cli import main


def test_run_writes_a_report(tmp_path, capsys):
    assert main(["run", "--trials", "50", "--out", str(tmp_path)]) == 0
    assert "journaled" in capsys.readouterr().out
    assert len(json.loads((tmp_path / "results.json").read_text())["results"]) == 24
    assert "One run that went wrong" in (tmp_path / "report.html").read_text()


def test_replay_tells_the_story(capsys):
    main(["replay", "keyed", "worst-day", "6"])
    out = capsys.readouterr().out
    assert "POWER CUT" in out and "Verdict: Booked more than once" in out


def test_zero_trials_is_refused():
    with pytest.raises(SystemExit):
        main(["run", "--trials", "0"])


def test_llm_without_a_key_explains_itself(monkeypatch, capsys):
    monkeypatch.delenv("CHAOSLAB_API_KEY", raising=False)
    assert main(["replay", "llm", "calm", "1"]) == 2
    assert "CHAOSLAB_API_KEY" in capsys.readouterr().err
