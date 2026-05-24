# Security Policy

## Scope

AIMUX is a router/launcher. It does **not** read, store, or manage authentication credentials. All credential handling stays inside the launched tools (`claude`, `opencode`, future others), which keep their own auth state outside the AIMUX install directory (typically `~/.claude/` and `~/.local/share/opencode/auth.json`).

## What AIMUX does write to disk

- `<install>/.aimux/config.yaml` — your personal config (gitignored by default).
- `<install>/.aimux/cache/` — model discovery cache, cooldown state.
- `<install>/.aimux/sessions/` — input history, last-run state.
- `<install>/.aimux/contexts/<project_slug>/context.md` — per-project notes and activity log.
- `<install>/.aimux/runs/<project_slug>/<timestamp>/` — per-run logs, prompts, transcripts.

None of these should ever contain API keys or OAuth tokens. The context collector explicitly skips files with names matching `*auth*`, `*token*`, `*credential*`, `*secret*`, `.env*`, `*.pem`, `*.key`.

## What AIMUX does NOT do

- It does not invoke `git config` or modify your git settings.
- It does not execute model-generated shell commands automatically.
- It does not bypass the launched tool's permission model unless you've opted in via `tool_env` / `tool_extra_args`. The built-in defaults *do* pass `--dangerously-skip-permissions` to `claude` and `opencode run` to avoid mid-task interruptions; disable in your config if you prefer interactive approval per edit.

## Reporting a vulnerability

If you find a security issue:

1. **Do not open a public issue.**
2. Email the maintainer at the address listed on the GitHub organization profile (`@jtsr-hub`).
3. Include reproduction steps, AIMUX version, and the upstream tool versions you tested against.

Reasonable disclosure timelines apply: acknowledgement within 7 days, fix or mitigation within 30 days for high-severity issues.

## Best practices for users

- Never put real API keys in `tool_env` values that you commit. If you need to, use environment variables in your shell instead and reference them in `tool_env` via `${VAR}` patterns at runtime.
- Audit the activity log in `.aimux/contexts/<slug>/context.md` before sharing it — your prompts can contain sensitive context.
- Keep `.aimux/config.yaml` out of source control (the shipped `.gitignore` excludes it; do not whitelist it).
