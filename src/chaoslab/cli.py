"""Command line: `chaoslab run`, `chaoslab replay`, `chaoslab llm`."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .agents import AGENTS
from .chaos import PROFILES
from .lab import experiment, run_trial
from .llm import LLMAgent, LLMError
from .llm_compare import breakdown, compare, load
from .report import text_table, timeline, to_html, to_json

ALL_AGENTS = {**AGENTS, **{a.name: a for a in (LLMAgent(False), LLMAgent(True))}}


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def hours(text: str) -> float:
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be more than 0")
    return value * 3600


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

    for command in (run, replay):
        command.add_argument(
            "--hold",
            type=hours,
            metavar="HOURS",
            help="release a seat that is still unpaid after this long (default: never)",
        )

    llm = sub.add_parser("llm", help="compare a real LLM with and without saved memory")
    llm.add_argument("--trials", type=positive, default=20, help="orders per agent")
    llm.add_argument("--seed", type=int, default=0)
    llm.add_argument("--profile", choices=PROFILES, default="worst-day")
    llm.add_argument("--out", type=Path, default=Path("results/llm"))
    return parser


def run_llm(args: argparse.Namespace) -> int:
    model = os.environ.get("CHAOSLAB_MODEL", "")
    path = args.out / "trials.jsonl"
    seeds = range(args.seed, args.seed + args.trials)
    agents = [LLMAgent(False), LLMAgent(True)]
    error = None
    try:
        compare(agents, PROFILES[args.profile], seeds, model, path)
    except (LLMError, KeyboardInterrupt) as e:
        error = str(e) or "stopped by you"

    trials = load(path, model, args.profile, seeds)
    # Only count orders both agents finished, so they faced the same faults.
    seen = [{t.seed for t in trials if t.agent == a.name} for a in agents]
    paired = [t for t in trials if t.seed in seen[0] & seen[1]]
    if paired:
        print(f"\n{model}, {args.profile}, {len(paired) // 2} orders each\n")
        print(breakdown(paired))
        print(f"\nEvery order is saved step by step in {path}")
    if error:
        print(f"\nerror: {error}", file=sys.stderr)
        print("Finished orders are saved. Run the same command to continue.", file=sys.stderr)
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "llm":
        return run_llm(args)
    try:
        if args.command == "replay":
            agent, profile = ALL_AGENTS[args.agent], PROFILES[args.profile]
            print(timeline(run_trial(agent, profile, args.seed, hold_seconds=args.hold)))
            return 0

        agents = [ALL_AGENTS[a] for a in dict.fromkeys(args.agents)]
        profiles = [PROFILES[p] for p in dict.fromkeys(args.profiles)]
        results = experiment(agents, profiles, args.trials, args.seed, args.hold)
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
            example = run_trial(
                AGENTS[worst.agent],
                PROFILES[worst.profile],
                worst.example_seed,
                hold_seconds=args.hold,
            )
        ideas = {a.name: a.idea for a in agents}
        (args.out / "report.html").write_text(
            to_html(results, ideas, example, args.seed, args.hold), encoding="utf-8"
        )
        (args.out / "results.json").write_text(to_json(results, args.seed, args.hold), encoding="utf-8")
        print(f"\nSaved {args.out / 'report.html'} and {args.out / 'results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
