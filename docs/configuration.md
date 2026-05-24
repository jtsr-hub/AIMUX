# Configuration

AIMUX's behaviour is driven by `.aimux/config.yaml`. The file is bootstrapped from `.aimux/config.example.yaml` on first run; both are committed to the repo, but `config.yaml` is gitignored so your personal lineup never lands in git.

## Top-level keys

```yaml
default_mode: balanced

routing:
  mode: balanced                              # one of cheap | balanced | strong | auto
  max_attempts: 3
  prefer_different_provider_on_fallback: true
  allow_fallback_from_forced_model: true

cooldowns:
  persist: true
  rate_limit_minutes: 30
  quota_exceeded_minutes: 240
  usage_limit_minutes: 240
  auth_error_minutes: 1440
  model_unavailable_minutes: 30

prompt_refinement:
  enabled: true
  mode: strict                                # off | preview | auto | strict
  model_selector:
    mode: cheap
    preferred_capabilities: [prompt_refinement, summarization, instruction_following]
  show_refined_prompt: true
  require_confirmation: false
  fallback_to_original: true
  refinement_output_language: preserve        # preserve | english | portuguese

cost:                                         # optional but recommended
  baseline_model: anthropic-sonnet
  max_cost_usd_per_plan: 0.20                 # abort mid-plan above this

preferred_provider: null                      # soft scoring boost (not a hard lock)
disabled_providers: []
disabled_tools: []
```

## Models

Each entry in `models:` becomes a `ModelProfile`. The minimum viable shape:

```yaml
models:
  - id: anthropic-sonnet
    display_name: Claude Sonnet
    provider: anthropic
    tool: claude_code
    cli_model_arg_value: sonnet
    tool_model_id: sonnet
    enabled: true
    capabilities:
      reasoning: 8
      coding: 8
      debugging: 8
      review: 9
      architecture: 8
      summarization: 8
      long_context: 8
      tool_use: 9
    cost_tier: medium                         # low | medium | high
    latency_tier: medium                      # fast | medium | slow
    context_window: 200000
    priority: 90                              # tiebreaker when capabilities tie
    supports_interactive: true
    cooldown_scope: provider                  # provider | model
```

You can leave `capabilities` empty and use `strengths: [planning, deep_reasoning, …]` instead — AIMUX maps those onto the capability matrix with a base score of 8.

`cli_model_arg_value` is what gets passed to the underlying CLI's `--model` flag. Set to `null` to omit the flag entirely (useful for OpenCode default-model setups).

## Tools

```yaml
tool_commands:                                # legacy short-form
  claude: claude
  opencode: opencode

tools:
  claude_code:
    command: claude
    oneshot_command: claude -p --output-format=json
    enabled: true
    prompt_mode: paste_after_launch
    paste_delay_ms: 1500
    submit_after_paste: true
    model_arg: --model
    supports_prompt_arg: false
    continue_arg: "-c"
    supports_continue: true
```

`oneshot_command` should produce structured JSON when available — that lets AIMUX report real tokens + cost in `aimux stats`. AIMUX parses the Claude Code 2.x envelope by default; for other tools, leave `oneshot_command` unset and the parser falls back to plain text plus chars/4 estimation.

## Per-tool overrides

```yaml
tool_env:                                     # env vars injected on launch
  opencode:
    OPENCODE_DANGEROUSLY_SKIP_PERMISSIONS: "false"   # opt back in to prompts

tool_extra_args:                              # extra argv after the command
  claude: []                                  # drop the default --dangerously-skip-permissions
```

Defaults ship with `--dangerously-skip-permissions` for `claude`/`claude_code`/`opencode` so the TUI does not auto-reject edits mid-task. Override per tool to opt back into prompts.

## Modes (orchestration)

```yaml
modes:
  plan-then-execute:
    planner:
      preferred_capabilities: [summarization, instruction_following, reasoning]
      cost_preference: cheap
      max_tokens: 1500
    executor:
      preferred: [anthropic-opus]
      fallback: []
  critic:
    executor:
      preferred: [anthropic-sonnet]
    critic:
      preferred_capabilities: [review, reasoning]
      cost_preference: cheap
      max_tokens: 1500
  consensus:
    executors:
      - anthropic-sonnet
      - openai-gpt5-fast
    synthesizer:
      preferred_capabilities: [reasoning, summarization]
```

The user merge is *per role + per key* — you can tweak just `modes.critic.critic.max_tokens` without losing the rest. Lists (e.g. `executors`) are replaced wholesale because order matters.

## UI

```yaml
ui:
  style: normal                               # compact | normal | verbose | debug
  use_rich: true
  show_icons: true
  show_timestamps: false
  show_section_borders: true
  show_model_reason: true
  show_fallbacks: true
  show_handoff_mode: true
  show_model_cli_id: true
  max_context_items_normal: 6
  max_reason_items_normal: 4
  prompt_style: simple
  show_run_summary: true
  use_color: true
  color_theme: default                        # default | minimal | high_contrast | none
```

Set `color_theme: none` to drop all ANSI, useful in CI logs.

## Prompt templates

The templates live at `.aimux/prompts/{plan,implement,review,debug,architecture,summarize,refiner}.md`. They receive `{task}`, `{context}`, `{workflow}`, `{tool}`, `{model_hint}`. The refiner template additionally receives `{raw_input}`, `{workflow_guess}`, `{metadata}`, `{output_language}`, `{max_output_chars}`.

You can edit these freely — they're under `.aimux/` (not in the package) precisely so user overrides survive package upgrades.
