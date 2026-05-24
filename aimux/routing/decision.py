"""Build :class:`RoutingRequest`, rank candidates, and compute the next step."""

from __future__ import annotations

from typing import Any

from aimux.config import routing_config
from aimux.constants import MODES
from aimux.cooldowns.manager import CooldownManager
from aimux.models.registry import as_list, humanize_model_id, load_models
from aimux.models.scoring import (
    command_template_for_model,
    rough_token_estimate,
    score_model,
    tool_available,
    workflow_weights,
)
from aimux.types import (
    ContextBundle,
    FailureInfo,
    FailureType,
    ModelProfile,
    Route,
    RoutingDecision,
    RoutingRequest,
    ScoredModel,
)


def build_routing_request(
    workflow: str,
    mode: str | None,
    context: ContextBundle,
    provider_override: str | None = None,
    model_override: str | None = None,
    excluded_models: set[str] | None = None,
    excluded_providers: set[str] | None = None,
    excluded_tools: set[str] | None = None,
    config: dict[str, Any] | None = None,
) -> RoutingRequest:
    config = config or {}
    selected_mode = mode or routing_config(config).get("mode") or config.get("default_mode", "balanced")
    selected_mode = selected_mode if selected_mode in MODES else "balanced"
    return RoutingRequest(
        workflow=workflow,
        routing_mode=selected_mode,
        context_token_estimate=rough_token_estimate(context.text),
        model_override=model_override,
        provider_override=provider_override,
        excluded_models=excluded_models or set(),
        excluded_providers=excluded_providers or set(),
        excluded_tools=excluded_tools or set(),
    )


def select_routing_decision(
    config: dict[str, Any],
    request: RoutingRequest,
    cooldowns: CooldownManager | None = None,
) -> RoutingDecision:
    cooldowns = cooldowns or CooldownManager(config)
    disabled_providers = set(as_list(config.get("disabled_providers"))) | request.excluded_providers
    disabled_tools = set(as_list(config.get("disabled_tools"))) | request.excluded_tools
    scored: list[ScoredModel] = []
    unavailable_reasons: list[str] = []

    for model in load_models(config):
        if not model.enabled:
            continue
        if model.id in request.excluded_models:
            continue
        if model.provider in disabled_providers:
            continue
        if model.tool in disabled_tools:
            continue
        if not model.supports_interactive:
            continue
        if not cooldowns.is_available(model):
            unavailable_reasons.append(f"{model.id} skipped due to active cooldown")
            continue
        if not tool_available(config, model):
            unavailable_reasons.append(f"{model.id} skipped because tool {model.tool} is unavailable")
            continue
        scored_model = score_model(model, request)
        if scored_model is not None:
            scored.append(scored_model)

    scored.sort(key=lambda item: item.score, reverse=True)
    forced = False
    if request.model_override:
        forced_match = next((item for item in scored if item.model.id == request.model_override), None)
        if forced_match is None:
            raise ValueError(f"Forced model is unavailable: {request.model_override}")
        scored = [forced_match] + [item for item in scored if item.model.id != request.model_override]
        forced = True

    if not scored:
        reason = "; ".join(unavailable_reasons) if unavailable_reasons else "No compatible enabled models available"
        raise ValueError(reason)

    primary = scored[0]
    reasons = primary.reasons + ["tool available", "no active cooldown"]
    if forced:
        reasons.append("model was user-forced")
    return RoutingDecision(primary=primary, fallbacks=scored[1:], ranked_candidates=scored, reasons=reasons, forced=forced)


