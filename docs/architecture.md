# AIMUX Architecture

AIMUX is a local AI routing and orchestration layer for developer workflows. It does not proxy model APIs. It launches existing authenticated tools such as Claude Code and OpenCode, then records the routing decision, prompts, attempts, cooldowns, and transcripts locally.

## N-Tier Architecture

The main system is organized as a vertical n-tier pipeline. Prompt improvement is intentionally separated from workflow classification and model routing because it is one of AIMUX's core responsibilities: vague user input is converted into a clearer, safer execution prompt before orchestration and routing happen.

AIMUX also includes a lightweight local RAG-style layer. It retrieves repository context, git state, project memory, and recent session summaries, then injects that context into prompts. This is repository-augmented generation, but it is not a vector database, embedding index, or semantic search service yet.

```mermaid
flowchart TB
    Title[AIMUX Layered Architecture]:::title
    Developer([Developer]):::actor

    subgraph Boundary[AIMUX local orchestration boundary]
        direction TB

        subgraph L1[Interface Tier]
            direction LR
            CLI[aimux CLI]:::blue
            TUI[Textual TUI]:::blue
            Slash[Slash command dispatcher]:::blue
        end

        subgraph L2[Workflow Understanding Tier]
            direction LR
            Classifier[Workflow classifier]:::violet
            Intent[Task type, complexity, risk]:::violet
        end

        subgraph L3[Local Context Retrieval Tier]
            direction LR
            Git[Git status and diff context]:::green
            Repo[Repository metadata]:::green
            ProjectMemory[Per-project context.md]:::green
            SessionMemory[Recent session summaries]:::green
        end

        subgraph L4[Prompt Improvement Tier]
            direction LR
            Refiner[Prompt refiner]:::amber
            Templates[Prompt templates]:::amber
            Approval[Preview, edit, approve, regenerate]:::amber
            Language[Preserve or normalize output language]:::amber
        end

        subgraph L5[Orchestration Tier]
            direction LR
            Single[Single execution]:::pink
            PlanThenExecute[Plan then execute]:::pink
            Critic[Critic mode]:::pink
            Consensus[Consensus mode]:::pink
            Auto[Auto recommender]:::pink
        end

        subgraph L6[Routing And Safety Tier]
            direction LR
            Registry[Model registry]:::red
            Scoring[Capability and cost scoring]:::red
            Cooldowns[Cooldown manager]:::red
            Failures[Failure classifier]:::red
        end

        subgraph L7[Execution Adapter Tier]
            direction LR
            Spec[Launch spec builder]:::indigo
            PTY[PTY launcher]:::indigo
            Native[Native JSON stream launcher]:::indigo
            OneShot[One-shot runner]:::indigo
        end

        subgraph L8[Upstream AI Tool Tier]
            direction LR
            Claude[Claude Code]:::gray
            OpenCode[OpenCode]:::gray
            Future[Future adapters]:::gray
        end

        subgraph L9[Local State Tier]
            direction LR
            Config[.aimux/config.yaml]:::lime
            Runs[.aimux/runs]:::lime
            Sessions[.aimux/sessions]:::lime
            Cache[.aimux/cache]:::lime
            Contexts[.aimux/contexts]:::lime
        end
    end

    Title --> Developer --> CLI
    CLI --> Classifier --> Git --> Refiner --> Single --> Registry --> Spec --> Claude
    TUI --> Intent --> Repo --> Templates --> PlanThenExecute --> Scoring --> PTY --> OpenCode
    Slash --> ProjectMemory --> Approval --> Critic --> Cooldowns --> Native --> Future
    SessionMemory --> Language --> Consensus --> Failures --> OneShot
    Language --> Auto
    Config -. local config .-> CLI
    Contexts -. repository memory .-> Git
    Sessions -. transcripts and run metadata .-> Spec
    Cache -. model cache and cooldowns .-> Registry
    Runs -. audit trail .-> Spec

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

## Tier Responsibilities

| Tier | Responsibility | Examples |
|---|---|---|
| Interface | Accept user input and expose CLI/TUI controls. | `aimux`, Textual UI, slash commands. |
| Workflow understanding | Classify the task and infer risk/complexity. | `review`, `debug`, `implement`, task complexity, safety hints. |
| Local context retrieval | Retrieve local project facts for repository-augmented prompts. | Git status, repo metadata, context.md, recent sessions. |
| Prompt improvement | Improve vague prompts before routing and execution. | LLM refiner, local fallback refiner, prompt templates, approval/edit flow. |
| Orchestration | Decide whether the task is single-step or multi-step. | `single`, `critic`, `consensus`, `plan-then-execute`. |
| Routing and safety | Pick the model/tool and react safely to failures. | Capability scoring, cost scoring, cooldowns, failure parsing. |
| Execution adapter | Build commands and stream output from upstream tools. | PTY launcher, JSON stream renderer, one-shot runner. |
| Upstream AI tools | Do the actual model-backed work. | Claude Code, OpenCode, future adapters. |
| Local state | Store user config, context, run logs, and telemetry. | `.aimux/config.yaml`, `.aimux/runs`, `.aimux/sessions`. |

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
