"""Workflow classification, prompt refinement, and context gathering.

These are the read-only stages of an AIMUX run: figure out what the user
wants, optionally rewrite their request, and pull in the right local data
to ground the answer.
"""

from __future__ import annotations

from aimux.workflow.classifier import classify_task
from aimux.workflow.context import (
    command_exists,
    first_existing,
    full_git_diff,
    git_context,
    has_package_script,
    path_is_safe_for_context,
    prepare_context,
    read_architecture_notes,
    read_project_metadata,
    read_small_file,
    repo_tree_summary,
    run_diagnostics,
    _name_is_sensitive,
)
from aimux.workflow.refiner import (
    confirm_refined_prompt,
    decide_refined_use,
    detect_language,
    detected_project_type,
    edit_in_editor,
    git_branch,
    local_refine,
    output_language,
    previous_session_summary,
    refine_task,
    refiner_metadata,
    render_refiner_prompt,
    run_external_refiner,
    select_refiner_model,
)

__all__ = [
    "classify_task",
    "command_exists",
    "confirm_refined_prompt",
    "decide_refined_use",
    "detect_language",
    "detected_project_type",
    "edit_in_editor",
    "first_existing",
    "full_git_diff",
    "git_branch",
    "git_context",
    "has_package_script",
    "local_refine",
    "output_language",
    "path_is_safe_for_context",
    "prepare_context",
    "previous_session_summary",
    "read_architecture_notes",
    "read_project_metadata",
    "read_small_file",
    "refine_task",
    "refiner_metadata",
    "render_refiner_prompt",
    "repo_tree_summary",
    "run_diagnostics",
    "run_external_refiner",
    "select_refiner_model",
    "_name_is_sensitive",
]
