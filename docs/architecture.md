# AIMUX Architecture

AIMUX is a local AI routing and orchestration layer for developer workflows. It does not proxy model APIs. It launches existing authenticated tools such as Claude Code and OpenCode, then records the routing decision, prompts, attempts, cooldowns, and transcripts locally.

## Layered View

```mermaid
flowchart TB
    subgraph Interface[Interface Layer]
        CLI[aimux CLI]
        TUI[Textual TUI]
        Slash[Slash command dispatcher]
    end

    subgraph Orchestration[Orchestration Layer]
        Single[Single execution]
        PlanThenExecute[Plan then execute]
        Critic[Critic mode]
        Consensus[Consensus mode]
        Auto[Auto recommender]
    end

    subgraph Workflow[Workflow Intelligence Layer]
        Classifier[Workflow classifier]
        Refiner[Prompt refiner]
        Context[Project context builder]
        Templates[Prompt templates]
    end

    subgraph Routing[Routing and Safety Layer]
        Registry[Model registry]
        Scoring[Capability scoring]
        Cooldowns[Cooldown manager]
        Failures[Failure classifier]
    end

    subgraph Execution[Execution Layer]
        Spec[Launch spec builder]
        PTY[PTY launcher]
        Native[Native JSON stream launcher]
        OneShot[One-shot runner]
    end

    subgraph Tools[Tool Adapter Layer]
        Claude[Claude Code]
        OpenCode[OpenCode]
        Future[Future adapters]
    end

    subgraph State[Local State Layer]
        Config[.aimux/config.yaml]
        Runs[.aimux/runs]
        Sessions[.aimux/sessions]
        Cache[.aimux/cache]
        Contexts[.aimux/contexts]
    end

    Interface --> Orchestration
    Orchestration --> Workflow
    Workflow --> Routing
    Routing --> Execution
    Execution --> Tools
    State -.-> Interface
    State -.-> Workflow
    State -.-> Routing
    State -.-> Execution
```

## Request Lifecycle

```mermaid
sequenceDiagram
    participant User
    participant AIMUX
    participant Classifier
    participant Router
    participant Launcher
    participant Tool as Claude/OpenCode
    participant State as .aimux state

    User->>AIMUX: Natural-language task
    AIMUX->>Classifier: Classify workflow
    Classifier-->>AIMUX: review/debug/implement/plan/etc.
    AIMUX->>State: Load config, context, cooldowns
    AIMUX->>Router: Score available models
    Router-->>AIMUX: Primary route + fallbacks
    AIMUX->>Launcher: Build command and prompt handoff
    Launcher->>Tool: Launch authenticated upstream CLI
    Tool-->>Launcher: Stream output / JSON events / exit code
    Launcher-->>AIMUX: Transcript + result
    AIMUX->>State: Persist run metadata and cooldowns
```

## Main Modules

| Area | Modules | Responsibility |
|---|---|---|
| CLI and TUI | `aimux/cli.py`, `aimux/tui/` | Command entrypoint, Textual interface, slash commands. |
| Workflow | `aimux/workflow/` | Classification, prompt refinement, repository context. |
| Routing | `aimux/routing/`, `aimux/models/` | Model normalization, scoring, selection, fallback request shaping. |
| Cooldowns | `aimux/cooldowns/` | Failure classification and model/provider cooldown state. |
| Launchers | `aimux/launchers/` | PTY execution, one-shot execution, native JSON stream rendering. |
| Orchestration | `aimux/orchestrator/` | Single, critic, consensus, and plan-then-execute modes. |
| Rendering | `aimux/rendering/` | Terminal output, model selection summaries, run summaries. |
| Telemetry | `aimux/telemetry/` | Run files, session history, cost/stat logs. |
| Configuration | `aimux/config/` | Config bootstrap, tool runtime settings, handoff behavior. |

## Data Flow

1. The user enters a task through the CLI or TUI.
2. AIMUX classifies the workflow and optionally refines the prompt.
3. AIMUX builds repository context from git status, project metadata, and `.aimux/contexts`.
4. The router scores enabled models against workflow weights, cost tier, latency tier, priority, context window, and cooldown availability.
5. The launcher builds the upstream command for Claude Code or OpenCode.
6. Output is streamed to the terminal and written to `.aimux/runs`.
7. Failures are classified from exit code and output text.
8. Cooldowns are persisted so later runs avoid providers or models that are temporarily unavailable.
9. Telemetry is appended to `.aimux/sessions` for stats and historical analysis.

## Local State

| Path | Purpose |
|---|---|
| `.aimux/config.yaml` | User-specific model/tool/routing settings. Gitignored. |
| `.aimux/config.example.yaml` | Shipped default configuration. |
| `.aimux/cache/cooldowns.json` | Active provider/model cooldowns. |
| `.aimux/runs/<project>/<run>/` | Prompt, context, route, command, transcript, attempts, and run metadata. |
| `.aimux/sessions/history.jsonl` | One line per launched session. |
| `.aimux/sessions/plans.jsonl` | Plan-level cost and status telemetry. |
| `.aimux/sessions/steps.jsonl` | Step-level model, token, latency, and cost telemetry. |
| `.aimux/contexts/<project>/context.md` | Per-project long-lived context. |

## Design Principles

- Local-first: AIMUX shells out to local CLIs and avoids direct API calls.
- Credential-avoidant: AIMUX does not read or store API keys, OAuth tokens, or provider auth files.
- Transparent routing: selection reasons, fallbacks, cooldowns, and commands are logged.
- Small adapters: each upstream tool should have explicit command, output, and failure parsing behavior.
- Conservative fallback: provider failures produce cooldowns before retrying another route.
- Inspectable telemetry: every run leaves human-readable files and JSON metadata.

## Extension Points

| Extension | Where to start |
|---|---|
| Add a new tool adapter | `aimux/config/tools.py`, `aimux/launchers/`, `aimux/models/cli_name.py` |
| Improve workflow classification | `aimux/workflow/classifier.py` |
| Improve provider failure parsing | `aimux/cooldowns/failures.py` |
| Add model scoring signals | `aimux/models/scoring.py` |
| Add orchestration modes | `aimux/orchestrator/` |
| Improve TUI behavior | `aimux/tui/` |

## Current Architecture Risks

- Upstream CLI output formats are not stable APIs.
- Workflow classification is heuristic.
- Some modules still carry compatibility re-exports through `_monolith.py`.
- Multi-step modes need more real-world fixtures before they should be considered stable.
