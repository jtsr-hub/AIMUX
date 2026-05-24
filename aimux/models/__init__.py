"""Model registry, scoring, CLI-arg resolution, discovery, judging, doctor."""

from __future__ import annotations

from aimux.models.cli_name import (
    append_model_arg,
    model_cli_name,
    resolve_model_for_tool,
)
from aimux.models.discovery import (
    _opencode_capabilities,
    _opencode_cost_tier,
    _opencode_latency_tier,
    _opencode_seed,
    _parse_opencode_models_verbose,
    discover_models_from_tools,
    models_import_discovered,
    models_refresh,
    models_validate,
)
from aimux.models.doctor import (
    _picker_read_key,
    _picker_render,
    models_doctor,
    models_picker,
)
from aimux.models.judge import (
    _CAPABILITY_KEYS,
    _JUDGEABLE_SOURCES,
    _extract_first_json_object,
    _pick_judge_model,
    models_judge,
)
from aimux.models.normalization import (
    _capabilities_to_text,
    _normalize_model_entry,
    _normalize_tool_entry,
)
from aimux.models.registry import (
    as_list,
    humanize_model_id,
    load_models,
    normalize_latency_tier,
    normalize_user_model_input,
    strengths_to_capabilities,
    tier_value,
)
from aimux.models.scoring import (
    command_template_for_model,
    context_window_penalty,
    effective_mode,
    normalize_mode,
    related_capability_score,
    rough_token_estimate,
    score_model,
    task_profile,
    tool_available,
    workflow_weights,
)

__all__ = [
    "_CAPABILITY_KEYS",
    "_JUDGEABLE_SOURCES",
    "_capabilities_to_text",
    "_extract_first_json_object",
    "_normalize_model_entry",
    "_normalize_tool_entry",
    "_opencode_capabilities",
    "_opencode_cost_tier",
    "_opencode_latency_tier",
    "_opencode_seed",
    "_parse_opencode_models_verbose",
    "_pick_judge_model",
    "_picker_read_key",
    "_picker_render",
    "append_model_arg",
    "as_list",
    "command_template_for_model",
    "context_window_penalty",
    "discover_models_from_tools",
    "effective_mode",
    "humanize_model_id",
    "load_models",
    "model_cli_name",
    "models_doctor",
    "models_import_discovered",
    "models_judge",
    "models_picker",
    "models_refresh",
    "models_validate",
    "normalize_latency_tier",
    "normalize_mode",
    "normalize_user_model_input",
    "related_capability_score",
    "resolve_model_for_tool",
    "rough_token_estimate",
    "score_model",
    "strengths_to_capabilities",
    "task_profile",
    "tier_value",
    "tool_available",
    "workflow_weights",
]
