"""Loading :class:`ModelProfile` records from the configuration."""

from __future__ import annotations

import re
from typing import Any

from aimux.constants import TIER_VALUE
from aimux.paths import CONFIG_PATH
from aimux.types import ModelProfile


def as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return [str(value)]


def tier_value(tier: str, default: int = 2) -> int:
    return TIER_VALUE.get(str(tier).lower(), default)


def strengths_to_capabilities(strengths: list[str]) -> dict[str, float]:
    aliases = {
        "deep_reasoning": "reasoning",
        "code_review": "review",
        "safety_review": "review",
        "security_review": "review",
        "autonomous_coding": "coding",
        "execution": "tool_use",
        "cheap_bulk_reasoning": "reasoning",
        "planning": "reasoning",
        "prompt_refinement": "summarization",
        "instruction_following": "reasoning",
        "fast_iteration": "summarization",
        "lightweight_tasks": "summarization",
    }
    capabilities = {
        "reasoning": 5.0,
        "coding": 5.0,
        "debugging": 5.0,
        "review": 5.0,
        "architecture": 5.0,
        "summarization": 5.0,
        "long_context": 5.0,
        "tool_use": 5.0,
    }
    for strength in strengths:
        key = aliases.get(strength, strength)
        if key in capabilities:
            capabilities[key] = max(capabilities[key], 8.0)
    return capabilities


def normalize_latency_tier(item: dict[str, Any]) -> str:
    if item.get("latency_tier"):
        return str(item.get("latency_tier"))
    speed = str(item.get("speed_tier", "medium"))
    if speed == "high":
        return "fast"
    if speed == "low":
        return "slow"
    return speed if speed in {"fast", "medium", "slow"} else "medium"


def humanize_model_id(model_id: str) -> str:
    parts = re.split(r"[-_/]", model_id)
    return " ".join(part.capitalize() if part else part for part in parts if part) or model_id


def load_models(config: dict[str, Any]) -> list[ModelProfile]:
    models: list[ModelProfile] = []
    for item in config.get("models", []):
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id", "")).strip()
        tool = str(item.get("tool", "")).strip()
        if not model_id or not tool:
            continue
        strengths = as_list(item.get("strengths"))
        capabilities = item.get("capabilities")
        if not isinstance(capabilities, dict):
            capabilities = strengths_to_capabilities(strengths)
        cli_value_explicit = "cli_model_arg_value" in item
        raw_cli_value = item.get("cli_model_arg_value")
        cli_value: str | None
        if cli_value_explicit:
            cli_value = None if raw_cli_value in (None, "") else str(raw_cli_value)
        else:
            cli_value = None
        tool_model_id = item.get("tool_model_id")
        if tool_model_id is not None:
            tool_model_id = None if tool_model_id == "" else str(tool_model_id)
        display_name = str(item.get("display_name") or "").strip() or humanize_model_id(model_id)
        family = str(item.get("family") or "").strip()
        internal_aliases = as_list(item.get("internal_aliases"))
        models.append(
            ModelProfile(
                id=model_id,
                provider=str(item.get("provider", "unknown")),
                tool=tool,
                enabled=bool(item.get("enabled", True)),
                capabilities={str(key): float(value) for key, value in capabilities.items()},
                cost_tier=str(item.get("cost_tier", "medium")),
                latency_tier=normalize_latency_tier(item),
                context_window=int(item.get("context_window", 128_000)),
                priority=int(item.get("priority", 50)),
                supports_interactive=bool(item.get("supports_interactive", True)),
                cooldown_scope=str(item.get("cooldown_scope", "provider")),
                command=str(item["command"]) if item.get("command") else None,
                strengths=strengths,
                weaknesses=as_list(item.get("weaknesses")),
                display_name=display_name,
                family=family,
                cli_model_arg_value=cli_value,
                cli_model_arg_value_set=cli_value_explicit,
                tool_model_id=tool_model_id,
                internal_aliases=internal_aliases,
                validated=bool(item.get("validated", False)),
                source=str(item.get("source") or "config"),
            )
        )
    if not models:
        raise ValueError(f"No models configured in {CONFIG_PATH}")
    return models


def normalize_user_model_input(value: str, models: list[ModelProfile]) -> str | None:
    """Resolve a user-typed model id/alias to a configured model id.

    Returns the canonical ``ModelProfile.id``, or None if no match.
    """
    if not value:
        return None
    needle = value.strip().lower()
    for model in models:
        if model.id.lower() == needle:
            return model.id
    for model in models:
        if model.display_name.lower() == needle:
            return model.id
        for alias in model.internal_aliases:
            if alias.lower() == needle:
                return model.id
    return None


__all__ = [
    "as_list",
    "humanize_model_id",
    "load_models",
    "normalize_latency_tier",
    "normalize_user_model_input",
    "strengths_to_capabilities",
    "tier_value",
]
