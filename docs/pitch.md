# AIMUX — pitch

## Problem

Coding with Claude Code / Cursor / Aider gets expensive fast. The "right" model for any one task is rarely the most expensive one, but the UI nudges you toward picking one model up-front and sticking with it for everything — plans, refactors, reviews, one-line fixes. By the time you notice the bill, you've shipped 40 plans on Opus that Haiku would have handled.

## Solution

AIMUX is a terminal-native router that sits in front of `claude` / `opencode`. You type a task in natural language; AIMUX classifies it (review, debug, plan, implement, …), picks the cheapest viable model for that role, and hands control to the underlying TUI in a real PTY. Multi-step modes (`critic`, `consensus`, `plan-then-execute`) let one orchestration run mix a cheap planner with a strong executor and a cheap critic.

## How it works (3 bullets)

- **Capability-weighted scoring per workflow.** Models have a capability vector (reasoning, coding, debugging, review, …). Each workflow has its own weight matrix. The router scores all available models per task, penalizes cost in `cheap` mode and rewards capability in `strong` mode, then picks the top one.
- **Cooldowns + cross-tool fallback.** Rate limits, quota exhaustion, auth errors, and even mid-task permission auto-rejects from the underlying CLI are detected from exit codes and PTY output — no token reading. The router cools down the offending model/provider and retries on a different one, including switching tools (claude → opencode) when one auto-rejects an edit.
- **Cost transparency.** Every plan logs to `.aimux/sessions/plans.jsonl` with real token counts (from `claude -p --output-format=json` where available, estimates elsewhere). `aimux stats` shows per-mode savings vs a baseline single-strong-model run over your last 7 / 30 days.

## Diff vs alternatives

- **OpenRouter** is a paid API gateway. AIMUX is a local CLI router — your existing `claude` / `opencode` subscriptions stay in charge, AIMUX never proxies API calls, and credentials never leave the upstream tools.
- **Aider** is a coding agent talking directly to a model. AIMUX sits *in front of* agents like that — picks which one to use per workflow, hands control over.
- **Cline / Continue** are IDE-embedded coding agents. AIMUX is terminal-first and stays in the same shell session as the rest of your tooling.
- **Cursor** is an IDE with a single hard-coded backend. AIMUX is a CLI in front of multiple backends with cost-aware routing.

## Pricing model

Open source, MIT-licensed, free to run from a clone. Aim is to keep the core router OSS forever. A future hosted dashboard for teams (shared model lineups, aggregated savings dashboards, anomaly alerts on parser drift) is a possibility to explore once user numbers justify it — not yet on the roadmap.

## Current status

- Alpha. `0.1.0-alpha` is being prepared as the first public release.
- Unit + integration tests exist, but this should still be treated as experimental until CI is consistently green.
- Linux / macOS / WSL only (PTY + raw-mode picker need POSIX).
- Single-file source historically; partway through a refactor into a proper package (see `CONTRIBUTING.md` for the module map and remaining work).
- Real model adapters today: `claude` (Claude Code 2.x) and `opencode` (1.14.x). New adapters welcome.
