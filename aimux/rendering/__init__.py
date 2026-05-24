"""Terminal rendering layer: TerminalRenderer + style tables."""

from __future__ import annotations

from aimux.rendering.renderer import (
    TerminalRenderer,
    display_label,
    display_tool,
    get_renderer,
    redact_command,
    relative_path,
)
from aimux.rendering.style import (
    ANSI_STYLES,
    COLOR_THEMES,
    RICH_STYLES,
    SECTION_STYLES,
    STATUS_SYMBOLS,
    TOOL_DISPLAY,
    UI_STYLES,
    ui_config,
)

__all__ = [
    "ANSI_STYLES",
    "COLOR_THEMES",
    "RICH_STYLES",
    "SECTION_STYLES",
    "STATUS_SYMBOLS",
    "TOOL_DISPLAY",
    "TerminalRenderer",
    "UI_STYLES",
    "display_label",
    "display_tool",
    "get_renderer",
    "redact_command",
    "relative_path",
    "ui_config",
]
