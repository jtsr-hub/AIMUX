# AIMUX cost comparison — always-Opus vs auto-mode

This is a static side-by-side computed from AIMUX's own pricing model
(`aimux/orchestrator/budgets.py:_MODEL_PRICING_HINTS`). The numbers come
from a synthetic 20-task workload covering the typical mix a developer
runs in a fortnight; you can regenerate the exact data with:

```bash
python3 demos/scripts/generate_demo_data.py
aimux stats
```

The synthetic dataset uses real per-1M-token rates (Opus $30, Sonnet $9,
Haiku $0.75) and realistic token counts (review ~10K, debug ~8K, summarize
~6K, architecture ~17K).

## The task mix (14 days)

| Tasks | Workflow | Complexity |
|---|---|---|
| 8 | `review my latest changes` | medium |
| 5 | `fix the failing tests` | medium |
| 4 | `summarize this repo` | light |
| 3 | `think deeply about the database architecture` | heavy |

## Scenario A — always-Opus (the lazy default)

User reaches for `claude --model opus` every time, single mode:

```
 8 × review        × $0.30  =  $2.40
 5 × debug         × $0.24  =  $1.20
 4 × summarize     × $0.18  =  $0.72
 3 × architecture  × $0.51  =  $1.53
                          -------
                 total =   $5.85
```

Average latency per task: ~7s. Average cost per task: $0.29.

## Scenario B — AIMUX auto-mode (cost-aware routing)

`/mode auto` picks the right shape per workflow:

| Workflow | Mode picked | Why |
|---|---|---|
| `review`       | **critic** (sonnet executor + haiku critic + 25% sonnet revise) | Sonnet is plenty for review; Haiku is plenty for "did the executor get it right?". Escalate only on revise. |
| `debug`        | **single sonnet** | Failing-test reads don't need Opus reasoning. Sonnet is fine. |
| `summarize`    | **single haiku**  | Cheapest model, 40× less than Opus, output indistinguishable for a 5-line summary. |
| `architecture` | **plan-then-execute** (haiku planner + opus executor) | Architecture genuinely needs Opus on the executor step. We save only on the planner. |

Real spending recorded in `.aimux/sessions/plans.jsonl`:

```
┌─ Aimux Stats ─────────────────────────────────────────────────────────────┐
│ plans logged: 20    file: .aimux/sessions/plans.jsonl                     │
│   last 7d:  10 run(s), spent ~$1.5930  vs baseline ~$3.0600  ⇒ saved 48%  │
│   last 30d: 20 run(s), spent ~$2.7435  vs baseline ~$5.8500  ⇒ saved 53%  │
└───────────────────────────────────────────────────────────────────────────┘

┌─ Per-mode breakdown ──────────────────────────────────────────────────────┐
│   single             runs=9   avg $0.0420/run  avg saved 80% per run      │
│   critic             runs=8   avg $0.1028/run  avg saved 66% per run      │
│   plan-then-execute  runs=3   avg $0.5145/run  avg saved -1% per run      │
└───────────────────────────────────────────────────────────────────────────┘
```

## Headline

```
  always-Opus would have cost:   $5.85
  AIMUX auto-mode actual:        $2.74
  saved over 14 days:            $3.11  (53%)
```

Extrapolated to a typical 250-working-day year that's **~$56 saved per
developer / year** on this specific workload mix. With heavier usage (say
40 tasks/week instead of 10), savings scale linearly to **~$220/year**.

## What this is NOT claiming

- **No quality regression measurement.** This compares cost only. Whether
  the critic-mode review is "as good as" the always-Opus review is a
  subjective judgement; AIMUX's bet is that for routine workflows the
  difference is unmeasurable, and the cost gap matters more.
- **Architecture still uses Opus.** Plan-then-execute saves ~$0 on
  architecture tasks because the executor genuinely needs the strong
  model. The 53% global saving comes from review/debug/summarize.
- **YMMV.** If you run a lot of architecture and almost no summarization,
  your numbers will be smaller. If you run a lot of summarize/debug, they
  will be larger. The math is reproducible — generate your own snapshot
  with `aimux stats` after 1-2 weeks of real usage.

## How to read this in your own data

After a week of real usage:

```bash
aimux stats             # global + per-mode breakdown
aimux stats --days 7    # last 7 days only (when implemented)
```

The `baseline_cost_usd` field in each `plans.jsonl` row is what Opus
single-mode WOULD have cost — that's the "what if always-Opus" baseline
you're comparing against.
