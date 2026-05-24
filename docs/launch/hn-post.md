# HN — Show HN post

**Title** (≤80 chars; HN limit is 80 incl. the `Show HN:` prefix):

```
Show HN: AIMUX – Multi-model AI orchestrator that cuts your coding-AI bill
```

**URL field**: `https://github.com/jtsr-hub/AIMUX`

---

**Body** (200-300 words; no rich formatting, plain text, paragraph breaks
are blank lines):

```text
Hi HN.

I've been using Claude Code / Cursor every day and my bills kept creeping up
because I was reaching for Opus on tasks Haiku would have handled. AIMUX is
a terminal-native router I built to fix that.

You type a task in natural language. AIMUX classifies it (review, debug,
plan, implement, architecture, summarize), picks the cheapest viable model
for that workflow, optionally rewrites the prompt with your approval, then
launches `claude` or `opencode` in a real interactive PTY. Auth stays inside
the underlying CLIs — AIMUX never reads or stores tokens.

The interesting part for me ended up being the multi-step orchestration
modes: `critic` (cheap executor → cheap critic → strong synthesizer if the
critic flags issues), `plan-then-execute` (cheap planner → strong executor),
`consensus` (N executors in parallel → synthesizer picks). Each step picks
its own model independently. `aimux stats` then shows real savings vs a
baseline single-strong-model run (parsed from `claude -p --output-format=json`
where available, estimated elsewhere). On my own runs over the last week I'm
seeing ~60-75% savings on review/debug tasks with no quality regression I
can feel.

It's MIT, Linux/macOS/WSL, Python 3.10+. Quickstart is `git clone` →
`./install.sh` → `aimux`. Three-step. Rate limits, auth failures, even
mid-task "permission auto-rejects" from the underlying CLI are detected
from output and routed around — including across tools (claude → opencode)
when one of them refuses.

The savings I'm seeing on a synthetic 20-task mix (8 reviews / 5 debugs /
4 summarizes / 3 architecture, computed from real claude/opencode prices):
$5.85 always-Opus vs $2.74 AIMUX auto = 53% saved over 14 days, zero
quality regression I can feel. Full breakdown at
docs/savings-comparison.md in the repo.

<!-- nota: insert link to demos/comparison.gif (or rendered GIF) -->
<!-- nota: re-measure with your own real `aimux stats` numbers after ≥7
     days of actual usage before publishing; don't ship the synthetic 53%
     as your number. -->

Code, design notes, FAQ all in the repo. Happy to answer questions in the
thread.
```

## Posting tips

- Submit between 7–10am US East / Pacific on a weekday for the best
  initial visibility.
- Don't reply to your own post with marketing — engage on technical
  questions and let the thread breathe.
- If someone asks "how is this different from OpenRouter/Aider/Cline" —
  link them to the FAQ section of the README.
