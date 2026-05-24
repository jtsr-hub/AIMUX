# Twitter / X thread

Tone: factual, mostly. Two moments of dry humor max. No hype, no emojis.
Threads of 5–8 tweets perform best — fewer feels rushed, more loses people.

## Tweet 1 (hook + gif)

```
my claude code bill kept creeping up because i kept reaching for opus on
tasks haiku would have handled.

so i built a terminal router that picks the model per workflow.

aimux. mit. alpha. linux/macos/wsl.
```

`<!-- nota: attach docs/images/comparison.gif as the media on this tweet. -->`

## Tweet 2

```
the trick is multi-step modes. critic mode runs cheap-executor →
cheap-critic → strong-synthesizer-only-if-the-critic-flags-issues.

catches more bugs than always-opus does, for ~1/4 the cost.
```

## Tweet 3

```
auth stays inside claude / opencode. aimux never reads tokens, never
proxies api calls. it just shells out and forwards through a real pty,
so the underlying tui works normally (confirmations, approval prompts,
edits).
```

## Tweet 4

```
the failure-classifier is the part i'm proudest of. exit code + stripped
output → "rate limit" / "weekly cap" / "auth error" / "permission auto-
rejected mid-task" / etc. each maps to a cooldown duration + a fallback
strategy. you never see "the tool just hung". you see "switching to
sonnet, claude is cooling down for 4h".
```

## Tweet 5

```
cost reporting is real-money, not estimates — when the underlying tool
emits structured json (claude -p --output-format=json) the input/output
tokens + total_cost_usd land in .aimux/sessions/plans.jsonl.

`aimux stats` shows per-mode savings vs always-opus over 7/30 days.
```

`<!-- nota: attach docs/images/comparison.png as media. -->`

## Tweet 6

```
install:

  git clone https://github.com/jtsr-hub/AIMUX
  cd AIMUX
  ./install.sh

three steps. five if you count "make sure claude is logged in".
```

## Tweet 7 (CTA)

```
github.com/jtsr-hub/AIMUX

prs welcome on tool adapters and parser robustness. especially want
aider + native ollama. yelling at me about why my classifier got
something wrong is also accepted contribution.
```

## Optional Tweet 8

If the thread is doing well, drop in:

```
the bit i didn't expect: setting `max_cost_usd_per_plan: 0.20` and
watching plans abort mid-flight is more useful as a "stop me from being
dumb" guardrail than as a cost cap. you notice when you're requesting
something more expensive than you thought.
```

## Posting notes

- Post the thread Tuesday or Wednesday, late morning US East.
- Don't quote-tweet your own thread to bump it. Reply to engaged
  comments instead.
- If someone asks "what makes this different from openrouter" — link the
  FAQ section of the README. Don't relitigate in 280 chars.
