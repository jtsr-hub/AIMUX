"""UI style tables consumed by :class:`TerminalRenderer`.

These constants stay separate from the renderer itself so other modules can
inspect them (for example the setup wizard's Diag tab) without pulling in
Rich or the full renderer state.
"""

from __future__ import annotations

from typing import Any

UI_STYLES = ("compact", "focused", "normal", "verbose", "debug")
COLOR_THEMES = ("default", "minimal", "high_contrast", "none")
STATUS_SYMBOLS = {
    "success": ("✓", "OK"),
    "warning": ("!", "WARN"),
    "error": ("✗", "ERROR"),
    "running": ("…", "RUN"),
    "selected": ("→", "SELECTED"),
}
SECTION_STYLES = {
    "Workflow": "workflow",
    "Context": "context",
    "Current Context Plan": "context",
    "Prompt": "prompt",
    "Model Selection": "model",
    "Models": "model",
    "Why This Model": "model",
    "Launch": "launch",
    "External Output": "external",
    "Model Failed": "error",
    "Fallback": "fallback",
    "Cooldown": "cooldown",
    "Active Cooldowns": "cooldown",
    "Run Summary": "summary",
    "Last Run": "summary",
    "Returned to AI Terminal": "summary",
    "Attached Session": "launch",
    "Session Switch": "fallback",
    "Error": "error",
    "Warning": "warning",
    "Info": "info",
}
ANSI_STYLES = {
    "default": {
        "workflow": "\033[36m",
        "context": "\033[34m",
        "prompt": "\033[35m",
        "model": "\033[32m",
        "launch": "\033[94m",
        "external": "\033[96m",
        "fallback": "\033[33m",
        "cooldown": "\033[33m",
        "warning": "\033[33m",
        "error": "\033[31m",
        "success": "\033[32m",
        "selected": "\033[1;32m",
        "user": "\033[1;97m",
        "provider": "\033[36m",
        "muted": "\033[2;37m",
        "bold": "\033[1m",
    },
    "minimal": {
        "workflow": "\033[1m",
        "context": "\033[1m",
        "prompt": "\033[1m",
        "model": "\033[1m",
        "launch": "\033[1m",
        "external": "\033[1m",
        "fallback": "\033[33m",
        "cooldown": "\033[33m",
        "warning": "\033[33m",
        "error": "\033[31m",
        "success": "\033[32m",
        "selected": "\033[1m",
        "user": "\033[1m",
        "provider": "\033[1m",
        "muted": "\033[2m",
        "bold": "\033[1m",
    },
    "high_contrast": {
        "workflow": "\033[1;96m",
        "context": "\033[1;94m",
        "prompt": "\033[1;95m",
        "model": "\033[1;92m",
        "launch": "\033[1;94m",
        "external": "\033[1;96m",
        "fallback": "\033[1;93m",
        "cooldown": "\033[1;93m",
        "warning": "\033[1;93m",
        "error": "\033[1;91m",
        "success": "\033[1;92m",
        "selected": "\033[1;92m",
        "user": "\033[1;97m",
        "provider": "\033[1;96m",
        "muted": "\033[37m",
        "bold": "\033[1m",
    },
    "none": {},
}
RICH_STYLES = {
    "default": {
        "workflow": "cyan",
        "context": "blue",
        "prompt": "magenta",
        "model": "green",
        "launch": "bright_blue",
        "external": "bright_cyan",
        "fallback": "yellow",
        "cooldown": "yellow",
        "warning": "yellow",
        "error": "red",
        "success": "green",
        "selected": "bold green",
        "user": "bold bright_white",
        "provider": "cyan",
        "muted": "dim",
        "bold": "bold",
    },
    "minimal": {
        "workflow": "bold",
        "context": "bold",
        "prompt": "bold",
        "model": "bold",
        "launch": "bold",
        "external": "bold",
        "fallback": "yellow",
        "cooldown": "yellow",
        "warning": "yellow",
        "error": "red",
        "success": "green",
        "selected": "bold",
        "user": "bold",
        "provider": "bold",
        "muted": "dim",
        "bold": "bold",
    },
    "high_contrast": {
        "workflow": "bold bright_cyan",
        "context": "bold bright_blue",
        "prompt": "bold bright_magenta",
        "model": "bold bright_green",
        "launch": "bold bright_blue",
        "external": "bold bright_cyan",
        "fallback": "bold bright_yellow",
        "cooldown": "bold bright_yellow",
        "warning": "bold bright_yellow",
        "error": "bold bright_red",
        "success": "bold bright_green",
        "selected": "bold bright_green",
        "user": "bold bright_white",
        "provider": "bold bright_cyan",
        "muted": "white",
        "bold": "bold",
    },
    "none": {},
}
TOOL_DISPLAY = {"claude_code": "Claude Code", "claude": "Claude Code", "opencode": "OpenCode"}


def ui_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = (config or {}).get("ui", {}) or {}
    defaults = {
        "style": "normal",
        "use_rich": True,
        "show_icons": True,
        "show_timestamps": False,
        "show_section_borders": True,
        "show_model_reason": True,
        "show_context_details": False,
        "show_prompt_preview": False,
        "show_fallbacks": True,
        "show_handoff_mode": True,
        "show_model_cli_id": True,
        "max_context_items_normal": 6,
        "max_reason_items_normal": 4,
        "prompt_style": "simple",
        "show_run_summary": True,
        "use_color": True,
        "color_theme": "default",
    }
    merged = defaults | raw
    if __import__("os").environ.get("AIMUX_UI_FOCUS") == "1":
        merged.update(
            {
                "style": "focused",
                "show_section_borders": False,
                "show_context_details": False,
                "show_prompt_preview": False,
                "max_context_items_normal": 3,
                "max_reason_items_normal": 2,
                "color_theme": "minimal",
            }
        )
    if merged["style"] not in UI_STYLES:
        merged["style"] = "normal"
    if merged["color_theme"] not in COLOR_THEMES:
        merged["color_theme"] = "default"
    if merged.get("color_theme") == "none":
        merged["use_color"] = False
    return merged


__all__ = [
    "ANSI_STYLES",
    "COLOR_THEMES",
    "RICH_STYLES",
    "SECTION_STYLES",
    "STATUS_SYMBOLS",
    "TOOL_DISPLAY",
    "UI_STYLES",
    "ui_config",
]
