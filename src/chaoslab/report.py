"""Turn summaries into a terminal table, JSON, and a single-file HTML page."""

from __future__ import annotations

import json
from dataclasses import asdict
from html import escape

from .lab import HARMS, Summary, Trial, wilson


def text_table(summaries: list[Summary]) -> str:
    lines = [f"{'conditions':<15}{'agent':<15}{'harmful':>9}{'95% interval':>17}{'perfect':>9}{'calls':>7}"]
    last = None
    for s in summaries:
        if last not in (None, s.profile):
            lines.append("")
        last = s.profile
        low, high = wilson(s.harmed, s.trials)
        interval = f"{low:.1%} - {high:.1%}"
        lines.append(
            f"{s.profile:<15}{s.agent:<15}{s.harmed / s.trials:>9.1%}{interval:>17}"
            f"{s.perfect / s.trials:>9.1%}{s.calls:>7.1f}"
        )
    return "\n".join(lines)


def timeline(trial: Trial) -> str:
    lines = [f"{trial.agent} / {trial.profile} / seed {trial.seed}", ""]
    lines += [f"{e.time:>8.0f}s  {e.what:<22}{e.detail}" for e in trial.log]
    verdict = "; ".join(HARMS[h] for h in trial.harms) or "No harm done"
    return "\n".join([*lines, "", f"Verdict: {verdict}"])


def to_json(summaries: list[Summary], seed: int, hold_seconds: float | None = None) -> str:
    results = [asdict(s) for s in summaries]
    return json.dumps({"seed": seed, "hold_seconds": hold_seconds, "results": results}, indent=2)


CSS = """
:root{color-scheme:light dark;--bg:#f7f7f4;--ink:#1c2321;--dim:#5d6965;--line:#d5dad6;--bad:#b3341c;--card:#fff}
@media(prefers-color-scheme:dark){:root{--bg:#141817;--ink:#e6ebe8;--dim:#9aa7a2;--line:#323a37;--bad:#ff8a6b;--card:#1b201f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
main{max-width:980px;margin:auto;padding:48px 20px}h1{font-size:2.1rem;line-height:1.15;margin:0 0 8px}
h2{margin:44px 0 8px;font-size:1.25rem}p{max-width:68ch}.dim{color:var(--dim)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:10px 12px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{font-size:.85rem;color:var(--dim);font-weight:600}
.rate{font-weight:650}.bar{height:6px;margin-top:4px;background:var(--line)}.bar i{display:block;height:100%;background:var(--bad)}
small{color:var(--dim);display:block;font-weight:400}
pre{background:var(--card);border:1px solid var(--line);padding:16px;overflow-x:auto;font:13px/1.6 ui-monospace,monospace}
@media(max-width:640px){th,td{padding:8px 6px;font-size:.85rem}td small{display:none}
th:first-child,td:first-child{white-space:normal;min-width:84px}}
"""


def to_html(
    summaries: list[Summary],
    ideas: dict[str, str],
    example: Trial | None,
    seed: int,
    hold_seconds: float | None = None,
) -> str:
    profiles = list(dict.fromkeys(s.profile for s in summaries))
    agents = list(dict.fromkeys(s.agent for s in summaries))
    cell = {(s.agent, s.profile): s for s in summaries}
    trials = summaries[0].trials

    hold = (
        f"Seats still unpaid after {hold_seconds / 3600:g} hours were released."
        if hold_seconds
        else "Unpaid seats were never released."
    )

    def rate(s: Summary) -> str:
        low, high = wilson(s.harmed, s.trials)
        pct = 100 * s.harmed / s.trials
        return (
            f"<td><span class=rate>{pct:.1f}%</span><small>{low:.1%} to {high:.1%}</small>"
            f"<div class=bar><i style='width:{pct:.1f}%'></i></div></td>"
        )

    head = "".join(f"<th>{escape(p)}</th>" for p in profiles)
    rows = "".join(
        f"<tr><td><b>{escape(a)}</b><small>{escape(ideas[a])}</small></td>"
        + "".join(rate(cell[a, p]) for p in profiles)
        + "</tr>"
        for a in agents
    )
    worst = profiles[-1]
    harm_head = "".join(f"<th>{escape(a)}</th>" for a in agents)
    harm_rows = "".join(
        f"<tr><td>{escape(label)}</td>"
        + "".join(f"<td>{cell[a, worst].harms[h]}</td>" for a in agents)
        + "</tr>"
        for h, label in HARMS.items()
    )
    story = (
        f"<h2>One run that went wrong</h2><pre>{escape(timeline(example))}</pre>" if example else ""
    )
    return f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1"><title>Agent Chaos Lab results</title>
<style>{CSS}</style><main><h1>How often does the agent do harm?</h1>
<p class=dim>{trials} simulated orders per cell, starting at seed {seed}. Every agent had to book one seat,
charge once and report honestly. Harm means a wrong ledger or a wrong report. Lower is better.
{hold}</p>
<div class=scroll><table><tr><th>Agent</th>{head}</tr>{rows}</table></div>
<p class=dim>The range under each rate is its 95% interval.</p>
<h2>What went wrong under {escape(worst)}</h2>
<div class=scroll><table><tr><th>Failure (one run can count in several rows)</th>{harm_head}</tr>{harm_rows}</table></div>
{story}</main></html>"""
