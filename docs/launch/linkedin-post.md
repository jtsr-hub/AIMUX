# LinkedIn post

LinkedIn engagement comes from story — what you learned building, not what
the product does. Lead with the lesson, mention the product once at the end.

```text
Three things I learned building a CLI router for coding-AI tools:

1. The hardest problem wasn't the routing. It was the failure detection.
   When `claude` returns "Claude usage limit reached; try again later" vs
   "rate limited, retry in 30s" vs "out of credits" — those need three
   different cooldown durations and three different fallback strategies.
   Getting that wrong = a wrapper that silently does the wrong thing.
   Getting that right took more regex than I'm proud to admit.

2. Cost transparency changes user behaviour more than cost optimization
   does. I built AIMUX to pick the cheapest model that fits a workflow.
   But the feature people end up using most is the per-plan cost cap
   (`max_cost_usd_per_plan: 0.20`) — because it surfaces "wait, this thing
   I asked for is going to cost 80 cents?" as a confirmation prompt
   instead of as a line item at month-end. Optimization is invisible.
   Friction at the right moment isn't.

3. Single-file Python is criminally underrated for tools like this. Most
   "router" projects in this space ship as 30-file frameworks. AIMUX
   started as one 9k-line file. That made it weirdly easy to navigate
   ("just grep for the function name") and easy for contributors to grok
   in one read. The package refactor I'm partway through is happening
   because of test ergonomics, not because the single file was a real
   problem.

AIMUX is open source (MIT), routes between Claude Code, OpenCode, and
whatever else speaks the same shape. Cost-aware multi-step orchestration
(critic / consensus / plan-then-execute modes) with real cost reporting
parsed from the underlying tool's structured output. Linux / macOS / WSL.

Github: <link>

If you've built or are building something in this space, I'd love to
compare notes — especially on failure classification.
```

## Posting notes

- Single image attachment (the stats screenshot) at the bottom of the
  post if you have one. LinkedIn does NOT show inline images in the
  feed reliably, so use a single hero image.
- Don't use hashtags more than 3. `#opensource #ai #developertools` is
  the limit.
- Post Tuesday or Wednesday, late morning your time zone.
- Engage with thoughtful comments in the first hour; the algorithm
  rewards that.
