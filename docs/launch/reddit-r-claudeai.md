# Reddit — r/ClaudeAI

**Title** (≤300 chars):

```
I built a CLI router for Claude Code that picks Haiku/Sonnet/Opus per task type — and shows me my real bill
```

**Flair**: Coding / Tools (whichever the sub currently has — they shuffle)

**Body**:

```text
The pattern I kept falling into: open Claude Code, pick Opus, ask it to
review a 20-line diff. Repeat 30 times in an afternoon, look at the
weekly usage email, wince.

I built a terminal wrapper called AIMUX that fixes that for me. It's open
source, MIT, runs on top of `claude` (and optionally `opencode`).

The workflow:

1. You type something in natural language.
2. AIMUX classifies it (review / debug / plan / implement / architecture /
   summarize). Rule-based — fast and auditable.
3. It picks the cheapest model that scores well for that workflow from
   your configured lineup. Capability vector × workflow weight × cost
   penalty. Cooldowns + cross-tool fallback if anything fails.
4. It launches Claude Code in a real PTY, pastes the (optionally
   rewritten) prompt, and you interact normally.

The fun part: multi-step modes.

- `critic` runs cheap-executor → cheap-critic → strong-synthesizer-if-the-
  critic-flags-issues. Catches more bugs than a single strong-model run
  for less money.
- `consensus` runs N executors in parallel for high-stakes tasks.
- `plan-then-execute` uses a cheap planner to draft a plan that a strong
  executor then follows.

`aimux stats` then shows real $ savings vs the baseline of always-Opus.
<!-- nota: insert link to your real stats screenshot here -->

Auth stays inside Claude Code — AIMUX never reads or stores tokens, never
makes API calls itself. It detects rate limits / weekly limits / auth
errors from the output and cools down the provider, falls back to another
one (or another tool if you have opencode installed too).

Linux / macOS / WSL only. `git clone` → `./install.sh` → `aimux`.

GitHub: <link>
Demo gif: <link>

Happy to answer questions or take PRs. Curious what other people do to
keep their Claude bill from drifting upward.
```

## Notes

- r/ClaudeAI is more casual than HN. First person, "I built X", show the
  pain point, link to demo gif up front.
- Don't make claims about specific savings numbers — let the gif do the
  talking, and let people who try it tweet their own.
- If you cross-post to r/programming or r/coding, retitle to drop the
  "Claude" framing and emphasize "multi-model AI orchestrator".
