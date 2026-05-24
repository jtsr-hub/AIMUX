"""Execution plan orchestrator.

Submodules:

- :mod:`aimux.orchestrator.budgets` — cost estimates + plan/step JSONL logs.
- :mod:`aimux.orchestrator.runner` — per-step runners (oneshot/streaming/parallel).
- :mod:`aimux.orchestrator.modes` — plan-then-execute, critic, consensus.
- :mod:`aimux.orchestrator.recommender` — auto-mode recommender + preview + approval.
- :mod:`aimux.orchestrator.plan` — ``run_plan`` orchestration entry + budget guards.
"""

from __future__ import annotations

from aimux.orchestrator.budgets import (
    _MODEL_PRICING_HINTS,
    _append_jsonl,
    _baseline_model_id,
    _estimate_cost,
    _estimate_cost_usd,
    _estimate_tokens,
    _log_plan,
    _budget_for_plan,
    _log_step,
    _rate_for_model,
)
from aimux.orchestrator.modes import (
    _run_consensus,
    _run_critic,
    _run_plan_then_execute,
)
from aimux.orchestrator.plan import (
    BudgetExceeded,
    MODE_DEFAULTS,
    PlanCancelled,
    _SigintGuard,
    _build_single_step_plan,
    _check_budget,
    _compute_baseline,
    _guarded_step,
    orchestration_config,
    run_plan,
)
from aimux.orchestrator.recommender import (
    OrchestrationRecommendation,
    PlanPreview,
    _PreviewStep,
    _approve_plan,
    _format_dollars,
    _preview_plan,
    _recommend_orchestration,
    _render_plan_table,
    _render_preview,
)
from aimux.orchestrator.runner import (
    _parse_json_blob,
    _render_role_template,
    _resolve_role_models,
    _run_step_oneshot,
    _run_step_streaming,
    _run_steps_parallel,
)

__all__ = [
    "BudgetExceeded",
    "MODE_DEFAULTS",
    "OrchestrationRecommendation",
    "PlanCancelled",
    "PlanPreview",
    "_MODEL_PRICING_HINTS",
    "_PreviewStep",
    "_SigintGuard",
    "_append_jsonl",
    "_approve_plan",
    "_baseline_model_id",
    "_budget_for_plan",
    "_build_single_step_plan",
    "_check_budget",
    "_compute_baseline",
    "_estimate_cost",
    "_estimate_cost_usd",
    "_estimate_tokens",
    "_format_dollars",
    "_guarded_step",
    "_log_plan",
    "_log_step",
    "_parse_json_blob",
    "_preview_plan",
    "_rate_for_model",
    "_recommend_orchestration",
    "_render_plan_table",
    "_render_preview",
    "_render_role_template",
    "_resolve_role_models",
    "_run_consensus",
    "_run_critic",
    "_run_plan_then_execute",
    "_run_step_oneshot",
    "_run_step_streaming",
    "_run_steps_parallel",
    "orchestration_config",
    "run_plan",
]
