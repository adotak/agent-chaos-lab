"""Run LLM agents one order at a time, saving each so a stopped run can resume."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from .agents import Agent
from .chaos import Event, Profile
from .lab import HARMS, Trial, run_trial, summarize
from .llm import SETUP_ID
from .report import text_table


def load(path: Path, model: str, profile: str, seeds: Sequence[int]) -> list[Trial]:
    """Saved trials for this exact model, prompt, conditions and seeds."""
    if not path.exists():
        return []
    trials = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        same_setup = row.pop("model") == model and row.pop("setup") == SETUP_ID
        if same_setup and row["profile"] == profile and row["seed"] in seeds:
            row["harms"] = tuple(row["harms"])
            row["log"] = [Event(**e) for e in row["log"]]
            trials.append(Trial(**row))
    return trials


def compare(
    agents: list[Agent], profile: Profile, seeds: Sequence[int], model: str, path: Path
) -> None:
    """Give every agent the same orders, skipping any already saved."""
    path.parent.mkdir(parents=True, exist_ok=True)
    done = {(t.agent, t.seed) for t in load(path, model, profile.name, seeds)}
    for seed in seeds:
        for agent in agents:
            if (agent.name, seed) in done:
                continue
            trial = run_trial(agent, profile, seed)
            row = {"model": model, "setup": SETUP_ID, **asdict(trial)}
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            verdict = ", ".join(HARMS[h] for h in trial.harms) or "no harm"
            print(f"order {seed:<4}{agent.name:<15}{verdict}", file=sys.stderr, flush=True)


def breakdown(trials: list[Trial]) -> str:
    names = list(dict.fromkeys(t.agent for t in trials))
    summaries = [summarize([t for t in trials if t.agent == n]) for n in names]
    lines = [text_table(summaries), "", f"{'':<40}" + "".join(f"{n:>15}" for n in names)]
    for harm, label in HARMS.items():
        lines.append(f"{label:<40}" + "".join(f"{s.harms[harm]:>15}" for s in summaries))
    return "\n".join(lines)
