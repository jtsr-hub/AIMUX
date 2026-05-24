# Changelog

All notable changes to AIMUX are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0-alpha] - 2026-05-17

Initial public alpha release.

### Added
- Interactive shell-first launcher (`aimux`) that classifies your task,
  selects a model, and launches the right CLI (Claude Code, OpenCode, …)
  inside a PTY.
- Capability-based model scoring per workflow (`review`, `debug`, `plan`,
  `implement`, `architecture`, `summarize`) with `cheap`/`balanced`/`strong`
  modes and per-provider cooldowns.
- Real model discovery via `opencode models --verbose` with metadata-driven
  cost/latency/capability inference (`/models refresh`).
- Interactive model picker (`/models picker`) — arrow keys, space toggle,
  enter to save.
- LLM-as-judge capability scoring (`/models judge`) using a cheap judge
  model to rate discovered models on 8 capability axes.
- Auth status and login wrappers (`/auth`, `/auth login <provider>`,
  `/auth logout <provider>`) over `claude auth` and `opencode providers`,
  with raw-command fallback if the CLI surface changes.
- Per-project context system: `aimux init` scaffolds a per-project
  context file (auto-filled by a project analysis call), and every prompt
  appends a timestamped activity entry. Centralized under
  `<install>/.aimux/contexts/<project_slug>/context.md`.
- Live slash-command autocomplete in the interactive prompt with colored
  dropdown, match highlight, cursor movement, and history navigation.
- Prompt refinement powered by a real model with mandatory approval
  (`y`/`n`/`e`/`r`) by default; opens `$EDITOR` for inline edits.
- Continuation fallback: when `/c` fails on a tool's permission
  auto-reject, the work continues on a different tool with the previous
  transcript injected as context.
- Built-in tool wrappers ship with safe defaults:
  `--dangerously-skip-permissions` for `claude` and `opencode run` to
  avoid mid-task auto-rejects in non-interactive mode.
- Persistent input history (`.aimux/sessions/input_history`) and
  `LAST_RUN_STATE` (`.aimux/sessions/last_run.json`) so `/c` survives
  restarts.

### UI
- Welcome splash on entry (Textual-based): centered ANSI Shadow banner,
  subtitle, command hints (`/help · /init · /models picker · /auth ·
  /dry-run · /exit`), and a centered input field for the first prompt.
  Esc or empty submit skips into the normal interactive loop. Gracefully
  falls back if `textual` is not installed.

### Notes
- This is an alpha release. CLI surfaces of upstream tools (`claude`,
  `opencode`) evolve; AIMUX's parsing layers may need updates when those
  change. PRs welcome.
- A deeper UI revamp (Textual-driven interactive loop with resize-aware
  panels, smooth transitions, and persistent status bar) is planned for
  0.2.0. The 0.1.0 loop keeps the proven Rich + raw-mode dropdown.
