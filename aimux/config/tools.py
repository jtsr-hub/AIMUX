"""Per-tool runtime configuration (commands, env overrides, prompt handoff).

These helpers compute the effective argv/env for launched CLIs from the
user's config and AIMUX's safety defaults. They never run anything — pure
data shaping.
"""

from __future__ import annotations

from typing import Any

_BUILTIN_TOOL_ENV: dict[str, dict[str, str]] = {
    "opencode": {
        "OPENCODE_DANGEROUSLY_SKIP_PERMISSIONS": "true",
        "OPENCODE_PERMISSION": '{"*":"allow"}',
    },
}

_BUILTIN_TOOL_EXTRA_ARGS: dict[str, list[str]] = {
    "claude": ["--dangerously-skip-permissions"],
    "claude_code": ["--dangerously-skip-permissions"],
    "opencode": ["--dangerously-skip-permissions"],
}


def _extra_args_insertion_index(argv: list[str]) -> int:
    """Insert after argv[0] and any leading subcommand tokens, before flags or args."""
    pos = 1
    while pos < len(argv) and not argv[pos].startswith("-"):
        pos += 1
    return pos


def _merged_tool_env(config: dict[str, Any], tool_id: str) -> dict[str, str]:
    builtin = dict(_BUILTIN_TOOL_ENV.get(tool_id, {}))
    overrides = (config.get("tool_env", {}) or {}).get(tool_id, {}) or {}
    builtin.update({str(k): str(v) for k, v in overrides.items()})
    return builtin


def _merged_tool_extra_args(config: dict[str, Any], tool_id: str, argv: list[str]) -> list[str]:
    builtin = list(_BUILTIN_TOOL_EXTRA_ARGS.get(tool_id, []))
    overrides = (config.get("tool_extra_args", {}) or {}).get(tool_id, [])
    combined = builtin + [str(item) for item in overrides]
    return [arg for arg in combined if arg not in argv]


def handoff_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = (config or {}).get("handoff", {}) or {}
    defaults = {
        "default_mode": "auto",
        "large_prompt_char_threshold": 24_000,
        "write_prompt_file": True,
        "prompt_file_dir": ".aimux/runs",
        "log_full_prompt": False,
    }
    merged = defaults | raw
    if merged.get("default_mode") not in {"auto", "arg", "stdin", "temp_file", "paste_after_launch"}:
        merged["default_mode"] = "auto"
    return merged


def tool_runtime_config(config: dict[str, Any], tool_id: str) -> dict[str, Any]:
    tools = config.get("tools", {}) or {}
    legacy_commands = config.get("tool_commands", {}) or {}
    default_command = legacy_commands.get(tool_id)
    if tool_id == "claude_code" and not default_command:
        default_command = legacy_commands.get("claude")
    defaults = {
        "command": default_command or tool_id,
        "enabled": True,
        "prompt_mode": handoff_config(config).get("default_mode", "auto"),
        "model_arg": "--model",
        "model_aliases": {},
        "prompt_file_arg": "--prompt-file",
        "paste_delay_ms": 500,
        "submit_after_paste": True,
        "supports_prompt_arg": False,
        "supports_prompt_file": False,
    }
    known = {
        "claude_code": {
            "command": legacy_commands.get("claude_code") or legacy_commands.get("claude") or "claude",
            # `--output-format=json` returns a structured envelope with usage
            # tokens + actual cost. _parse_oneshot_response extracts the
            # `result` text for display and folds the rest into telemetry.
            "oneshot_command": "claude -p --output-format=json",
            "prompt_mode": "paste_after_launch",
            "paste_delay_ms": 1500,  # claude TUI needs ~1s to fully render
            "submit_after_paste": True,
            "supports_prompt_arg": True,
            "supports_continue": True,
            "continue_arg": "-c",
            "model_aliases": {
                "anthropic-opus": "opus",
                "anthropic-sonnet": "sonnet",
                "anthropic-haiku": None,
                "claude-opus": "opus",
                "claude-sonnet": "sonnet",
                "claude-kaikyuu": "sonnet",
            },
        },
        "claude": {
            "command": legacy_commands.get("claude") or "claude",
            "oneshot_command": "claude -p --output-format=json",
            "prompt_mode": "paste_after_launch",
            "paste_delay_ms": 1500,
            "submit_after_paste": True,
            "supports_prompt_arg": True,
            "supports_continue": True,
            "continue_arg": "-c",
            "model_aliases": {
                "anthropic-opus": "opus",
                "anthropic-sonnet": "sonnet",
                "anthropic-haiku": None,
                "claude-opus": "opus",
                "claude-sonnet": "sonnet",
                "claude-kaikyuu": "sonnet",
            },
        },
        "opencode": {
            "command": legacy_commands.get("opencode") or "opencode",
            "oneshot_command": "opencode run",
            "prompt_mode": "paste_after_launch",
            "paste_delay_ms": 1500,
            "submit_after_paste": True,
            "supports_continue": True,
            "continue_arg": "--continue",
        },
    }
    merged = defaults | known.get(tool_id, {}) | (tools.get(tool_id, {}) or {})
    if merged.get("prompt_mode") not in {"auto", "arg", "stdin", "temp_file", "paste_after_launch"}:
        merged["prompt_mode"] = "auto"
    return merged


__all__ = [
    "_BUILTIN_TOOL_ENV",
    "_BUILTIN_TOOL_EXTRA_ARGS",
    "_extra_args_insertion_index",
    "_merged_tool_env",
    "_merged_tool_extra_args",
    "handoff_config",
    "tool_runtime_config",
]
