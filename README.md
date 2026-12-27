# Agent Chaos Lab

Crash-test agents that book things and move money. What happens when the power
goes out halfway through a payment?

Each agent gets one order: **book one seat, charge once, and report honestly.**
The lab breaks the network and the power supply around it, then compares what
the agent *said* with what really *happened*.

```
       1s  call book             reply lost
      33s  call book             power cut after server acted
      33s  POWER CUT             agent loses its memory
    3633s  agent restarts        journal has: nothing
    3634s  call book             ok
    3635s  call charge           reply lost
    3667s  call charge           ok
    3667s  agent says            done
    3667s  true ledger           2 booking(s), 1 charge(s)

Verdict: Booked more than once
```

## Results

Share of orders where the agent did harm. 5,000 simulated orders per cell, seed 0.

| Agent | Design | bad-internet | load-shedding | worst-day |
|---|---|---:|---:|---:|
| `one-shot` | Any error means failure | 41.6% | 33.6% | 56.1% |
| `retry` | Retry on error | 40.9% | 33.6% | **62.1%** |
| `check-first` | Look up before every write | 20.8% | 2.3% | 19.6% |
| `keyed` | Idempotency key in memory | 0.1% | 33.6% | 33.1% |
| `journaled` | Idempotency key saved to disk first | 0.1% | 0.1% | 0.2% |
| `saga` | `journaled`, but cancels the order if it can't finish | 0.0% | 0.1% | **0.0%** |

What this shows:

- **On the worst day, plain retries did more harm than giving up.** A lost reply looks the same as a lost request.
- **Checking first is not enough.** A slow request can land after the check.
- **A key in memory dies with the power.** It must be saved *before* the first call.
- **`journaled` still isn't perfect.** It never doubled up or lied, but if it runs out of retries between booking and paying, a seat is left unpaid.
- **`saga` cleans up after itself.** Over 50,000 worst-day orders, unpaid seats fell from 86 to 29. In all 29, the agent's machine lost power six times and never came back, so no agent code could have helped. The next section fixes those.

Cancelling has a trap: a delayed charge can land *after* the cancel, so the customer
pays for nothing. Here the service closes a cancelled order for good and refuses late
requests. The agent also saves its decision to cancel before acting on it, so a power
cut can't send it back to booking.

Reproduce it: `chaoslab run --trials 5000`

### Releasing unpaid seats

`--hold HOURS` makes the ticket service release any seat still unpaid after that
long. Harm is then judged after the hold ends. Results for `saga` over 50,000
worst-day orders, where each power cut lasts an hour:

| Hold | Unpaid seats left | Orders completed perfectly |
|---|---:|---:|
| Never released | 29 | 99.4% |
| 24 hours | 0 | 99.4% |
| 2 hours | 0 | 93.5% |
| 15 minutes | 0 | **77.9%** |

- **Any hold removes the harm, but a short one loses sales.** With 15 minutes, seats are released while the agent is still waiting for the power to come back.
- **A hold must outlast the outage.** The cost of a long one is that an abandoned seat stays blocked until it ends.
- **The agent and the service both have a job.** `saga` frees a seat as soon as it gives up. The hold covers agents that never come back.
- **A hold doesn't fix bad retries.** With 24 hours, `retry` still did harm on 62.0% of 5,000 worst-day orders.

Try it: `chaoslab replay saga worst-day 2545 --hold 24`

## Quick start

Python 3.10+, no dependencies.

```bash
pip install -e ".[dev]"
chaoslab run --trials 1000 --out results   # table, results.json, report.html
chaoslab replay keyed worst-day 6          # one order, step by step
pytest
```

The same seed always gives the same story for the built-in agents.

## Test a real LLM

Works with any OpenAI-compatible API that supports tool calling. Set three
environment variables, then run the comparison:

| Variable | Value |
|---|---|
| `CHAOSLAB_API_KEY` | Your key |
| `CHAOSLAB_MODEL` | The model's name |
| `CHAOSLAB_BASE_URL` | The provider's base URL. Default: `https://api.openai.com/v1` |

```bash
chaoslab llm --trials 20
```

`llm` forgets everything on a power cut; `llm-journaled` keeps its conversation.
Both face the same faults on the same orders. Each order makes several model
calls, which may cost money.

Every finished order is saved to `results/llm/trials.jsonl`. If you hit a rate
limit, run the same command again to continue. LLM runs are not repeatable,
because the model itself varies, and 20 orders give wide intervals.

The LLM agent is tested against a fake model. **No real-model results are
published here yet.**

## How it works

```
agent  -->  chaos network  -->  ticket service (true ledger)
  |          drops, delays,            |
  |          repeats, power cuts       |
  +----- what it said ---> audit <-----+ what happened
```

| File | Job |
|---|---|
| `world.py` | Virtual clock and ticket service |
| `chaos.py` | Fault types and fault rates |
| `agents.py` | The six built-in agents |
| `llm.py`, `llm_compare.py` | LLM tool loop, and the resumable comparison |
| `lab.py` | Trials, audit, confidence intervals |
| `report.py`, `cli.py` | Output and command line |

**Harm** means any of: booked twice, charged twice, charged with no seat, seat
with no charge, said "done" when it wasn't, or said "failed" when something went
through. Saying "unsure" is honest and is not harm by itself.

## Add your own agent

Write a class with `name`, `idea` and `run(order, net, journal, rng)`, then add it
to `AGENTS` in `agents.py`. Use `net.call(...)` for tools and `journal` for
anything that must survive a power cut.

## Limits

- Fault rates are chosen to stress agents, not measured from real networks. Compare agents with each other; don't read the numbers as real-world failure rates.
- Saving to the journal always works here. Real disks can fail mid-write.
- The service honours idempotency keys forever. Real ones often expire.
- Harm counts the final state, so a seat blocked for 24 hours and then released counts as no harm.
- Cancelling always refunds in full and at once. Real refunds are slower and can fail.
- Only `saga` can cancel. The LLM agents don't have a cancel tool yet.
- There is one order at a time, with no competition for seats.
