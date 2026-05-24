"""Capability-weighted scoring + workflow task profiling for routing."""

from __future__ import annotations

import shlex
import shutil
from typing import Any

from aimux.config.tools import tool_runtime_config
from aimux.constants import (
    COST_PENALTIES,
    LATENCY_PENALTY,
    MODES,
    WORKFLOW_CAPABILITY_WEIGHTS,
)
from aimux.types import ContextBundle, ModelProfile, RoutingRequest, ScoredModel


def normalize_mode(mode: str | None, config: dict[str, Any]) -> str:
    selected = mode or str(config.get("default_mode", "balanced"))
    if selected not in MODES:
        print(f"Unknown mode {selected!r}; using balanced.")
        return "balanced"
    return selected


def task_profile(workflow: str, task: str, context: ContextBundle | None = None) -> dict[str, Any]:
    text = task.lower()
    padded_text = f" {text} "
    capabilities_by_workflow = {
        "plan": ["planning", "reasoning"],
        "implement": ["coding", "tool_use", "autonomous_coding"],
        "review": ["code_review", "safety_review"],
        "debug": ["debugging", "coding", "execution", "tool_use"],
        "architecture": ["architecture", "deep_reasoning"],
        "summarize": ["summarization"],
    }
    required = list(capabilities_by_workflow.get(workflow, ["balanced"]))
    if any(
        marker in text
        for marker in (
            "security review",
            "security audit",
            "security risk",
            "risk review",
            "auth",
            "permission",
            "privacy",
            "exploit",
        )
    ):
        required.extend(["security_review", "safety_review"])
    if any(
        phrase in padded_text
        for phrase in (" repo ", " repository ", " whole ", " entire ", " bulk ", " large ", " codebase ")
    ) or "long context" in text:
        required.append("long_context")
    if any(word in text for word in ("quick", "fast", "small", "simple", "lightweight")):
        required.append("fast_iteration")

    complexity = 1
    if workflow in {"implement", "debug", "review"}:
        complexity = 2
    if workflow == "architecture":
        complexity = 3
    if any(
        word in text for word in ("deep", "think", "architecture", "scalability", "database", "migration")
    ) or any(marker in text for marker in ("security review", "security audit", "security risk")):
        complexity = max(complexity, 3)
    if len(task) > 160:
        complexity = max(complexity, 2)

    latency_need = "medium"
    if any(word in text for word in ("quick", "fast", "simple", "small", "brief")):
        latency_need = "high"
    if any(word in text for word in ("deep", "thorough", "careful", "architecture")):
        latency_need = "low"

    context_need = "low"
    if workflow in {"review", "debug", "architecture"}:
        context_need = "medium"
    if workflow == "summarize" or "long_context" in required:
        context_need = "high"
    if context and (context.truncated or len(context.text) > 25_000):
        context_need = "high"
    elif context and len(context.text) > 8_000:
        context_need = "medium"

    return {
        "required_capabilities": sorted(set(required)),
        "complexity": complexity,
        "latency_need": latency_need,
        "context_need": context_need,
        "safety_sensitive": any(cap in required for cap in ("security_review", "safety_review")),
    }


def effective_mode(requested_mode: str, profile: dict[str, Any]) -> str:
    if requested_mode != "auto":
        return requested_mode
    if profile["complexity"] >= 3 or profile["safety_sensitive"]:
        return "strong"
    if profile["latency_need"] == "high" and profile["complexity"] <= 1:
        return "cheap"
    return "balanced"


