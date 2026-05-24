# AIMUX Setup Guide

This guide explains how to set up AIMUX safely with Claude Code, OpenCode, OpenAI OAuth, DeepSeek API tokens, and other providers managed by upstream tools.

## Important Security Model

AIMUX is a local router and launcher. It does not proxy API calls and does not read provider credentials.

Your credentials stay where the upstream tools keep them:

- Claude Code auth stays with Claude Code.
- OpenCode auth stays with OpenCode.
- OpenAI OAuth configured through OpenCode stays with OpenCode.
- DeepSeek tokens configured through OpenCode or your shell stay outside AIMUX.

AIMUX only stores local routing state, run metadata, prompt templates, cooldowns, and logs under `.aimux/`.

## Requirements

- Python 3.10 or newer
- Linux, macOS, or WSL
- Git
- A POSIX-like terminal
- At least one authenticated upstream tool: `claude` or `opencode`

## 1. Install AIMUX

```bash
git clone https://github.com/jtsr-hub/AIMUX.git
cd AIMUX
./install.sh
```

The installer:

- Creates a local virtual environment.
- Installs Python dependencies from `requirements.txt`.
- Links the `aimux` command when possible.
- Does not read or write provider credentials.

## 2. Authenticate Upstream Tools

Authenticate the tools directly. AIMUX does not handle provider login itself.

### Claude Code

```bash
claude
```

Follow Claude Code's login flow if prompted.

### OpenCode

```bash
opencode auth login
opencode providers
```

Use OpenCode's provider flow for OpenAI, DeepSeek, Anthropic, Ollama-backed setups, or other providers supported by your local OpenCode installation.

## 3. Run The Setup Wizard

Run the setup wizard directly:

```bash
aimux setup
```

Or start AIMUX and open the same wizard from the interactive prompt:

```bash
aimux
```

```text
/setup
```

The wizard helps with auth status, model discovery, model selection, routing preferences, and diagnostics. It writes only local AIMUX configuration and state under `.aimux/`.

## 4. Verify Environment

```bash
aimux doctor
```

This checks available CLIs, versions, model/tool configuration, and recent parser or launcher failures.

For recent execution failures:

```bash
aimux doctor --recent-failures
```

## 5. Understand Local Files

Committed template files:

```text
.aimux/config.example.yaml
.aimux/prompts/*.md
```

Local user files, ignored by git:

```text
.aimux/config.yaml
.aimux/cache/
.aimux/sessions/
.aimux/runs/
.aimux/contexts/
.aimux/session.jsonl
```

Do not commit local `.aimux/config.yaml`, run transcripts, session logs, provider caches, or context files unless you have reviewed them carefully.

## 6. Discover Models

Start AIMUX:

```bash
aimux
```

Then run:

```text
/models refresh
/models import-discovered
/models picker
/models doctor
```

Recommended flow:

1. Use `/models refresh` to ask upstream tools what models/providers are available.
2. Use `/models import-discovered` to add useful discovered models to `.aimux/config.yaml`.
3. Use `/models picker` to enable, disable, and prioritize models.
4. Use `/models doctor` to verify CLI model IDs and configuration.

## 7. Configure Routing

Routing strategies:

```text
/routing cheap
/routing balanced
/routing strong
/routing auto
```

Orchestration modes:

```text
/mode single
/mode plan-then-execute
/mode critic
/mode consensus
/mode auto
```

Use `cheap` for summaries and low-risk tasks, `balanced` for everyday work, and `strong` for architecture, debugging, risky edits, or complex refactors.

## 8. Run A Dry Run

Before launching real model work:

```bash
aimux --dry-run "review my latest changes"
```

Check:

- Selected workflow
- Selected model
- Fallback candidates
- Prompt handoff mode
- Run folder path

## 9. Run A Real Task

```bash
aimux "summarize this repository"
aimux "review my latest changes"
aimux "fix the failing auth tests"
```

Every run writes metadata under `.aimux/runs/<project>/<timestamp>/`.

Useful files:

- `run.json`
- `route.json`
- `routing_attempts.json`
- `prompt.md`
- `transcript.log`

## 10. Privacy Checklist Before Publishing Your Fork

Before pushing your own repository, verify:

```bash
git status --ignored .aimux
git ls-tree -r --name-only HEAD
git grep -n -I -E "(api[_-]?key|secret|token|oauth|bearer|authorization|password|credential)" HEAD
```

Expected behavior:

- `.aimux/config.yaml` should be ignored.
- `.aimux/cache/` should be ignored.
- `.aimux/sessions/` should be ignored.
- `.aimux/runs/` should be ignored.
- `.aimux/contexts/` should be ignored.
- Only `.aimux/config.example.yaml` and `.aimux/prompts/*.md` should be committed from `.aimux/`.

## Troubleshooting

### AIMUX always picks the wrong workflow

Use explicit routing or orchestration commands while the classifier improves:

```bash
aimux --routing strong "debug this startup crash"
```

### Anthropic, OpenAI, or DeepSeek is rate-limited

AIMUX will classify the failure, apply a cooldown, and retry another provider/model when configured.

Check active cooldowns:

```text
/cooldowns
```

### OpenCode or Claude Code output looks broken

Run:

```bash
aimux doctor --recent-failures
```

Then open an issue with the relevant `routing_attempts.json` and a redacted transcript excerpt.
