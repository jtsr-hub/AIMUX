# HN — author first comment

Post this as the FIRST top-level comment (or reply to your own submission)
within ~2 minutes of submitting. Gives extra technical context for people
who want it without bloating the post body.

```text
A bit more technical detail for anyone curious:

Stack: single-file Python (~9k lines, partway through a refactor into a
proper package — see CONTRIBUTING.md for the module map). PyYAML + Rich +
Textual. No service dependencies. The wrapper never makes API calls itself —
everything goes through `claude` / `opencode` as subprocesses, in a real
PTY so the tool's confirmations, approval prompts, and TUI work normally.

Design decisions worth calling out:

- I picked PTY launching over stdin/stdout piping because the underlying
  TUIs (claude in TUI mode, opencode) need terminal control. The downside
  is that capturing perfect transcripts is best-effort; the upside is the
  tool feels exactly like running `claude` directly, just with an upfront
  pick + a fallback when things go wrong.

- Auth via the subjacent CLI, never via tokens. AIMUX inspects exit codes
  + stripped output to detect rate limits, auth failures, "you're out of
  weekly tokens", and even the mid-task permission auto-rejects opencode
  does. It never reads token files. Tradeoff: when the upstream CLI
  changes its error copy, AIMUX may classify wrong until the patterns
  catch up. The new `aimux doctor --recent-failures` surfaces the last 10
  failures with cause so you can correlate to a CLI version bump.

- Cost reporting uses `claude -p --output-format=json` where available
  (real input_tokens / output_tokens / total_cost_usd). For tools that
  don't emit structured JSON, AIMUX falls back to chars/4 estimation + a
  local pricing table. The parser is intentionally defensive — when the
  Claude Code envelope drifts between releases, it logs ONE warning to
  stderr and continues with the cleanly-extracted parts instead of
  crashing.

Known limitations:

- Linux/macOS/WSL only. Windows native is not on the roadmap.
- The rule-based intent classifier is intentionally simple. Worked better
  in practice than an LLM-based classifier for routing purposes (latency
  + cost) and stays auditable.
- The single-file architecture is in the process of being unpacked into a
  proper package. Production CLI behaviour is identical; new contributors
  should look at the package modules (aimux/config/, aimux/cooldowns/,
  aimux/routing/, aimux/workflow/, …) rather than `_monolith.py`.

What's next: extracting the remaining orchestrator + TUI pieces out of
`_monolith.py`, an `auto` recommender that's less keyword-driven, a
dashboard for multi-machine usage. Open to contributors — especially for
new tool adapters and parser-robustness PRs.

Repo: <link>
```

<!-- nota: substitute <link> with the actual repo URL when posting. -->
