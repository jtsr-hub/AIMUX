"""``ExecutionPlan`` builder + ``run_plan`` orchestrator + budget guards."""

from __future__ import annotations

import json
import signal
import sys
import time
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config, refinement_config, routing_config
from aimux.constants import ORCHESTRATION_DEFAULT, ORCHESTRATION_IMPLEMENTED, ORCHESTRATION_MODES
from aimux.cooldowns.manager import CooldownManager
from aimux.launchers import run_route
from aimux.orchestrator.budgets import (
    _baseline_model_id,
    _budget_for_plan,
    _estimate_cost,
    _estimate_tokens,
    _log_plan,
    _log_step,
)
from aimux.orchestrator.modes import _run_consensus, _run_critic, _run_plan_then_execute
from aimux.orchestrator.recommender import (
    _approve_plan,
    _preview_plan,
    _recommend_orchestration,
    _render_plan_table,
    _render_preview,
)
from aimux.orchestrator.runner import _resolve_role_models
from aimux.rendering.renderer import get_renderer
from aimux.telemetry.runs import create_run_dir
from aimux.types import (
    ExecutionPlan,
    ExecutionStep,
    PlanResult,
    RefinementResult,
    StepResult,
    _new_plan_id,
    _new_step_id,
)
from aimux.workflow.classifier import classify_task
from aimux.workflow.context import prepare_context
from aimux.workflow.refiner import decide_refined_use, refine_task

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def _build_single_step_plan(task: str) -> ExecutionPlan:
    """Build the trivial one-step plan that represents today's single-model flow."""
    return ExecutionPlan(
        plan_id=_new_plan_id(),
        orchestration_mode="single",
        steps=[ExecutionStep(role="executor", step_id=_new_step_id(1))],
        raw_input=task,
    )


# ────────────────────────────────────────────────────────── orchestration config

# Built-in defaults for each orchestration mode. The user's config (under the
# top-level `modes:` block) merges into this per role/key — never replaces a
# whole role block. Model ids here are aspirational; the runner falls back to
# any enabled model if these aren't configured locally.

MODE_DEFAULTS: dict[str, dict[str, Any]] = {
    "single": {
        "executor": {
            "preferred": [],          # falls through to global routing
            "fallback": [],
        },
    },
    "plan-then-execute": {
        "planner": {
            "preferred_capabilities": ["summarization", "instruction_following", "reasoning"],
            "cost_preference": "cheap",
            "max_tokens": 1500,
            "timeout_seconds": 60,
        },
        "executor": {
            "preferred_capabilities": ["coding", "reasoning"],
            "cost_preference": "strong",
            "timeout_seconds": 240,
        },
    },
    "critic": {
        "executor": {
            "preferred_capabilities": ["coding", "reasoning"],
            "cost_preference": "balanced",
            "timeout_seconds": 240,
        },
        "critic": {
            "preferred_capabilities": ["review", "reasoning"],
            "cost_preference": "cheap",
            "max_tokens": 2000,
            "timeout_seconds": 60,
            "output_format": "json",
        },
        # synthesizer is optional; if absent, executor runs a 2nd pass.
    },
    "consensus": {
        "executors": [
            {"preferred_capabilities": ["coding", "reasoning"], "cost_preference": "balanced"},
            {"preferred_capabilities": ["coding", "reasoning"], "cost_preference": "balanced"},
        ],
        "synthesizer": {
            "preferred_capabilities": ["review", "summarization", "reasoning"],
            "cost_preference": "balanced",
            "timeout_seconds": 120,
        },
    },
}


def orchestration_config(config: dict[str, Any], mode_name: str) -> dict[str, Any]:
    """Return the merged config for a mode (built-in defaults ∪ user overrides).

    The user merges per role + per key — not whole-block replacement. So a user
    can tweak just `modes.critic.critic.max_tokens` without losing the rest of
    the defaults. Lists (e.g. `executors`) ARE replaced wholesale when the user
    sets them, because list semantics for "preferred" / "fallback" mean
    explicit order.
    """
    defaults = MODE_DEFAULTS.get(mode_name, {})
    user_modes = (config.get("modes") or {})
    user_block = user_modes.get(mode_name) or {}
    merged: dict[str, Any] = {}
    keys = set(defaults.keys()) | set(user_block.keys())
    for key in keys:
        default_role = defaults.get(key)
        user_role = user_block.get(key)
        if isinstance(default_role, dict) and isinstance(user_role, dict):
            merged[key] = {**default_role, **user_role}
        elif user_role is not None:
            merged[key] = user_role  # list (executors:) or scalar — user wins as-is
        else:
            merged[key] = default_role
    return merged


