"""Multi-step orchestration modes: plan-then-execute, critic, consensus."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.cooldowns.manager import CooldownManager
from aimux.launchers.route import run_route
from aimux.orchestrator.budgets import _estimate_cost_usd, _log_step
from aimux.orchestrator.runner import (
    _parse_json_blob,
    _render_role_template,
    _resolve_role_models,
    _run_step_oneshot,
    _run_step_streaming,
    _run_steps_parallel,
)
from aimux.types import (
    ContextBundle,
    ExecutionPlan,
    ExecutionStep,
    PlanResult,
    StepResult,
    _new_step_id,
)
from aimux.util.text import truncate

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer



def _run_plan_then_execute(
    *,
    plan: ExecutionPlan,
    config: dict[str, Any],
    renderer: TerminalRenderer,
    workflow: str,
    refined_prompt: str,
    context: ContextBundle,
    cooldowns: "CooldownManager",
    routing: str | None,
    model_override: str | None,
    refinement_mode: str | None,
    preferred_provider: str | None,
    run_dir: Path,
    budget_usd: float | None = None,
    sigint: _SigintGuard | None = None,
) -> PlanResult:
    """plan-then-execute: planner (oneshot) → executor (PTY streaming via run_route)."""
    from aimux.orchestrator.plan import (  # noqa: E402
        PlanCancelled, _SigintGuard, _check_budget, _guarded_step, orchestration_config,
    )
    mode_cfg = orchestration_config(config, "plan-then-execute")
    planner_cfg = mode_cfg.get("planner") or {}
    executor_cfg = mode_cfg.get("executor") or {}
    plan_id = plan.plan_id

    # Step 1: planner
    planner_step = ExecutionStep(role="planner", step_id=_new_step_id(1))
    planner_models = _resolve_role_models(config, planner_cfg, cooldowns=cooldowns)
    planner_prompt = _render_role_template(
        "planner",
        raw_input=plan.raw_input,
        workflow=workflow,
        context=context.text,
        max_output_chars=planner_cfg.get("max_tokens", 1500),
    )
    planner_result, after = _guarded_step(
        sigint,
        lambda: _run_step_oneshot(
            config, planner_step, planner_prompt, planner_models, renderer,
            timeout_seconds=planner_cfg.get("timeout_seconds", 60),
            plan_id=plan_id, mode="plan-then-execute",
        ),
        renderer=renderer, step_id=planner_step.step_id,
    )
    if after == "cancel":
        raise PlanCancelled(planner_step.step_id)
    if after == "skip":
        renderer.warning(f"  ↳ skipping planner step; executor will run without a plan")
        planner_result.status = "skipped"
        planner_result.output = ""
    elif planner_result.status != "ok":
        renderer.error(f"plan-then-execute aborted: planner step failed", {"reason": planner_result.error or "no output"})
        return PlanResult(plan_id=plan_id, orchestration_mode="plan-then-execute", status="failed", steps=[planner_result], error=planner_result.error)
    else:
        renderer.info(f"✓ planner ({planner_result.model}) produced a plan in {planner_result.latency_ms/1000:.1f}s")
    _check_budget(budget_usd, [planner_result], planner_step.step_id)

    # Step 2: executor — uses the existing run_route, with the planner output
    # folded into the task. run_route streams to the user's terminal.
    executor_step = ExecutionStep(role="executor", step_id=_new_step_id(2))
    augmented = f"{plan.raw_input}\n\n# Plan from planner step\n\n{planner_result.output.strip()}"
    renderer.info(f"▶ step {executor_step.step_id} (executor): launching via routing engine…")
    # The PTY launch is interactive; the user sees output live.
    start = time.monotonic()
    try:
        run_route(
            task=augmented,
            dry_run=False,
            mode=routing,
            preferred_provider=preferred_provider,
            refinement_mode=refinement_mode,
            model_override=model_override,
        )
        exec_status = "ok"
        exec_error: str | None = None
    except SystemExit:
        exec_status = "failed"
        exec_error = "executor aborted (SystemExit)"
    except Exception as exc:
        exec_status = "failed"
        exec_error = str(exc)
    elapsed_ms = int((time.monotonic() - start) * 1000)
    executor_result = StepResult(
        step_id=executor_step.step_id, role="executor", status=exec_status,
        latency_ms=elapsed_ms, error=exec_error,
        output="[streamed live — see transcript above]",
    )

    return PlanResult(
        plan_id=plan_id, orchestration_mode="plan-then-execute",
        status=exec_status, steps=[planner_result, executor_result],
        total_latency_ms=planner_result.latency_ms + elapsed_ms,
        total_cost_usd=planner_result.cost_usd + executor_result.cost_usd,
        error=exec_error,
    )


def _run_critic(
    *,
    plan: ExecutionPlan,
    config: dict[str, Any],
    renderer: TerminalRenderer,
    workflow: str,
    refined_prompt: str,
    context: ContextBundle,
    cooldowns: "CooldownManager",
    budget_usd: float | None = None,
    sigint: _SigintGuard | None = None,
    **_extra: Any,
) -> PlanResult:
    """critic: executor (streaming) → critic (oneshot JSON) → optional synthesizer."""
    from aimux.orchestrator.plan import (  # noqa: E402
        PlanCancelled, _COST_PREF_ORDER, _SigintGuard, _check_budget, _guarded_step, orchestration_config,
    )
    mode_cfg = orchestration_config(config, "critic")
    executor_cfg = mode_cfg.get("executor") or {}
    critic_cfg = mode_cfg.get("critic") or {}
    synth_cfg = mode_cfg.get("synthesizer")  # optional
    plan_id = plan.plan_id

    # Step 1: executor
    exec_step = ExecutionStep(role="executor", step_id=_new_step_id(1))
    exec_models = _resolve_role_models(config, executor_cfg, cooldowns=cooldowns)
    exec_prompt = refined_prompt or plan.raw_input
    if context.text:
        exec_prompt = f"{exec_prompt}\n\n# Context\n\n{context.text}"
    exec_result, after = _guarded_step(
        sigint,
        lambda: _run_step_streaming(
            config, exec_step, exec_prompt, exec_models, renderer,
            timeout_seconds=executor_cfg.get("timeout_seconds", 240),
            plan_id=plan_id, mode="critic",
        ),
        renderer=renderer, step_id=exec_step.step_id,
    )
    if after == "cancel":
        raise PlanCancelled(exec_step.step_id)
    if after == "skip":
        renderer.warning("  ↳ skipping executor — critic has nothing to review; aborting critic plan")
        return PlanResult(plan_id=plan_id, orchestration_mode="critic", status="aborted", steps=[exec_result], error="executor skipped")
    if exec_result.status != "ok":
        return PlanResult(plan_id=plan_id, orchestration_mode="critic", status="failed", steps=[exec_result], error=exec_result.error)
    renderer.info(f"✓ executor ({exec_result.model}) finished in {exec_result.latency_ms/1000:.1f}s")
    _check_budget(budget_usd, [exec_result], exec_step.step_id)

    # Step 2: critic (JSON, one retry on parse failure)
    critic_step = ExecutionStep(role="critic", step_id=_new_step_id(2), output_format="json")
    critic_models = _resolve_role_models(config, critic_cfg, cooldowns=cooldowns)
    critic_prompt = _render_role_template(
        "critic",
        raw_input=plan.raw_input,
        workflow=workflow,
        context=context.text,
        extras={"executor_output": exec_result.output},
        max_output_chars=critic_cfg.get("max_tokens", 2000),
    )
    critic_result = _run_step_oneshot(
        config, critic_step, critic_prompt, critic_models, renderer,
        timeout_seconds=critic_cfg.get("timeout_seconds", 60),
        plan_id=plan_id, mode="critic",
    )
    parsed = _parse_json_blob(critic_result.output) if critic_result.status == "ok" else None
    if critic_result.status == "ok" and parsed is None:
        renderer.warning("  ↳ critic produced non-JSON output; asking once more for valid JSON…")
        retry_prompt = critic_prompt + "\n\n# Reminder\n\nYour previous response was not valid JSON. Return only the JSON object as specified, no markdown fences, no commentary."
        critic_result = _run_step_oneshot(
            config, critic_step, retry_prompt, critic_models, renderer,
            timeout_seconds=critic_cfg.get("timeout_seconds", 60),
            plan_id=plan_id, mode="critic",
        )
        parsed = _parse_json_blob(critic_result.output) if critic_result.status == "ok" else None
        if parsed is None:
            critic_result.status = "failed"
            critic_result.error = "critic did not produce parseable JSON after 1 retry"
            return PlanResult(plan_id=plan_id, orchestration_mode="critic", status="aborted", steps=[exec_result, critic_result], error=critic_result.error)
    critic_result.parsed = parsed
    issues = (parsed or {}).get("issues") or []
    decision = (parsed or {}).get("overall", "pass").strip().lower()
    sev_counts: dict[str, int] = {}
    for issue in issues:
        sev = str(issue.get("severity", "?"))
        sev_counts[sev] = sev_counts.get(sev, 0) + 1
    summary_parts = [f"{n} {s}" for s, n in sorted(sev_counts.items(), key=lambda kv: -kv[1])]
    renderer.info(
        f"✓ critic ({critic_result.model}) finished in {critic_result.latency_ms/1000:.1f}s · "
        f"{len(issues)} issue(s){' (' + ', '.join(summary_parts) + ')' if summary_parts else ''} · decision: {decision}"
    )

    steps_so_far = [exec_result, critic_result]
    _check_budget(budget_usd, steps_so_far, critic_step.step_id)

    # Step 3: synthesizer (or executor 2nd pass) on revise/escalate
    if decision == "pass":
        renderer.info("critic passed; executor output was already streamed live")
        return PlanResult(
            plan_id=plan_id, orchestration_mode="critic", status="ok",
            steps=steps_so_far, final_output=exec_result.output,
            total_latency_ms=sum(s.latency_ms for s in steps_so_far),
            total_cost_usd=sum(s.cost_usd for s in steps_so_far),
        )

    final_role = "synthesizer" if synth_cfg else "executor"
    final_step = ExecutionStep(role=final_role, step_id=_new_step_id(3))
    final_role_cfg = synth_cfg or executor_cfg
    final_models = _resolve_role_models(config, final_role_cfg, cooldowns=cooldowns)
    if decision == "escalate":
        # Bias toward the strongest available model.
        strong_first = sorted(
            final_models,
            key=lambda m: _COST_PREF_ORDER["strong"].index(m.cost_tier)
            if m.cost_tier in _COST_PREF_ORDER["strong"] else 9,
        )
        final_models = strong_first
    critic_feedback_text = json.dumps(parsed or {}, indent=2, ensure_ascii=False)
    final_prompt = _render_role_template(
        "synthesizer" if final_role == "synthesizer" else "executor",
        raw_input=plan.raw_input,
        workflow=workflow,
        context=context.text,
        extras={
            "candidate_outputs": exec_result.output,
            "critic_feedback": critic_feedback_text,
        },
        max_output_chars=final_role_cfg.get("max_tokens", 6000),
    ) if final_role == "synthesizer" else (
        f"{plan.raw_input}\n\n# Earlier attempt\n\n{exec_result.output}\n\n"
        f"# Critic feedback (JSON)\n\n{critic_feedback_text}\n\n"
        f"Please address the critic's issues and return the corrected response."
    )
    final_result = _run_step_streaming(
        config, final_step, final_prompt, final_models, renderer,
        timeout_seconds=final_role_cfg.get("timeout_seconds", 240),
        plan_id=plan_id, mode="critic",
    )
    steps_so_far.append(final_result)
    return PlanResult(
        plan_id=plan_id, orchestration_mode="critic",
        status=final_result.status,
        steps=steps_so_far, final_output=final_result.output,
        total_latency_ms=sum(s.latency_ms for s in steps_so_far),
        total_cost_usd=sum(s.cost_usd for s in steps_so_far),
        error=final_result.error,
    )


def _run_consensus(
    *,
    plan: ExecutionPlan,
    config: dict[str, Any],
    renderer: TerminalRenderer,
    workflow: str,
    refined_prompt: str,
    context: ContextBundle,
    cooldowns: "CooldownManager",
    budget_usd: float | None = None,
    sigint: _SigintGuard | None = None,
    **_extra: Any,
) -> PlanResult:
    """consensus: N executors in parallel (oneshot) → synthesizer (streaming)."""
    from aimux.orchestrator.plan import (  # noqa: E402
        PlanCancelled, _COST_PREF_ORDER, _SigintGuard, _check_budget, orchestration_config,
    )
    mode_cfg = orchestration_config(config, "consensus")
    executors_cfg_list = mode_cfg.get("executors") or []
    synth_cfg = mode_cfg.get("synthesizer") or {}
    plan_id = plan.plan_id

    if not executors_cfg_list:
        # No executors configured — fall back to a single executor pass.
        executors_cfg_list = [{"cost_preference": "balanced"}]

    # Build per-executor inputs
    exec_prompt = refined_prompt or plan.raw_input
    if context.text:
        exec_prompt = f"{exec_prompt}\n\n# Context\n\n{context.text}"
    items: list[tuple[ExecutionStep, str, list[ModelProfile]]] = []
    for i, ecfg in enumerate(executors_cfg_list, start=1):
        step = ExecutionStep(role="executor", step_id=_new_step_id(i))
        models = _resolve_role_models(config, ecfg, cooldowns=cooldowns)
        # De-dupe: don't pick the same primary as a sibling executor.
        if i > 1 and models:
            seen_primaries = {it[2][0].id for it in items if it[2]}
            if models and models[0].id in seen_primaries:
                models = [m for m in models if m.id not in seen_primaries] + [m for m in models if m.id in seen_primaries]
        items.append((step, exec_prompt, models))
    renderer.info(f"▶ consensus: running {len(items)} executors in parallel…")
    exec_results = _run_steps_parallel(config, items, renderer, plan_id=plan_id, mode="consensus")
    # Parallel threads ignore SIGINT internally; check the flag once they all join.
    if sigint and sigint.consume():
        action = sigint.prompt(step_id="consensus-parallel")
        if action == "cancel":
            raise PlanCancelled("consensus-parallel")
        if action == "skip":
            renderer.warning("  ↳ skipping the parallel executors — synthesizer has nothing to consolidate; aborting")
            return PlanResult(plan_id=plan_id, orchestration_mode="consensus", status="aborted", steps=exec_results, error="executors skipped")

    ok_results = [r for r in exec_results if r.status == "ok"]
    if not ok_results:
        return PlanResult(
            plan_id=plan_id, orchestration_mode="consensus", status="failed",
            steps=exec_results, error="all parallel executors failed",
        )
    for r in ok_results:
        renderer.info(f"✓ executor {r.step_id} ({r.model}) finished in {r.latency_ms/1000:.1f}s")
    _check_budget(budget_usd, ok_results, "consensus-parallel")

    # Synthesizer
    synth_step = ExecutionStep(role="synthesizer", step_id=_new_step_id(len(items) + 1))
    synth_models = _resolve_role_models(config, synth_cfg, cooldowns=cooldowns)
    candidate_text = "\n\n---\n\n".join(
        f"## Candidate {idx + 1} ({r.model})\n\n{r.output}"
        for idx, r in enumerate(ok_results)
    )
    synth_prompt = _render_role_template(
        "synthesizer",
        raw_input=plan.raw_input,
        workflow=workflow,
        context=context.text,
        extras={"candidate_outputs": candidate_text, "critic_feedback": ""},
        max_output_chars=synth_cfg.get("max_tokens", 6000),
    )
    synth_result = _run_step_streaming(
        config, synth_step, synth_prompt, synth_models, renderer,
        timeout_seconds=synth_cfg.get("timeout_seconds", 120),
        plan_id=plan_id, mode="consensus",
    )
    all_steps = exec_results + [synth_result]
    return PlanResult(
        plan_id=plan_id, orchestration_mode="consensus",
        status=synth_result.status,
        steps=all_steps, final_output=synth_result.output,
        total_latency_ms=sum(s.latency_ms for s in all_steps),
        total_cost_usd=sum(s.cost_usd for s in all_steps),
        error=synth_result.error,
    )


# ─────────────────────────────────────────────────────────── plan output table

# ────────────────────────────────────────────── phase 3: orchestration recommender





__all__ = ["_run_consensus", "_run_critic", "_run_plan_then_execute"]
