"""Auto-mode recommender + plan preview + approve prompt."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.constants import ORCHESTRATION_IMPLEMENTED, ORCHESTRATION_MODES
from aimux.models.registry import load_models
from aimux.orchestrator.budgets import (
    _baseline_model_id,
    _estimate_cost_usd,
    _estimate_tokens,
)
from aimux.orchestrator.runner import _resolve_role_models
from aimux.types import PlanResult

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


_HIGH_RISK_KEYWORDS = [
    "security", "auth", "authentication", "authorization", "password",
    "secret", "token", "credential", "encrypt", "decrypt", "hash",
    "production", "deploy", "migrate", "database migration",
    "drop table", "delete", "truncate", "destroy", "purge",
    "permission", "role", "rbac", "acl", "firewall",
    "critical", "urgent", "breaking", "outage",
]

_PLANNING_KEYWORDS = [
    "plan", "design", "architecture", "architect", "refactor",
    "restructure", "reorganize", "scaffold", "project structure",
    "system design", "overhaul", "rewrite", "new project",
    "from scratch", "build a", "create a", "implement a",
    "full stack", "end to end", "pipeline", "workflow",
]

_CONSENSUS_KEYWORDS = [
    "review", "audit", "verify", "validate", "check",
    "correctness", "correct", "best practice", "optimize",
    "quality", "reliable", "safe", "correct", "accurate",
    "critical bug", "production bug",
]

_SIMPLE_KEYWORDS = [
    "what is", "how do i", "explain", "show me", "find",
    "list", "where is", "tell me", "why", "which",
    "hello", "hi", "thanks", "help",
]


@dataclass
class OrchestrationRecommendation:
    """Auto-mode recommender output."""
    workflow: str
    task_type: str
    complexity: str
    risk: str
    recommended_mode: str
    confidence: float
    reason: str


@dataclass
class _PreviewStep:
    """One row in the pre-flight plan preview table."""
    role: str
    model_id: str
    cost_usd: float
    cost_known: bool


@dataclass
class PlanPreview:
    """Pre-flight cost estimate shown before user approval."""
    mode: str
    steps: list[_PreviewStep]
    total_cost: float
    total_cost_known: bool
    baseline_model: str
    baseline_cost: float
    baseline_cost_known: bool




def _recommend_orchestration(task: str, workflow: str) -> OrchestrationRecommendation:
    """Heuristic recommender. Returns mode + confidence + 1-line reason.

    Cheap, deterministic, no LLM call. Easy to override in phase 4 with a
    learned policy that watches the cost/savings logs.
    """
    text = (task or "").lower()
    length = len(task or "")

    # Signals
    high_risk = any(k in text for k in _HIGH_RISK_KEYWORDS)
    planning_hint = any(k in text for k in _PLANNING_KEYWORDS)
    consensus_hint = any(k in text for k in _CONSENSUS_KEYWORDS)
    simple_hint = any(text.startswith(k) for k in _SIMPLE_KEYWORDS) or any(k in text for k in _SIMPLE_KEYWORDS)
    is_short = length < 80
    is_long = length > 240

    # Complexity / risk labels (also returned to the user)
    if high_risk or planning_hint or is_long:
        complexity = "high"
    elif length > 120 or workflow in ("implement", "debug", "review"):
        complexity = "medium"
    else:
        complexity = "low"
    risk = "high" if high_risk else ("medium" if workflow in ("review", "debug") or planning_hint else "low")

    # Recommendation — defaults to 'single' (PTY streaming, real-time output).
    # Multi-step modes are reserved for genuinely complex / high-risk tasks.
    mode = "single"
    confidence = 0.60
    reason = "default single-model run with real-time streaming"

    if simple_hint and is_short and not (high_risk or planning_hint):
        mode, confidence, reason = "single", 0.85, "looks like a lookup or quick explanation"
    elif consensus_hint or (workflow == "architecture" and high_risk):
        mode, confidence, reason = "consensus", 0.75, "decision call where multiple models cross-check each other"
    elif planning_hint or workflow == "architecture":
        mode, confidence, reason = "plan-then-execute", 0.75, "multi-step work — planner outlines, executor implements"
    elif high_risk:
        mode, confidence, reason = "critic", 0.70, "code change with potential security / production impact"
    elif workflow == "review":
        mode, confidence, reason = "critic", 0.65, "review benefits from a critic second pass"
    elif workflow == "summarize":
        mode, confidence, reason = "single", 0.80, "summarization is well-handled by one good model"

    # Sanity: never recommend an unimplemented mode
    if mode not in ORCHESTRATION_IMPLEMENTED:
        mode, confidence = "single", min(confidence, 0.5)

    return OrchestrationRecommendation(
        workflow=workflow, task_type=workflow, complexity=complexity, risk=risk,
        recommended_mode=mode, confidence=confidence, reason=reason,
    )


# Per-role token estimates for pre-flight cost preview. These are rough.
# Phase 4 replaces them with EMA of historical token counts per role+model.
_PREVIEW_TOKEN_HINTS: dict[str, tuple[int, int]] = {
    #  role               -> (input_chars,  output_chars)
    "planner":               (2_500, 1_500),
    "executor":              (4_000, 6_000),
    "critic":                (6_000, 1_500),
    "synthesizer":           (8_000, 4_000),
}






def _preview_plan(mode: str, raw_input: str, workflow: str, config: dict[str, Any]) -> PlanPreview:
    """Produce a pre-flight cost preview for the chosen mode.

    Uses _resolve_role_models to figure out which model would actually be
    picked per role, then applies _PREVIEW_TOKEN_HINTS for rough cost.
    """
    from aimux.orchestrator.plan import orchestration_config  # noqa: E402
    mode_cfg = orchestration_config(config, mode)
    preview_steps: list[_PreviewStep] = []
    user_chars = len(raw_input or "")

    def _pick(role_cfg: dict[str, Any]) -> str:
        models = _resolve_role_models(config, role_cfg or {})
        return models[0].id if models else "auto"

    def _est(model_id: str, in_chars: int, out_chars: int) -> tuple[float, bool]:
        return _estimate_cost_usd(model_id, in_chars, out_chars)

    if mode == "single":
        role_cfg = mode_cfg.get("executor") or {}
        mid = _pick(role_cfg)
        in_chars, out_chars = _PREVIEW_TOKEN_HINTS["executor"]
        in_chars += user_chars  # add the user's own input
        cost, known = _est(mid, in_chars, out_chars)
        preview_steps.append(_PreviewStep("executor", mid, cost, known))
    elif mode == "plan-then-execute":
        for role in ("planner", "executor"):
            role_cfg = mode_cfg.get(role) or {}
            mid = _pick(role_cfg)
            in_chars, out_chars = _PREVIEW_TOKEN_HINTS.get(role, (2_000, 2_000))
            if role == "executor":
                in_chars += user_chars
            cost, known = _est(mid, in_chars, out_chars)
            preview_steps.append(_PreviewStep(role, mid, cost, known))
    elif mode == "critic":
        for role in ("executor", "critic"):
            role_cfg = mode_cfg.get(role) or {}
            mid = _pick(role_cfg)
            in_chars, out_chars = _PREVIEW_TOKEN_HINTS.get(role, (2_000, 2_000))
            if role == "executor":
                in_chars += user_chars
            cost, known = _est(mid, in_chars, out_chars)
            preview_steps.append(_PreviewStep(role, mid, cost, known))
        # Conservative: assume revise → adds synthesizer (or 2nd executor)
        synth_cfg = mode_cfg.get("synthesizer") or mode_cfg.get("executor") or {}
        mid = _pick(synth_cfg)
        in_chars, out_chars = _PREVIEW_TOKEN_HINTS["synthesizer"]
        cost, known = _est(mid, in_chars, out_chars)
        preview_steps.append(_PreviewStep("synthesizer" if mode_cfg.get("synthesizer") else "executor", mid, cost, known))
    elif mode == "consensus":
        executors_cfg = mode_cfg.get("executors") or [{"cost_preference": "balanced"}]
        # Mirror _run_consensus dedup: don't show the same primary across siblings
        seen_primaries: set[str] = set()
        for i, ecfg in enumerate(executors_cfg, start=1):
            models = _resolve_role_models(config, ecfg or {})
            mid = "auto"
            for m in models:
                if m.id not in seen_primaries:
                    mid = m.id
                    break
            else:
                mid = models[0].id if models else "auto"
            seen_primaries.add(mid)
            in_chars, out_chars = _PREVIEW_TOKEN_HINTS["executor"]
            in_chars += user_chars
            cost, known = _est(mid, in_chars, out_chars)
            preview_steps.append(_PreviewStep(f"executor{i}", mid, cost, known))
        synth_cfg = mode_cfg.get("synthesizer") or {}
        mid = _pick(synth_cfg)
        in_chars, out_chars = _PREVIEW_TOKEN_HINTS["synthesizer"]
        cost, known = _est(mid, in_chars, out_chars)
        preview_steps.append(_PreviewStep("synthesizer", mid, cost, known))

    total_cost = sum(s.cost_usd for s in preview_steps)
    total_known = all(s.cost_known for s in preview_steps)

    # Baseline = the single-mode executor's pick (whatever the user usually uses)
    baseline_role_cfg = orchestration_config(config, "single").get("executor") or {}
    baseline_model = _pick(baseline_role_cfg)
    in_chars, out_chars = _PREVIEW_TOKEN_HINTS["executor"]
    in_chars += user_chars
    baseline_cost, baseline_known = _est(baseline_model, in_chars, out_chars)

    return PlanPreview(
        mode=mode, steps=preview_steps,
        total_cost=round(total_cost, 4), total_cost_known=total_known,
        baseline_model=baseline_model, baseline_cost=round(baseline_cost, 4),
        baseline_cost_known=baseline_known,
    )


def _format_dollars(cost: float, known: bool) -> str:
    if not known:
        return "$?"
    return f"~${cost:.4f}"


def _cost_note() -> str:
    return "token-value estimate only; OAuth/subscription plans are not charged per run"


def _render_preview(rec: OrchestrationRecommendation, preview: PlanPreview, renderer: TerminalRenderer) -> None:
    """Print the spec-formatted preview block before the approval prompt."""
    role_w = max((len(s.role) for s in preview.steps), default=10)
    model_w = max((len(s.model_id) for s in preview.steps), default=10)
    lines: list[str] = [
        f"task: {rec.task_type} ({rec.complexity} complexity, {rec.risk} risk)",
        f"recommended mode: {rec.recommended_mode}  (confidence {rec.confidence:.0%})",
        f"reason: {rec.reason}",
        "plan:",
    ]
    for i, s in enumerate(preview.steps, start=1):
        lines.append(
            f"  {i}. {s.role:<{role_w}}  {s.model_id:<{model_w}}  {_format_dollars(s.cost_usd, s.cost_known)}"
        )
    lines.append(f"estimated token value: {_format_dollars(preview.total_cost, preview.total_cost_known)}")
    lines.append(
        f"single-model token baseline ({preview.baseline_model}): "
        f"{_format_dollars(preview.baseline_cost, preview.baseline_cost_known)}"
    )
    lines.append(f"note: {_cost_note()}")
    renderer._section("Recommended Plan", lines, "summary")


def _approve_plan(
    rec: OrchestrationRecommendation,
    preview: PlanPreview,
    renderer: TerminalRenderer,
    *,
    auto_approve: bool = False,
    budget_usd: float | None = None,
) -> str | None:
    """Print the preview and ask the user to confirm.

    Returns the chosen orchestration mode (possibly different from recommended)
    or ``None`` if the user cancelled. ``auto_approve=True`` skips the prompt
    and returns the recommended mode (used by --yes / CI scripts).

    If ``budget_usd`` is set and the preview total exceeds it, the user is
    warned (or the run is aborted under ``auto_approve``).
    """
    _render_preview(rec, preview, renderer)
    over_budget = (
        budget_usd is not None
        and preview.total_cost_known
        and preview.total_cost > budget_usd
    )
    if over_budget:
        renderer.warning(
            f"estimated token value ~${preview.total_cost:.4f} exceeds budget ${budget_usd:.4f} "
            f"(cost.max_cost_usd_per_plan)."
        )
        if auto_approve:
            renderer.error("aborting under --yes: budget would be exceeded.")
            return None
    if auto_approve:
        renderer.info(f"auto-approving recommended mode: {rec.recommended_mode}")
        return rec.recommended_mode
    if os.environ.get("AIMUX_EMBEDDED_NATIVE") == "1" and os.environ.get("AIMUX_TUI_INPUT_BRIDGE") != "1":
        renderer.info(f"auto-approving recommended mode inside AIMUX: {rec.recommended_mode}")
        return rec.recommended_mode

    valid_modes = {m for m in ORCHESTRATION_IMPLEMENTED if m != "auto"}
    other_modes = ", ".join(sorted(valid_modes - {rec.recommended_mode}))
    prompt = f"Decision [Enter/Y run · n cancel · {other_modes or 'single'} override] > "
    try:
        answer = input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        renderer.warning("cancelled (no input)")
        return None

    if not answer or answer in {"y", "yes"}:
        return rec.recommended_mode
    if answer in {"n", "no", "cancel", "q", "quit"}:
        renderer.info("plan cancelled by user")
        return None
    if answer in valid_modes:
        renderer.info(f"running with override mode: {answer}")
        return answer
    renderer.warning(f"unrecognized response {answer!r}; cancelling")
    return None


def _render_plan_table(renderer: TerminalRenderer, result: PlanResult, baseline: tuple[str, float, bool, float, float | None] | None = None) -> None:
    """Print a single-block summary table after the plan completes.

    ``baseline`` is the tuple from :func:`_compute_baseline`:
        (baseline_model, baseline_cost, baseline_known, saving_usd, saving_pct).
    When provided, two extra lines (single-model baseline + savings) are
    appended below the totals so the user sees the dollar comparison.
    """
    if not result.steps:
        return
    name_w = max(len(s.role) for s in result.steps) + 2
    model_w = max((len(s.model or "—") for s in result.steps), default=8)
    lines: list[str] = [f"plan: {result.orchestration_mode}  ({len(result.steps)} step{'s' if len(result.steps) != 1 else ''})"]
    for i, s in enumerate(result.steps, start=1):
        extras = ""
        if s.role == "critic" and isinstance(s.parsed, dict):
            issues = s.parsed.get("issues") or []
            decision = s.parsed.get("overall", "?")
            sev_counts: dict[str, int] = {}
            for issue in issues:
                sev = str(issue.get("severity", "?"))
                sev_counts[sev] = sev_counts.get(sev, 0) + 1
            sev_str = ", ".join(f"{n} {k}" for k, n in sorted(sev_counts.items(), key=lambda kv: -kv[1]))
            extras = f"    issues: {sev_str or 'none'}, decision: {decision}"
        cost_str = f"~${s.cost_usd:.4f}" if s.cost_known else "$?"
        status_marker = "✓" if s.status == "ok" else "✗"
        lines.append(
            f"  {status_marker} step {i} ({s.role:<{name_w}}) "
            f"{(s.model or '—'):<{model_w}}  "
            f"{s.latency_ms/1000:>5.1f}s  {cost_str:>9}{extras}"
        )
    total_cost = sum(s.cost_usd for s in result.steps)
    total_known = all(s.cost_known for s in result.steps if s.status == "ok")
    total_str = f"~${total_cost:.4f}" if total_known else f"~${total_cost:.4f} (partial)"
    lines.append(f"total: {result.total_latency_ms/1000:.1f}s  token value {total_str}")

    if baseline is not None:
        baseline_model, baseline_cost, baseline_known, saving_usd, saving_pct = baseline
        if baseline_known:
            lines.append(f"single-model token baseline ({baseline_model}): ~${baseline_cost:.4f}")
            if saving_pct is not None:
                if saving_usd > 0:
                    lines.append(f"token-value saving: ~${saving_usd:.4f} ({saving_pct:+.0f}%)")
                else:
                    lines.append(f"token-value overhead: ~${-saving_usd:.4f} ({-saving_pct:+.0f}%)  (multi-step uses more token value than baseline)")
        else:
            lines.append(f"single-model token baseline ({baseline_model}): $? (no pricing for this model)")
    lines.append(f"note: {_cost_note()}")

    renderer._section("Execution Plan", lines, "summary")




__all__ = [
    "OrchestrationRecommendation",
    "PlanPreview",
    "_PreviewStep",
    "_approve_plan",
    "_format_dollars",
    "_preview_plan",
    "_recommend_orchestration",
    "_render_plan_table",
    "_render_preview",
]