def related_capability_score(required: str, strengths: set[str]) -> float:
    related = {
        "planning": {"cheap_bulk_reasoning", "reasoning", "balanced"},
        "reasoning": {"deep_reasoning", "planning", "balanced"},
        "deep_reasoning": {"architecture", "reasoning"},
        "architecture": {"deep_reasoning", "planning"},
        "coding": {"autonomous_coding", "debugging", "tool_use", "balanced"},
        "autonomous_coding": {"coding", "execution", "tool_use"},
        "debugging": {"coding", "execution", "tool_use"},
        "execution": {"tool_use", "debugging", "autonomous_coding"},
        "code_review": {"security_review", "safety_review"},
        "safety_review": {"code_review", "security_review"},
        "security_review": {"code_review", "safety_review"},
        "summarization": {"long_context", "fast_iteration", "cheap_bulk_reasoning"},
        "long_context": {"summarization", "planning", "cheap_bulk_reasoning"},
        "fast_iteration": {"summarization", "balanced"},
        "prompt_refinement": {"instruction_following", "summarization", "fast_iteration"},
        "instruction_following": {"prompt_refinement", "summarization", "balanced"},
    }
    return 5.0 if strengths.intersection(related.get(required, set())) else 0.0


def workflow_weights(workflow: str) -> dict[str, float]:
    return WORKFLOW_CAPABILITY_WEIGHTS.get(workflow, WORKFLOW_CAPABILITY_WEIGHTS["plan"])


def rough_token_estimate(text: str) -> int:
    return max(1, int(len(text) / 4))


def context_window_penalty(model: ModelProfile, context_token_estimate: int) -> float | None:
    if context_token_estimate <= 0:
        return 0.0
    ratio = context_token_estimate / max(1, model.context_window)
    if ratio > 0.90:
        return None
    if ratio > 0.75:
        return 3.0
    if ratio > 0.50:
        return 1.0
    return 0.0


def score_model(model: ModelProfile, request: RoutingRequest) -> ScoredModel | None:
    weights = workflow_weights(request.workflow)
    matched = [capability for capability in weights if model.capabilities.get(capability, 0) > 0]
    capability_score = sum(model.capabilities.get(capability, 0.0) * weight for capability, weight in weights.items())
    priority_bonus = model.priority / 20.0
    mode = request.routing_mode if request.routing_mode in COST_PENALTIES else "balanced"
    cost_penalty = COST_PENALTIES[mode].get(model.cost_tier, COST_PENALTIES[mode]["medium"])
    latency_penalty = LATENCY_PENALTY.get(model.latency_tier, 0.25)
    window_penalty = context_window_penalty(model, request.context_token_estimate)
    if window_penalty is None:
        return None

    score = capability_score + priority_bonus - cost_penalty - latency_penalty - window_penalty
    if request.provider_override and model.provider == request.provider_override:
        score += 0.75

    reasons = [
        f"capability score {capability_score:.2f} for {request.workflow}",
        f"priority bonus {priority_bonus:.2f}",
    ]
    if cost_penalty:
        reasons.append(f"{mode} mode cost penalty {cost_penalty:.2f}")
    if latency_penalty:
        reasons.append(f"latency penalty {latency_penalty:.2f}")
    if window_penalty:
        reasons.append(f"context window penalty {window_penalty:.2f}")
    if request.provider_override and model.provider == request.provider_override:
        reasons.append(f"provider preference {request.provider_override}")

    return ScoredModel(
        model=model,
        score=round(score, 4),
        capability_score=round(capability_score, 4),
        quality_score=round(capability_score, 4),
        matched_capabilities=matched,
        reasons=reasons,
    )


def command_template_for_model(config: dict[str, Any], model: ModelProfile) -> str:
    if model.command:
        return model.command
    tool_commands = config.get("tool_commands", {}) or {}
    if model.tool in tool_commands:
        return str(tool_commands[model.tool])
    if model.tool == "claude_code" and "claude" in tool_commands:
        return str(tool_commands["claude"])
    return str(tool_commands.get(model.tool, model.tool))


def tool_available(config: dict[str, Any], model: ModelProfile) -> bool:
    tool_cfg = tool_runtime_config(config, model.tool)
    if not bool(tool_cfg.get("enabled", True)):
        return False
    command = shlex.split(str(tool_cfg.get("command") or command_template_for_model(config, model)))
    return bool(command and shutil.which(command[0]))


__all__ = [
    "command_template_for_model",
    "context_window_penalty",
    "effective_mode",
    "normalize_mode",
    "related_capability_score",
    "rough_token_estimate",
    "score_model",
    "task_profile",
    "tool_available",
    "workflow_weights",
]