# ─────────────────────────────────────────────────────── rough cost estimation

# Phase 2 ships with rough $ / 1M token figures. Phase 4 replaces this with the
# adapter's actual reported tokens. Values are for input/output combined,


class BudgetExceeded(Exception):
    """Raised when the cumulative plan cost crosses the configured budget."""
    def __init__(self, spent_usd: float, budget_usd: float, step_id: str | None = None):
        self.spent_usd = spent_usd
        self.budget_usd = budget_usd
        self.step_id = step_id
        super().__init__(
            f"budget exceeded: spent ~${spent_usd:.4f} > max ${budget_usd:.4f}"
            + (f" (after step {step_id})" if step_id else "")
        )


class PlanCancelled(Exception):
    """Raised when the user cancels a multi-step plan via Ctrl+C → cancel."""
    def __init__(self, step_id: str | None = None):
        self.step_id = step_id
        super().__init__(f"plan cancelled by user" + (f" at step {step_id}" if step_id else ""))


class _SigintGuard:
    """Catch Ctrl+C during multi-step execution.

    Inside the ``with`` block, SIGINT sets ``self.cancel_requested = True``
    instead of raising KeyboardInterrupt. The current step is allowed to
    finish, then a mode runner can call :meth:`prompt` to ask the user what
    to do: cancel all / skip this step / retry it. The original handler is
    restored on exit.
    """
    def __init__(self) -> None:
        self.cancel_requested = False
        self._prev_handler = None

    def _handler(self, signum: int, frame: Any) -> None:
        self.cancel_requested = True
        sys.stdout.write("\n(cancel requested — will prompt after the current step)\n")
        sys.stdout.flush()

    def __enter__(self) -> "_SigintGuard":
        self._prev_handler = signal.signal(signal.SIGINT, self._handler)
        return self

    def __exit__(self, *args: Any) -> bool:
        if self._prev_handler is not None:
            signal.signal(signal.SIGINT, self._prev_handler)
        return False

    def consume(self) -> bool:
        """Atomically check + reset the cancel flag."""
        flag = self.cancel_requested
        self.cancel_requested = False
        return flag

    def prompt(self, step_id: str | None = None) -> str:
        """Ask the user what to do. Returns 'cancel' | 'skip' | 'retry' | 'continue'."""
        try:
            answer = input("\n[c]ancel all / [s]kip step / [r]etry / [enter]=continue ? > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return "cancel"
        if answer in {"c", "cancel", "q", "quit"}:
            return "cancel"
        if answer in {"s", "skip"}:
            return "skip"
        if answer in {"r", "retry"}:
            return "retry"
        return "continue"


def _guarded_step(
    guard: _SigintGuard | None,
    do_step,
    renderer: "TerminalRenderer | None" = None,
    step_id: str | None = None,
) -> tuple["StepResult", str]:
    """Run ``do_step()`` once, then if SIGINT was caught, prompt for action.

    Returns ``(StepResult, action)`` where action is one of:
      * ``"continue"`` — proceed to the next step normally
      * ``"skip"``     — caller should mark the step as skipped and move on
      * ``"cancel"``   — caller should raise :class:`PlanCancelled`
    'retry' is handled internally by re-invoking ``do_step``.
    """
    while True:
        result = do_step()
        if guard is None or not guard.consume():
            return result, "continue"
        action = guard.prompt(step_id=step_id)
        if action == "retry":
            if renderer:
                renderer.info(f"↺ retrying step {step_id}…")
            continue
        return result, action


def _check_budget(budget_usd: float | None, accumulated_steps: list[StepResult], step_id: str | None = None) -> None:
    """Raise BudgetExceeded when the running cost crosses the threshold."""
    if budget_usd is None:
        return
    spent = sum(s.cost_usd for s in accumulated_steps if s.status == "ok")
    if spent > budget_usd:
        raise BudgetExceeded(spent, budget_usd, step_id)


def _compute_baseline(config: dict[str, Any], steps: list[StepResult]) -> tuple[str, float, bool, float, float | None]:
    """Phase 4: estimate what running the *same work* through a single baseline
    model would have cost. Returns (baseline_model, baseline_cost, cost_known,
    saving_usd, saving_pct).

    Definition: prompt tokens = the executor step's prompt tokens (the user's
    real input + context). Completion tokens = sum of completion tokens across
    all ok steps (the cumulative work the plan produced).
    """
    baseline_model = _baseline_model_id(config)
    if not steps:
        return baseline_model, 0.0, False, 0.0, None
    ok_steps = [s for s in steps if s.status == "ok"]
    # Use the executor step's prompt tokens as the "input" baseline — fallback to first ok step
    exec_steps = [s for s in ok_steps if s.role == "executor"]
    prompt_basis = (exec_steps[0].tokens_prompt if exec_steps else (ok_steps[0].tokens_prompt if ok_steps else 0))
    completion_basis = sum(s.tokens_completion for s in ok_steps)
    baseline_cost, baseline_known = _estimate_cost(baseline_model, prompt_basis, completion_basis)
    actual_cost = sum(s.cost_usd for s in ok_steps)
    saving = baseline_cost - actual_cost
    saving_pct = (saving / baseline_cost * 100) if baseline_cost > 0 else None
    return baseline_model, baseline_cost, baseline_known, saving, saving_pct


# ────────────────────────────────────────────────── role / step execution helpers

_COST_PREF_ORDER = {
    "cheap": ("low", "medium", "high"),
    "balanced": ("medium", "low", "high"),
    "strong": ("high", "medium", "low"),
}



def run_plan(
    plan: ExecutionPlan,
    *,
    dry_run: bool = False,
    routing: str | None = None,
    preferred_provider: str | None = None,
    refinement_mode: str | None = None,
    model_override: str | None = None,
    auto_approve: bool = False,
) -> None:
    """Execute an ExecutionPlan.

    * ``single``                — delegates to :func:`run_route` (PTY streaming).
    * ``plan-then-execute``     — planner (one-shot) → executor (PTY streaming).
    * ``critic``                — executor (one-shot) → critic (one-shot JSON)
                                  → synthesizer / 2nd-pass (streaming).
    * ``consensus``             — N executors in parallel (one-shot) →
                                  synthesizer (streaming).
    * ``auto``                  — classifier recommends a mode; user approves
                                  (or ``--yes`` / ``auto_approve=True`` skips).

    The ``routing`` arg is the routing strategy (cheap/balanced/strong/auto);
    it is passed to ``run_route`` under the legacy kwarg ``mode``.
    """
    om = plan.orchestration_mode or "single"
    if om not in ORCHESTRATION_MODES:
        renderer = get_renderer(load_config())
        renderer.warning(f"unknown orchestration mode '{om}'; falling back to 'single'.")
        om = "single"

    # ── auto-mode: classify, recommend, approve, then continue with chosen mode
    auto_meta: dict[str, Any] | None = None
    if om == "auto":
        config = load_config()
        renderer = get_renderer(config)
        renderer.info("classifying…")
        workflow_guess = classify_task(plan.raw_input)
        rec = _recommend_orchestration(plan.raw_input, workflow_guess)
        preview = _preview_plan(rec.recommended_mode, plan.raw_input, workflow_guess, config)
        chosen = _approve_plan(
            rec, preview, renderer,
            auto_approve=auto_approve,
            budget_usd=_budget_for_plan(config),
        )
        if chosen is None:
            renderer.warning("cancelled.")
            return
        auto_meta = {
            "recommended": rec.recommended_mode,
            "confidence": rec.confidence,
            "reason": rec.reason,
            "task_type": rec.task_type,
            "complexity": rec.complexity,
            "risk": rec.risk,
            "user_choice": chosen,
            "auto_approved": auto_approve,
            "preview": {
                "total_cost_usd": preview.total_cost,
                "baseline_model": preview.baseline_model,
                "baseline_cost_usd": preview.baseline_cost,
            },
        }
        plan.orchestration_mode = chosen
        om = chosen

    if om == "single":
        if not plan.steps or plan.steps[0].role != "executor":
            raise ValueError("single-orchestration plan must start with an 'executor' step")
        step = plan.steps[0]
        single_started = time.monotonic()
        run_route(
            task=plan.raw_input,
            dry_run=dry_run,
            mode=routing,
            preferred_provider=preferred_provider,
            refinement_mode=refinement_mode,
            model_override=model_override or step.model_id,
        )
        single_elapsed_ms = int((time.monotonic() - single_started) * 1000)

        # Synthesize a step/plan log entry for single-mode so phase-4 analytics
        # see all runs. Pull model + token info from the run files we just wrote.
        # _mono.LAST_RUN_STATE is set on a successful run_route; may be None on failure.
        if not dry_run and _mono.LAST_RUN_STATE:
            run_dir_str = _mono.LAST_RUN_STATE.get("run_dir")
            run_dir = Path(run_dir_str) if run_dir_str else None
            used_model_id = _mono.LAST_RUN_STATE.get("model_id") or "unknown"
            provider = _mono.LAST_RUN_STATE.get("provider")
            try:
                prompt_chars = (run_dir / "prompt.txt").stat().st_size if run_dir else len(plan.raw_input)
            except OSError:
                prompt_chars = len(plan.raw_input)
            try:
                transcript_chars = (run_dir / "transcript.log").stat().st_size if run_dir else 0
            except OSError:
                transcript_chars = 0
            ptok = _estimate_tokens(prompt_chars)
            ctok = _estimate_tokens(transcript_chars)
            cost, known = _estimate_cost(used_model_id, ptok, ctok)
            single_result = StepResult(
                step_id=step.step_id, role="executor", status="ok",
                model=used_model_id, provider=provider,
                latency_ms=single_elapsed_ms,
                tokens_prompt=ptok, tokens_completion=ctok,
                cost_usd=cost, cost_known=known,
                output=f"[streamed live — see {run_dir_str}]",
            )
            _log_step(plan.plan_id, "single", single_result)
            baseline = _compute_baseline(load_config(), [single_result])
            baseline_model, baseline_cost, baseline_known, saving_usd, saving_pct = baseline
            _log_plan(
                plan_id=plan.plan_id, mode="single", status="ok",
                steps=[single_result],
                total_latency_ms=single_elapsed_ms,
                total_cost_usd=cost,
                baseline_model=baseline_model, baseline_cost_usd=baseline_cost,
                baseline_cost_known=baseline_known,
                saving_usd=saving_usd, saving_pct=saving_pct,
                auto=auto_meta, run_dir=run_dir,
            )

        # When auto-recommended into single, drop a small breadcrumb so phase-4
        # analytics still see the recommendation in the per-run dir too.
        if auto_meta is not None and _mono.LAST_RUN_STATE:
            try:
                last_run = _mono.LAST_RUN_STATE.get("run_dir")
                if last_run:
                    p = Path(last_run) / "plan.json"
                    p.write_text(json.dumps({"auto": auto_meta, "orchestration_mode": "single"}, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass
        return

    if dry_run:
        # Multi-step dry-run isn't meaningful in phase 2 — just preview the plan shape.
        renderer = get_renderer(load_config())
        renderer.info(f"[dry-run] plan: orchestration={om}, raw_input={plan.raw_input!r}")
        return

    # ── Multi-step shared pre-work (assumptions C-G in the phase 1 design doc):
    #   classify + create run dir + refine prompt + load context — all global.
    config = load_config()
    renderer = get_renderer(config)
    renderer.banner({
        "mode": routing or routing_config(config).get("mode", config.get("default_mode", "balanced")),
        "workflow": "auto",
        "model": model_override or "auto",
        "refinement": refinement_mode or refinement_config(config).get("mode", "auto"),
    })
    renderer.user_input(plan.raw_input)
    workflow = classify_task(plan.raw_input)
    renderer.workflow_detected(workflow)
    plan.workflow = workflow
    run_dir = create_run_dir(workflow)
    try:
        (run_dir / "steps").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    refinement = refine_task(config, plan.raw_input, workflow, run_dir, override_mode=refinement_mode, renderer=renderer)
    renderer.prompt_refined(refinement)
    effective_refine = refinement_mode or refinement.mode

    def _regen() -> RefinementResult:
        return refine_task(config, plan.raw_input, workflow, run_dir, override_mode=refinement_mode, renderer=renderer)

    task_text, used_refined, final_refined = decide_refined_use(refinement, effective_refine, renderer=renderer, regenerate=_regen)
    refinement.effective_task = task_text
    refinement.used_refined = used_refined
    refinement.refined_prompt = final_refined
    plan.refined_prompt = final_refined or plan.raw_input

    context = prepare_context(workflow, run_dir, renderer=renderer)
    renderer.context_loaded(context)

    cooldowns = CooldownManager(config)
    budget_usd = _budget_for_plan(config)
    with _SigintGuard() as guard:
        kwargs = dict(
            plan=plan, config=config, renderer=renderer,
            workflow=workflow, refined_prompt=plan.refined_prompt,
            context=context, cooldowns=cooldowns,
            routing=routing, model_override=model_override,
            refinement_mode=refinement_mode, preferred_provider=preferred_provider,
            run_dir=run_dir,
            budget_usd=budget_usd,
            sigint=guard,
        )
        try:
            if om == "plan-then-execute":
                result = _run_plan_then_execute(**kwargs)
            elif om == "critic":
                result = _run_critic(**kwargs)
            elif om == "consensus":
                result = _run_consensus(**kwargs)
            else:
                raise NotImplementedError(f"orchestration mode '{om}' has no runner")
        except BudgetExceeded as exc:
            renderer.error(
                f"budget exceeded — plan aborted after spending ~${exc.spent_usd:.4f} of ${exc.budget_usd:.4f}",
                {"step": exc.step_id or "(unknown)"},
            )
            result = PlanResult(
                plan_id=plan.plan_id, orchestration_mode=om,
                status="aborted", steps=[], error=str(exc),
            )
        except PlanCancelled as exc:
            renderer.warning(f"plan cancelled by user{' at step ' + exc.step_id if exc.step_id else ''}.")
            result = PlanResult(
                plan_id=plan.plan_id, orchestration_mode=om,
                status="cancelled", steps=[], error=str(exc),
            )

    baseline = _compute_baseline(config, result.steps)
    _render_plan_table(renderer, result, baseline=baseline)

    # Append the plan-level summary to the global JSONL log for analytics.
    baseline_model, baseline_cost, baseline_known, saving_usd, saving_pct = baseline
    _log_plan(
        plan_id=result.plan_id, mode=result.orchestration_mode,
        status=result.status, steps=result.steps,
        total_latency_ms=result.total_latency_ms,
        total_cost_usd=result.total_cost_usd,
        baseline_model=baseline_model, baseline_cost_usd=baseline_cost,
        baseline_cost_known=baseline_known,
        saving_usd=saving_usd, saving_pct=saving_pct,
        auto=auto_meta, run_dir=run_dir,
    )

    # Persist a compact plan summary alongside the existing per-run files.
    try:
        plan_summary = {
            "plan_id": result.plan_id,
            "orchestration_mode": result.orchestration_mode,
            "status": result.status,
            "total_latency_ms": result.total_latency_ms,
            "total_cost_usd": result.total_cost_usd,
            "baseline_model": baseline_model,
            "baseline_cost_usd": round(baseline_cost, 4),
            "baseline_cost_known": baseline_known,
            "saving_usd": round(saving_usd, 4),
            "saving_pct": round(saving_pct, 1) if saving_pct is not None else None,
            "auto": auto_meta,  # None when user picked the mode explicitly
            "steps": [
                {
                    "step_id": s.step_id, "role": s.role, "status": s.status,
                    "model": s.model, "provider": s.provider,
                    "latency_ms": s.latency_ms,
                    "tokens_prompt": s.tokens_prompt,
                    "tokens_completion": s.tokens_completion,
                    "cost_usd": s.cost_usd,
                    "cost_known": s.cost_known, "error": s.error,
                    "output_chars": len(s.output or ""),
                    "parsed": s.parsed,
                }
                for s in result.steps
            ],
            "error": result.error,
        }
        (run_dir / "plan.json").write_text(json.dumps(plan_summary, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass






__all__ = [
    "BudgetExceeded",
    "MODE_DEFAULTS",
    "PlanCancelled",
    "_SigintGuard",
    "_build_single_step_plan",
    "_check_budget",
    "_compute_baseline",
    "_guarded_step",
    "orchestration_config",
    "run_plan",
]
