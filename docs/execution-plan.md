# Execution Plan

Phase 1 introduces the **execution plan** abstraction. Today every AIMUX run is
a plan with one `executor` step that delegates to the existing routing engine.
Phase 2+ adds new roles (`planner`, `critic`, `synthesizer`, …) and orchestration
modes (`critic`, `consensus`, `plan-then-execute`) on top of the same plumbing.

## Concepts

| Type | What it represents |
|---|---|
| `ExecutionStep` | One node: a role + model/preferences + i/o expectations + timeout. |
| `ExecutionPlan` | A small DAG (today linear) of steps + the shared workflow / refined prompt. |
| `StepResult` | What one step produced: output text, parsed JSON (for `critic`), latency, tokens, cost. |
| `PlanResult` | Aggregate over all step results + final output. |

`STEP_ROLES = ("planner", "executor", "critic", "synthesizer", "context_validator", "security_reviewer")`

`ORCHESTRATION_MODES = ("single", "plan-then-execute", "critic", "consensus", "auto")`
`ORCHESTRATION_IMPLEMENTED = ("single",)`   ← phase 1 only

## How the flow goes today

```
user input
  → _dispatch_line(line, state)
  → _build_single_step_plan(task)              # one-step plan with role=executor
  → run_plan(plan, routing=..., ...)
  → (orchestration=single) → run_route(task, ...)   # the legacy entry, unchanged in phase 1
```

The wrapper `run_plan` only contains a single dispatch (`if om == "single": run_route(...)`).
Phase 2 expands it into a real runner that fans out into `planner` / `critic` /
`synthesizer` steps.

## Where each role will run in phase 2+

| Role | Execution primitive (phase 2) | Notes |
|---|---|---|
| `planner` | `run_one_shot_model(config, model, prompt, timeout)` | needs `oneshot_command` configured; output = plan text fed into the executor |
| `executor` | `run_route(task, ...)` (interactive PTY) | last streaming step in `single` / `plan-then-execute` |
| `critic` | `run_one_shot_model(...)` with `output_format=json` | parses to `StepResult.parsed`; retries once with corrective prompt if invalid |
| `synthesizer` | `run_one_shot_model(...)` or `run_route(...)` if it is the final step | consolidates parallel executors (`consensus`) or applies critic feedback |
| `consensus` executors | several `run_one_shot_model(...)` in parallel via `asyncio.to_thread` | the last `synthesizer` step is the only one that streams via PTY |

## On-disk layout (phase 1 + future)

```
.aimux/runs/<ts>-<workflow>/
  task.txt
  raw_input.txt
  workflow_guess.txt
  refined_prompt.txt
  final_prompt.txt
  route.json
  prompt.txt
  context.txt
  command.txt
  diagnostics.log
  transcript.log
  routing_attempts.json
  output.log
  steps/                 ← new in phase 1 (empty dir for single-executor)
    s_01/                ← phase 4: per-step JSONL with tokens + cost lives here
```

The top-level run files stay where they are so `/history`, `/why`, `/c` and
anything else that consumes them keeps working byte-for-byte.

## Hooks ready for phase 2

- `ExecutionStep.preferred_models` / `fallback_models`: phase 2's per-role
  model selection. Today `single` ignores them and uses the routing engine's
  global preferences.
- `ExecutionStep.output_format`: phase 2's `critic` uses `"json"`.
- `ExecutionStep.prompt_template`: phase 2 loads `.aimux/prompts/<role>.md`
  unless overridden in config.
- `ExecutionStep.max_tokens` / `timeout_seconds`: passed through to the adapter
  in phase 4.
- `ExecutionPlan.parallel_groups`: phase 2 `consensus` populates this with
  step ids that run together.
- `runs/<ts>/steps/s_NN/`: phase 4 writes per-step JSONL with `tokens`,
  `cost_usd`, latency, status here.

## What `_dispatch_line` does today

```python
plan = _build_single_step_plan(line)
plan.orchestration_mode = state.orchestration   # phase 2: state.orchestration may be 'critic'
run_plan(
    plan,
    dry_run=...,
    routing=state.mode,              # routing strategy (cheap/balanced/strong/auto)
    preferred_provider=...,
    refinement_mode=...,
    model_override=...,
)
```

`state.orchestration` defaults to `"single"`. The CLI exposes it via `--mode`;
`/mode critic` sets it in the session (phase 1 warns and falls back).

## Things deliberately NOT touched in phase 1

- `run_route` body — extracted only in phase 2 when a non-single mode actually
  needs the executor step independently.
- `launch_continuation` (`/c`) — separate path; may become a single-step plan
  in phase 2 but stays as-is for now.
- Cooldowns / fallback loop — lives inside `run_route`; phase 2 keeps it there
  for executor steps and adds a parallel simpler loop for `run_one_shot_model`
  intermediate steps.
- Refinement, classification, context loading — phase 1 keeps them global
  (called once at the top of `run_route`). Phase 2 may let `critic` / `planner`
  steps add their own per-role context.
