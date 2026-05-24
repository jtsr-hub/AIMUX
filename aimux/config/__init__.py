"""Configuration loading, schema defaults, and per-section accessors.

The module is intentionally small — it owns the on-disk format and the
"give-me-the-merged-section" helpers, but it does not know about
rendering, routing logic, or orchestrator internals.
"""

from __future__ import annotations

from typing import Any

from aimux.config.bootstrap import (
    bootstrap_config_from_example,
    ensure_project_layout,
    require_yaml,
)
from aimux.config.tools import (
    _BUILTIN_TOOL_ENV,
    _BUILTIN_TOOL_EXTRA_ARGS,
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    handoff_config,
    tool_runtime_config,
)
from aimux.constants import REFINEMENT_MODES
from aimux.paths import CONFIG_PATH, EXAMPLE_CONFIG_PATH

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]


def load_config() -> dict[str, Any]:
    require_yaml()
    if not CONFIG_PATH.exists() and bootstrap_config_from_example():
        print(f"aimux: bootstrapped {CONFIG_PATH} from example. Edit it to tune your setup.")
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Missing config: {CONFIG_PATH}\n"
            f"Expected an example at {EXAMPLE_CONFIG_PATH}. "
            "Run `aimux` from the install directory or copy config.example.yaml manually."
        )
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    if "models" not in config:
        config["models"] = []
    return config


def save_config(config: dict[str, Any]) -> None:
    require_yaml()
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, sort_keys=False, allow_unicode=False)


def routing_config(config: dict[str, Any]) -> dict[str, Any]:
    defaults = {
        "mode": config.get("default_mode", "balanced"),
        "max_attempts": 3,
        "prefer_different_provider_on_fallback": True,
        "allow_fallback_from_forced_model": True,
    }
    return defaults | (config.get("routing", {}) or {})


def cooldown_config(config: dict[str, Any]) -> dict[str, Any]:
    defaults = {
        "persist": True,
        "rate_limit_minutes": 30,
        "quota_exceeded_minutes": 240,
        "usage_limit_minutes": 240,
        "auth_error_minutes": 1440,
        "model_unavailable_minutes": 30,
    }
    return defaults | (config.get("cooldowns", {}) or {})


def refinement_config(config: dict[str, Any], override_mode: str | None = None) -> dict[str, Any]:
    defaults = {
        "enabled": True,
        "mode": "strict",
        "model_selector": {
            "mode": "cheap",
            "preferred_capabilities": ["prompt_refinement", "summarization", "instruction_following"],
        },
        "show_refined_prompt": True,
        "require_confirmation": False,
        "fallback_to_original": True,
        "max_input_chars": 4000,
        "max_output_chars": 6000,
        "refinement_output_language": "preserve",
    }
    raw = config.get("prompt_refinement", {}) or {}
    merged = defaults | raw
    merged["model_selector"] = defaults["model_selector"] | (raw.get("model_selector", {}) or {})
    if override_mode:
        merged["mode"] = override_mode
        merged["enabled"] = override_mode != "off"
    mode = str(merged.get("mode", "auto"))
    if mode not in REFINEMENT_MODES:
        print(f"Unknown refinement mode {mode!r}; using auto.")
        mode = "auto"
    merged["mode"] = mode
    if not bool(merged.get("enabled", True)):
        merged["mode"] = "off"
    return merged


__all__ = [
    "_BUILTIN_TOOL_ENV",
    "_BUILTIN_TOOL_EXTRA_ARGS",
    "_extra_args_insertion_index",
    "_merged_tool_env",
    "_merged_tool_extra_args",
    "bootstrap_config_from_example",
    "cooldown_config",
    "ensure_project_layout",
    "handoff_config",
    "load_config",
    "refinement_config",
    "require_yaml",
    "routing_config",
    "save_config",
    "tool_runtime_config",
]
