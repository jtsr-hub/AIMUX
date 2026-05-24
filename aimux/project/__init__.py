"""Per-project state: context file scaffolding + activity log."""

from __future__ import annotations

from aimux.project.context import (
    CONTEXT_ACTIVITY_MARKER,
    CONTEXT_MAX_ENTRIES,
    _split_context,
    analyze_project_for_init,
    append_context_entry,
    context_template,
    init_project_context,
    read_project_context,
)

__all__ = [
    "CONTEXT_ACTIVITY_MARKER",
    "CONTEXT_MAX_ENTRIES",
    "_split_context",
    "analyze_project_for_init",
    "append_context_entry",
    "context_template",
    "init_project_context",
    "read_project_context",
]
