# AIMUX Architecture

AIMUX is a local AI routing and orchestration layer for developer workflows. It does not proxy model APIs. It launches existing authenticated tools such as Claude Code and OpenCode, then records the routing decision, prompts, attempts, cooldowns, and transcripts locally.

## N-Tier Architecture

The main system is organized as a vertical n-tier pipeline. Prompt improvement is intentionally separated from workflow classification and model routing because it is one of AIMUX's core responsibilities: vague user input is converted into a clearer, safer execution prompt before orchestration and routing happen.

AIMUX also includes a lightweight local RAG-style layer. It retrieves repository context, git state, project memory, and recent session summaries, then injects that context into prompts. This is repository-augmented generation, but it is not a vector database, embedding index, or semantic search service yet.

```mermaid
flowchart TB
    User([Developer]):::user

    subgraph T1[1. Interface Tier]
        CLI[aimux CLI]:::interface
        TUI[Textual TUI]:::interface
        Slash[Slash command dispatcher]:::interface
    end

    subgraph T2[2. Workflow Understanding Tier]
        Classifier[Workflow classifier]:::workflow
        Intent[Task type, complexity, risk]:::workflow
    end

    subgraph T3[3. Local Context Retrieval Tier]
        Git[Git status and diff context]:::rag
        Repo[Repository metadata]:::rag
        ProjectMemory[Per-project context.md]:::rag
        SessionMemory[Recent session summaries]:::rag
    end

    subgraph T4[4. Prompt Improvement Tier]
        Refiner[Prompt refiner]:::prompt
        Templates[Prompt templates]:::prompt
        Approval[Preview, edit, approve, regenerate]:::prompt
        Language[Preserve or normalize output language]:::prompt
    end

    subgraph T5[5. Orchestration Tier]
        Single[Single execution]:::orchestration
        PlanThenExecute[Plan then execute]:::orchestration
        Critic[Critic mode]:::orchestration
        Consensus[Consensus mode]:::orchestration
        Auto[Auto recommender]:::orchestration
    end

    subgraph T6[6. Routing And Safety Tier]
        Registry[Model registry]:::routing
        Scoring[Capability scoring]:::routing
        Cooldowns[Cooldown manager]:::routing
        Failures[Failure classifier]:::routing
    end

    subgraph T7[7. Execution Adapter Tier]
        Spec[Launch spec builder]:::execution
        PTY[PTY launcher]:::execution
        Native[Native JSON stream launcher]:::execution
        OneShot[One-shot runner]:::execution
    end

    subgraph T8[8. Upstream AI Tool Tier]
        Claude[Claude Code]:::upstream
        OpenCode[OpenCode]:::upstream
        Future[Future adapters]:::upstream
    end

    subgraph T9[9. Local State Tier]
        Config[.aimux/config.yaml]:::state
        Runs[.aimux/runs]:::state
        Sessions[.aimux/sessions]:::state
        Cache[.aimux/cache]:::state
        Contexts[.aimux/contexts]:::state
    end

    User --> T1 --> T2 --> T3 --> T4 --> T5 --> T6 --> T7 --> T8
    T9 -. local config .-> T1
    T9 -. repository memory .-> T3
    T9 -. prompt templates and refinement settings .-> T4
    T9 -. model cache and cooldowns .-> T6
    T9 -. transcripts and run metadata .-> T7

    classDef user fill:#0f172a,stroke:#38bdf8,color:#ffffff,stroke-width:2px;
    classDef interface fill:#e0f2fe,stroke:#0284c7,color:#0f172a;
    classDef workflow fill:#ede9fe,stroke:#7c3aed,color:#111827;
    classDef rag fill:#dcfce7,stroke:#16a34a,color:#052e16,stroke-width:2px;
    classDef prompt fill:#fef3c7,stroke:#d97706,color:#422006,stroke-width:3px;
    classDef orchestration fill:#fce7f3,stroke:#db2777,color:#500724;
    classDef routing fill:#fee2e2,stroke:#dc2626,color:#450a0a;
    classDef execution fill:#e0e7ff,stroke:#4f46e5,color:#1e1b4b;
    classDef upstream fill:#f3f4f6,stroke:#374151,color:#111827;
    classDef state fill:#ecfccb,stroke:#65a30d,color:#1a2e05;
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