def route_from_scored_model(
    workflow: str,
    mode: str,
    scored_model: ScoredModel,
    command_template: str,
    reasons: list[str],
    fallbacks: list[ScoredModel],
) -> Route:
    model = scored_model.model
    selected_cost = {"low": 1, "medium": 2, "high": 3}.get(model.cost_tier, 2)
    cheaper = next(
        (item.model.id for item in fallbacks if {"low": 1, "medium": 2, "high": 3}.get(item.model.cost_tier, 2) < selected_cost),
        None,
    )
    stronger = next((item.model.id for item in fallbacks if item.capability_score > scored_model.capability_score), None)
    return Route(
        workflow=workflow,
        mode=mode,
        model_id=model.id,
        provider=model.provider,
        tool=model.tool,
        model_hint=model.id,
        command=command_template,
        required_capabilities=list(workflow_weights(workflow).keys()),
        reason=reasons,
        tradeoff={
            "speed": model.latency_tier,
            "cost": model.cost_tier,
            "reasoning_quality": "high" if model.capabilities.get("reasoning", 0) >= 8 else "medium",
            "context": str(model.context_window),
        },
        cheaper_alternative=cheaper,
        stronger_alternative=stronger,
        fallbacks=[item.model.id for item in fallbacks[:3]],
        score=scored_model.score,
        display_name=model.display_name or humanize_model_id(model.id),
        cli_model_arg_value=model.cli_model_arg_value if model.cli_model_arg_value_set else (model.tool_model_id or None),
        family=model.family,
        validated=model.validated,
    )


def select_route(
    config: dict[str, Any],
    workflow: str,
    task: str,
    context: ContextBundle,
    requested_mode: str | None = None,
    preferred_provider_override: str | None = None,
    model_override: str | None = None,
    cooldowns: CooldownManager | None = None,
) -> Route:
    provider = preferred_provider_override or config.get("preferred_provider")
    request = build_routing_request(
        workflow=workflow,
        mode=requested_mode,
        context=context,
        provider_override=str(provider) if provider else None,
        model_override=model_override,
        config=config,
    )
    decision = select_routing_decision(config, request, cooldowns=cooldowns)
    return route_from_scored_model(
        workflow,
        request.routing_mode,
        decision.primary,
        command_template_for_model(config, decision.primary.model),
        decision.reasons,
        decision.fallbacks,
    )


def attempt_to_route(
    config: dict[str, Any],
    workflow: str,
    mode: str,
    scored_model: ScoredModel,
    fallbacks: list[ScoredModel],
    reasons: list[str],
) -> Route:
    return route_from_scored_model(
        workflow,
        mode,
        scored_model,
        command_template_for_model(config, scored_model.model),
        reasons,
        fallbacks,
    )


def next_request_after_failure(
    request: RoutingRequest,
    model: ModelProfile,
    failure: FailureInfo,
    config: dict[str, Any],
) -> RoutingRequest:
    excluded_models = set(request.excluded_models)
    excluded_providers = set(request.excluded_providers)
    excluded_tools = set(request.excluded_tools)
    excluded_models.add(model.id)
    route_cfg = routing_config(config)

    if failure.failure_type in {FailureType.TOOL_NOT_FOUND, FailureType.PERMISSION_DENIED}:
        excluded_tools.add(model.tool)
    elif failure.failure_type in {
        FailureType.RATE_LIMIT,
        FailureType.QUOTA_EXCEEDED,
        FailureType.USAGE_LIMIT,
        FailureType.AUTH_ERROR,
    }:
        if route_cfg.get("prefer_different_provider_on_fallback", True):
            excluded_providers.add(model.provider)
    elif failure.failure_type in {FailureType.MODEL_UNAVAILABLE, FailureType.INVALID_MODEL_NAME}:
        excluded_models.add(model.id)

    return RoutingRequest(
        workflow=request.workflow,
        routing_mode=request.routing_mode,
        context_token_estimate=request.context_token_estimate,
        model_override=None,
        provider_override=request.provider_override,
        excluded_models=excluded_models,
        excluded_providers=excluded_providers,
        excluded_tools=excluded_tools,
    )


__all__ = [
    "attempt_to_route",
    "build_routing_request",
    "next_request_after_failure",
    "route_from_scored_model",
    "select_route",
    "select_routing_decision",
]
