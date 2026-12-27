"""Command line: `chaoslab run`, `chaoslab replay`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agents import AGENTS
from .chaos import PROFILES
from .lab import experiment, run_trial
from .llm import LLMAgent, LLMError
from .report import text_table, timeline, to_html, to_json

ALL_AGENTS = {**AGENTS, **{a.name: a for a in (LLMAgent(False), LLMAgent(True))}}


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chaoslab", description="Crash-test AI agents.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run every agent under every condition")
    run.add_argument("--trials", type=positive, default=1000, help="orders per agent and condition")
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--agents", nargs="+", choices=ALL_AGENTS, default=list(AGENTS))
    run.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    run.add_argument("--out", type=Path, help="folder for report.html and results.json")

    replay = sub.add_parser("replay", help="show one order step by step")
    replay.add_argument("agent", choices=ALL_AGENTS)
    replay.add_argument("profile", choices=PROFILES)
    replay.add_argument("seed", type=int)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "replay":
            print(timeline(run_trial(ALL_AGENTS[args.agent], PROFILES[args.profile], args.seed)))
            return 0

        agents = [ALL_AGENTS[a] for a in dict.fromkeys(args.agents)]
        profiles = [PROFILES[p] for p in dict.fromkeys(args.profiles)]
        results = experiment(agents, profiles, args.trials, args.seed)
    except LLMError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    print(text_table(results))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        example = None
        # LLM runs cost money and differ each time, so only replay simulated agents.
        bad = [s for s in results if s.agent in AGENTS and s.example_seed is not None]
        if bad:
            worst = max(bad, key=lambda s: s.harmed)
            example = run_trial(AGENTS[worst.agent], PROFILES[worst.profile], worst.example_seed)
        ideas = {a.name: a.idea for a in agents}
        (args.out / "report.html").write_text(
            to_html(results, ideas, example, args.seed), encoding="utf-8"
        )
        (args.out / "results.json").write_text(to_json(results, args.seed), encoding="utf-8")
        print(f"\nSaved {args.out / 'report.html'} and {args.out / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
