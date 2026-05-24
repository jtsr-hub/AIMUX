"""Cost estimation, pricing hints, plan/step JSONL logs, budget cap."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aimux import _monolith as _mono
from aimux.constants import COST_PENALTIES
from aimux.cooldowns.manager import utc_now
from aimux.models.registry import load_models
from aimux.models.scoring import tool_available
from aimux.paths import HISTORY_LOG, PLANS_LOG, STEPS_LOG
from aimux.types import PlanResult, StepResult


# averaged because we don't (yet) split. None ⇒ cost unknown for this model.
_MODEL_PRICING_HINTS: list[tuple[tuple[str, ...], float]] = [
    # (substrings to match in lowercase id/name, $ per 1M tokens (rough avg))
    (("opus",), 30.0),
    (("o1-pro", "claude-3-opus"), 30.0),
    (("o1",), 20.0),
    (("o3",), 25.0),
    (("deepseek-r", "-r1"), 5.0),
    (("sonnet",), 9.0),
    (("gpt-4-turbo",), 12.0),
    (("4o-2024", "4o "), 6.0),
    (("4o",), 6.0),
    (("gpt-4",), 12.0),
    (("haiku",), 0.75),
    (("flash",), 0.40),
    (("mini",), 0.40),
    (("nano", "tiny", "lite"), 0.20),
    (("phi",), 0.30),
]


def _estimate_tokens(text: str | int) -> int:
    """Rough token estimate. Accepts a string OR a precomputed char count."""
    if isinstance(text, int):
        return max(0, text // 4)
    return max(0, len(text or "") // 4)


def _rate_for_model(model_id: str) -> float | None:
    """Look up the per-1M-token rate ($) for a model id, or None if unknown."""
    name = (model_id or "").lower()
    for keys, value in _MODEL_PRICING_HINTS:
        if any(k in name for k in keys):
            return value
    return None


def _estimate_cost(model_id: str, prompt_tokens: int, completion_tokens: int) -> tuple[float, bool]:
    """Estimate USD cost given token counts. Returns (cost_usd, cost_known)."""
    rate = _rate_for_model(model_id)
    if rate is None:
        return (0.0, False)
    total = max(0, prompt_tokens) + max(0, completion_tokens)
    return (round((total / 1_000_000) * rate, 4), True)


def _estimate_cost_usd(model_id: str, prompt_chars: int, output_chars: int) -> tuple[float, bool]:
    """Back-compat wrapper used by phase 2/3 callers that count chars."""
    return _estimate_cost(model_id, _estimate_tokens(prompt_chars), _estimate_tokens(output_chars))


# ────────────────────────────────────────────────────── per-step / per-plan JSONL

def _baseline_model_id(config: dict[str, Any]) -> str:
    """Resolve the baseline-model for cost comparisons.

    Precedence (per phase 4 spec):
      1. cost.baseline_model in user config
      2. modes.single.executor.preferred[0]
      3. the highest-priority enabled medium-cost model (sensible workhorse)
      4. the highest-priority enabled model regardless of cost
      5. "unknown"
    """
    cost_cfg = (config.get("cost") or {})
    explicit = cost_cfg.get("baseline_model")
    if explicit:
        return str(explicit)
    from aimux.orchestrator.plan import orchestration_config  # noqa: E402
    single_cfg = orchestration_config(config, "single").get("executor") or {}
    preferred = single_cfg.get("preferred") or []
    if preferred:
        return str(preferred[0])
    candidates = [m for m in load_models(config) if m.enabled and tool_available(config, m)]
    if not candidates:
        return "unknown"
    # Prefer a medium-cost workhorse for a fair baseline comparison — picking
    # opus or another flagship would understate the savings of multi-step modes
    # that DO end up calling those models internally.
    medium = sorted([m for m in candidates if m.cost_tier == "medium"], key=lambda m: -m.priority)
    if medium:
        return medium[0].id
    return sorted(candidates, key=lambda m: -m.priority)[0].id


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _log_step(plan_id: str, mode: str, step: StepResult) -> None:
    """Append one step entry to .aimux/sessions/steps.jsonl (phase 4 schema)."""
    entry = {
        "ts": utc_now().isoformat(),
        "plan_id": plan_id,
        "step_id": step.step_id,
        "role": step.role,
        "mode": mode,
        "model": step.model,
        "provider": step.provider,
        "latency_ms": step.latency_ms,
        "tokens": {
            "prompt": step.tokens_prompt,
            "completion": step.tokens_completion,
        },
        "cost_usd": step.cost_usd,
        "cost_known": step.cost_known,
        "status": step.status,
    }
    _append_jsonl(STEPS_LOG, entry)


def _log_plan(
    *,
    plan_id: str,
    mode: str,
    status: str,
    steps: list[StepResult],
    total_latency_ms: int,
    total_cost_usd: float,
    baseline_model: str,
    baseline_cost_usd: float,
    baseline_cost_known: bool,
    saving_usd: float,
    saving_pct: float | None,
    auto: dict[str, Any] | None,
    run_dir: Path | None,
) -> None:
    """Append one plan-level entry to .aimux/sessions/plans.jsonl."""
    entry = {
        "ts": utc_now().isoformat(),
        "plan_id": plan_id,
        "mode": mode,
        "status": status,
        "step_count": len(steps),
        "total_latency_ms": total_latency_ms,
        "total_cost_usd": round(total_cost_usd, 4),
        "total_cost_known": all(s.cost_known for s in steps if s.status == "ok"),
        "baseline_model": baseline_model,
        "baseline_cost_usd": round(baseline_cost_usd, 4),
        "baseline_cost_known": baseline_cost_known,
        "saving_usd": round(saving_usd, 4),
        "saving_pct": round(saving_pct, 1) if saving_pct is not None else None,
        "auto": auto,
        "run_dir": str(run_dir) if run_dir else None,
    }
    _append_jsonl(PLANS_LOG, entry)


def _budget_for_plan(config: dict[str, Any]) -> float | None:
    """Resolve `cost.max_cost_usd_per_plan` budget (None = no budget)."""
    cost_cfg = (config.get("cost") or {})
    raw = cost_cfg.get("max_cost_usd_per_plan")
    if raw is None:
        return None
    try:
        v = float(raw)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None




__all__ = [
    "_MODEL_PRICING_HINTS",
    "_append_jsonl",
    "_baseline_model_id",
    "_budget_for_plan",
    "_estimate_cost",
    "_estimate_cost_usd",
    "_estimate_tokens",
    "_log_plan",
    "_log_step",
    "_rate_for_model",
]
