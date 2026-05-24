<a id="readme-top"></a>

<div align="center">

# AIMUX

**Multi-Model AI Orchestrator for Developer Workflows**

AIMUX is a terminal-native multi-model AI orchestrator that classifies coding tasks, selects the cheapest viable model, launches the right CLI, tracks cost, and fails over across providers when rate limits or tool failures happen.

[![tests](https://github.com/jtsr-hub/AIMUX/actions/workflows/tests.yml/badge.svg)](https://github.com/jtsr-hub/AIMUX/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Platform: Linux · macOS · WSL](https://img.shields.io/badge/platform-linux%20%C2%B7%20macOS%20%C2%B7%20WSL-lightgrey.svg)](#requirements)
[![Status: Alpha](https://img.shields.io/badge/status-alpha-orange.svg)](#current-limitations)
[![Claude Code](https://img.shields.io/badge/Claude%20Code-supported-5f4b8b)](#supported-tools)
[![OpenCode](https://img.shields.io/badge/OpenCode-supported-111827)](#supported-tools)

[Quickstart](#quickstart) · [Features](#features) · [Architecture](#architecture) · [Configuration](docs/configuration.md) · [Security](SECURITY.md) · [Report a Bug](https://github.com/jtsr-hub/AIMUX/issues/new?template=bug_report.md)

</div>

> **Status: Alpha.** AIMUX is usable for experimentation, but routing, workflow classification, and upstream CLI output parsing are still under active development. Expect rough edges and check run metadata before trusting automation.

![AIMUX splash banner](docs/images/aimux-splash-banner.svg)

## Table of Contents

- [Why AIMUX](#why-aimux)
- [Features](#features)
- [Quickstart](#quickstart)
- [Setup Guide](#setup-guide)
- [Usage](#usage)
- [Architecture](#architecture)
- [What It Saves](#what-it-saves)
- [Orchestration Modes](#orchestration-modes)
- [Supported Tools](#supported-tools)
- [Current Limitations](#current-limitations)
- [Roadmap](#roadmap)
- [FAQ](#faq)
- [Contributing](#contributing)

## Why AIMUX

AI coding assistants are powerful, but model choice is still too manual. Many developer tasks do not need the most expensive model: summaries, straightforward reviews, small fixes, prompt cleanup, and repository scans can often run on cheaper models. Other tasks need stronger reasoning, a critic pass, or a fallback when the provider hits a rate limit.

AIMUX sits in front of Claude Code and OpenCode as a local CLI orchestrator. It does not proxy API calls and it does not read credentials. It shells out to the tools you already authenticated, chooses models per workflow, records what happened, and keeps local cooldown memory when a provider fails.

AIMUX is built for developers looking for an AI multiplexer, Claude Code router, OpenCode router, LLM routing layer, AI coding agent orchestrator, terminal AI assistant, provider fallback system, model cooldown manager, and developer AI cost optimization tool.

## Features

| Feature | What it does |
|---|---|
| Workflow classification | Detects `review`, `debug`, `implement`, `architecture`, `summarize`, and `plan` tasks. |
| Cost-aware routing | Scores enabled models by capability, priority, latency, cost tier, context window, and active cooldowns. |
| Claude Code and OpenCode launchers | Runs upstream CLIs directly so authentication and permissions stay inside those tools. |
| Provider fallback | Applies cooldowns for rate limits, quota exhaustion, usage limits, auth errors, invalid models, and unavailable models. |
| Prompt refinement | Optionally rewrites vague requests into clearer execution prompts using a cheap model or local fallback. |
| Project context | Adds git status, repository metadata, project context, and previous session information to prompts. |
| Multi-step orchestration | Supports single-run, plan-then-execute, critic, consensus, and auto recommendation modes. |
| Readable transcripts | Stores prompts, route decisions, commands, attempts, transcripts, and run metadata under `.aimux/runs/`. |
| Cost telemetry | Logs steps and plans to `.aimux/sessions/steps.jsonl` and `.aimux/sessions/plans.jsonl`. |
| Local-first security | Never reads API keys, OAuth tokens, or provider credential files. |

## Quickstart

### Requirements

- Python 3.10 or newer
- Linux, macOS, or WSL
- At least one authenticated upstream tool: `claude` or `opencode`
- POSIX-like terminal support for PTY-based streaming

### Install

```bash
git clone https://github.com/jtsr-hub/AIMUX.git
cd AIMUX
./install.sh
```

### First Run

```bash
aimux                                # interactive TUI
aimux "review my latest changes"     # one-shot task
aimux doctor                         # environment and config checks
```

## Setup Guide

AIMUX uses your existing upstream CLI logins. You authenticate Claude Code, OpenCode, OpenAI, DeepSeek, or other providers in those tools; AIMUX only launches them and reads their normal command output.

### 1. Authenticate Upstream Tools

Use whichever tools/providers you already rely on:

```bash
claude                         # starts Claude Code login/setup if needed
opencode auth login            # opens OpenCode provider login flow
opencode providers             # shows configured OpenCode providers
```

AIMUX does not read OAuth files, token files, API keys, or `.env` files. Your Claude/OpenAI OAuth and DeepSeek token remain managed by Claude Code/OpenCode or your shell environment.

### 2. Run The Setup Wizard

Run the standalone setup wizard:

```bash
aimux setup
```

Or start the interactive TUI and open the same wizard with `/setup`:

```bash
aimux
```

```text
/setup
```

The wizard walks through auth status, model discovery, model selection, routing preferences, and diagnostics.

### 3. Bootstrap Local Configuration

Verify the environment:

```bash
aimux doctor
```

On first run, AIMUX creates local state under `.aimux/`. Your personal `.aimux/config.yaml`, caches, sessions, runs, and contexts are gitignored.

### 4. Discover And Select Models

Inside AIMUX:

```text
/models refresh
/models import-discovered
/models picker
/models doctor
```

Use `/models picker` to enable the models you want AIMUX to route to. Use `/routing cheap`, `/routing balanced`, or `/routing strong` to control how aggressively AIMUX optimizes cost vs quality.

### 5. Verify Before Real Work

```bash
aimux --dry-run "review my latest changes"
aimux "summarize this repository"
```

If routing looks wrong, inspect `.aimux/runs/<latest>/run.json` and `.aimux/runs/<latest>/routing_attempts.json`.

Detailed setup documentation: [`docs/setup.md`](docs/setup.md).

## Usage

```bash
# Preview routing and prompt assembly without launching a model
aimux --dry-run "fix the failing auth tests"

# Prefer a routing strategy
aimux --routing cheap "summarize this repository"
aimux --routing strong "design a migration-safe database plan"

# Force a specific model while preserving fallback safety
aimux --model anthropic-sonnet "debug the startup crash"

# Run without the Textual chrome
aimux --no-tui
```

Useful interactive commands:

| Command | Purpose |
|---|---|
| `/help` | Show commands. |
| `/models` | List configured models. |
| `/models refresh` | Discover models from available tools. |
| `/models picker` | Enable, disable, and prioritize models. |
| `/routing cheap\|balanced\|strong\|auto` | Set routing strategy. |
| `/mode single\|plan-then-execute\|critic\|consensus\|auto` | Set orchestration mode. |
| `/cooldowns` | Show active provider/model cooldowns. |
| `/c` | Continue the last run. |

## Architecture

AIMUX is layered so routing, failure handling, execution, and local state stay separable.

```mermaid
flowchart TB
    Title[AIMUX Layered Architecture]:::title
    Developer([Developer]):::actor

    subgraph Boundary[AIMUX local orchestration boundary]
        direction TB

        subgraph L1[Interface Tier]
            direction LR
            CLI[CLI entrypoint]:::blue
            TUI[Textual TUI]:::blue
            Slash[Slash commands]:::blue
        end

        subgraph L2[Workflow Understanding Tier]
            direction LR
            Classifier[Workflow classifier]:::violet
            Intent[Task type, risk, complexity]:::violet
        end

        subgraph L3[Local Context Retrieval Tier]
            direction LR
            Git[Git status and diff]:::green
            Repo[Repository metadata]:::green
            Memory[Project memory]:::green
            History[Recent sessions]:::green
        end

        subgraph L4[Prompt Improvement Tier]
            direction LR
            Refiner[Prompt refinement]:::amber
            Templates[Workflow templates]:::amber
            Approval[Preview, edit, approve]:::amber
        end

        subgraph L5[Orchestration Tier]
            direction LR
            Single[Single run]:::pink
            PlanExecute[Plan then execute]:::pink
            Critic[Critic pass]:::pink
            Consensus[Consensus]:::pink
        end

        subgraph L6[Routing And Safety Tier]
            direction LR
            Registry[Model registry]:::red
            Scoring[Capability and cost scoring]:::red
            Cooldowns[Cooldowns]:::red
            FailureParser[Failure classifier]:::red
        end

        subgraph L7[Execution Adapter Tier]
            direction LR
            LaunchSpec[Launch spec builder]:::indigo
            PTY[PTY launcher]:::indigo
            Native[JSON stream launcher]:::indigo
            OneShot[One-shot runner]:::indigo
        end

        subgraph L8[Upstream AI Tool Tier]
            direction LR
            Claude[Claude Code CLI]:::gray
            OpenCode[OpenCode CLI]:::gray
            Future[Future adapters]:::gray
        end

        subgraph L9[Local State Tier]
            direction LR
            Config[.aimux/config.yaml]:::lime
            Runs[.aimux/runs]:::lime
            Sessions[.aimux/sessions]:::lime
            Cache[.aimux/cache]:::lime
            ProjectContext[.aimux/contexts]:::lime
        end
    end

    Title --> Developer --> CLI
    CLI --> Classifier --> Git --> Refiner --> Single --> Registry --> LaunchSpec --> Claude
    TUI --> Intent --> Repo --> Templates --> PlanExecute --> Scoring --> PTY --> OpenCode
    Slash --> Memory --> Approval --> Critic --> Cooldowns --> Native --> Future
    History --> Consensus --> FailureParser --> OneShot
    Config -. config .-> CLI
    ProjectContext -. repository memory .-> Git
    Sessions -. transcripts and telemetry .-> LaunchSpec
    Cache -. model cache and cooldowns .-> Registry

    classDef title fill:#ffffff,stroke:#111827,color:#111827,stroke-width:2px;
    classDef actor fill:#0f172a,stroke:#38bdf8,color:#ffffff,stroke-width:2px;
    classDef blue fill:#2563eb,stroke:#111827,color:#ffffff;
    classDef violet fill:#7c3aed,stroke:#111827,color:#ffffff;
    classDef green fill:#16a34a,stroke:#111827,color:#ffffff;
    classDef amber fill:#d97706,stroke:#111827,color:#ffffff,stroke-width:2px;
    classDef pink fill:#db2777,stroke:#111827,color:#ffffff;
    classDef red fill:#dc2626,stroke:#111827,color:#ffffff;
    classDef indigo fill:#4f46e5,stroke:#111827,color:#ffffff;
    classDef gray fill:#374151,stroke:#111827,color:#ffffff;
    classDef lime fill:#65a30d,stroke:#111827,color:#ffffff;
    style Boundary fill:#ffffff,stroke:#111827,stroke-width:2px;
    style L1 fill:#dbeafe,stroke:#111827,stroke-width:1px;
    style L2 fill:#ede9fe,stroke:#111827,stroke-width:1px;
    style L3 fill:#dcfce7,stroke:#111827,stroke-width:1px;
    style L4 fill:#fef3c7,stroke:#111827,stroke-width:2px;
    style L5 fill:#fce7f3,stroke:#111827,stroke-width:1px;
    style L6 fill:#fee2e2,stroke:#111827,stroke-width:1px;
    style L7 fill:#e0e7ff,stroke:#111827,stroke-width:1px;
    style L8 fill:#f3f4f6,stroke:#111827,stroke-width:1px;
    style L9 fill:#ecfccb,stroke:#111827,stroke-width:1px;
```

See [`docs/architecture.md`](docs/architecture.md) for the layer-by-layer architecture, module map, data flow, and extension points.

The context retrieval tier is RAG-like, but local and file-based: AIMUX retrieves git state, repository metadata, project memory, and previous session summaries, then injects that context into the improved prompt. It does not currently run a vector database, embedding index, or semantic search service.

## What It Saves

Computed from AIMUX's pricing model against a 20-task synthetic mix: 8 reviews, 5 debugs, 4 summaries, and 3 architecture tasks.

| Scenario | Total cost over 14 days | Latency |
|---|---:|---:|
| Always Opus | $5.85 | ~7s avg |
| AIMUX auto-mode | $2.74 | ~5s avg |

That synthetic mix shows a 53% cost reduction. Treat this as a reproducible benchmark, not a universal promise. Real savings depend on your model lineup, upstream pricing, task mix, and how often fallback is triggered.

Full details: [`docs/savings-comparison.md`](docs/savings-comparison.md).

![AIMUX stats comparison](docs/images/comparison.png)

## Orchestration Modes

| Mode | What it does | Best for |
|---|---|---|
| `single` | One model, one execution path. | Most everyday tasks. |
| `plan-then-execute` | A cheaper planner outlines the work, then an executor runs it. | Multi-file or ambiguous changes. |
| `critic` | Executor output is reviewed by a critic before a final pass. | Reviews, refactors, risky edits. |
| `consensus` | Multiple executors run in parallel, then a synthesizer chooses. | High-stakes decisions where disagreement is useful. |
| `auto` | AIMUX recommends an orchestration mode from task signals. | When you want a guided default. |

The recommender is currently heuristic and transparent. It prints the recommendation before auto-mode execution.

## Supported Tools

| Tool | Status | Notes |
|---|---|---|
| Claude Code | Supported | Best telemetry when structured JSON is available. |
| OpenCode | Supported | Supports discovered providers and JSON event streaming in embedded mode. |
| Aider | Planned | Not implemented yet. |
| Native Ollama | Planned | Currently available indirectly through OpenCode setups. |

## Configuration

`.aimux/config.yaml` is bootstrapped on first run. Tune model lineup, tools, cooldowns, refinement, orchestration modes, disabled providers, and cost caps there.

```yaml
routing:
  mode: balanced
  max_attempts: 3
  prefer_different_provider_on_fallback: true

cooldowns:
  persist: true
  rate_limit_minutes: 30

cost:
  baseline_model: anthropic-sonnet
  max_cost_usd_per_plan: 0.20
```

Full schema: [`docs/configuration.md`](docs/configuration.md).

## Current Limitations

- AIMUX is alpha software and is not production-ready.
- Workflow classification is rule-based and can misclassify short or vague prompts.
- Claude Code and OpenCode output formats can change; parser updates may be needed after upstream CLI releases.
- Cost reporting is best-effort when upstream tools do not emit structured usage telemetry.
- The Textual TUI is functional but still rough around embedded streaming, layout polish, and resize behavior.
- Multi-step orchestration modes are experimental and should be reviewed before trusting their output.
- Native Windows is unsupported. Use WSL.

## Roadmap

- [x] Local model registry with capability and cost scoring.
- [x] Provider cooldowns and cross-provider fallback.
- [x] Claude Code and OpenCode launch paths.
- [x] Prompt refinement and project context injection.
- [x] Alpha issue templates for routing and parser bugs.
- [ ] More real-world stream parser fixtures.
- [ ] More reliable workflow classification.
- [ ] Cleaner Textual TUI layout and transcript controls.
- [ ] Aider adapter.
- [ ] Native Ollama adapter.
- [ ] Stable release once core routing, tests, and setup are consistently reliable.

See [open issues](https://github.com/jtsr-hub/AIMUX/issues) for bugs, parser drift, and planned adapters.

## What's In `.aimux/`

```text
.aimux/
  config.yaml                # local settings, gitignored
  config.example.yaml        # shipped defaults
  cache/cooldowns.json       # provider/model cooldown memory
  sessions/                  # input history, last_run.json, plans.jsonl, history.jsonl
  contexts/<project>/        # per-project context.md
  runs/<project>/<ts>-.../    # run logs, prompts, routes, attempts, transcripts
  prompts/                   # editable workflow prompt templates
```

## FAQ

**Is my code sent anywhere?**

Only to the model/tool selected for the run. AIMUX does not call model APIs directly. It launches `claude` or `opencode`, and those tools communicate with their configured providers.

**Does AIMUX read API keys or OAuth tokens?**

No. Credentials stay in the upstream tools. AIMUX never reads token files, auth JSON, `.env` files, or provider credential stores.

**Can AIMUX reduce my AI coding costs?**

It can, when your task mix includes work that cheaper models can handle. It is a router and orchestrator, not a pricing guarantee.

**Why did AIMUX choose the wrong workflow or model?**

The classifier and scorer are transparent but still heuristic. Use `/routing`, `/mode`, or `--model` to override, and open an issue with `run.json` plus `routing_attempts.json` if the decision looks wrong.

**How is this different from OpenRouter, Aider, Cline, Continue, or Cursor?**

OpenRouter is an API gateway. Aider, Cline, Continue, Cursor, Claude Code, and OpenCode are coding tools or agents. AIMUX sits in front of local CLIs and decides which tool/model should handle each workflow, while leaving auth and execution inside those tools.

## Contributing

Contributions are welcome, especially around tool adapters, parser robustness, workflow classification, and TUI usability.

- Read [`CONTRIBUTING.md`](CONTRIBUTING.md).
- Use the [bug report template](https://github.com/jtsr-hub/AIMUX/issues/new?template=bug_report.md) for routing/parser failures.
- Use the [feature request template](https://github.com/jtsr-hub/AIMUX/issues/new?template=feature_request.md) for adapter or workflow ideas.
- Do not include secrets, credentials, tokens, private repository names, or sensitive transcripts in issues.

## Security

AIMUX is local-first and credential-avoidant by design. See [`SECURITY.md`](SECURITY.md) for the full policy.

## License

MIT. See [`LICENSE`](LICENSE).

<p align="right"><a href="#readme-top">Back to top</a></p>
