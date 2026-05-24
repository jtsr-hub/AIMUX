"""Runtime-mutable state shared across submodules.

Historically this module was the 9431-line single-file AIMUX implementation;
the Fase A refactor extracted everything into proper subpackages.

What stays here:

- ``PROJECT_ROOT`` / ``RUNS_DIR`` / ``LAST_RUN_STATE`` — mutable globals
  rebound by :func:`set_project_root`. They live in a single module so
  every reader sees the latest value via ``from aimux import _monolith as
  _mono`` + ``_mono.PROJECT_ROOT`` (dynamic lookup).

- ``project_slug`` / ``project_context_path`` / ``set_project_root`` —
  tiny helpers that close over the mutable state above.

Everything else (config, models, routing, cooldowns, workflow, rendering,
telemetry, launchers, orchestrator, TUI, …) lives in dedicated subpackages
under :mod:`aimux`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

__version__ = "0.1.0-alpha"

from aimux.paths import AIMUX_HOME, CONTEXTS_DIR  # noqa: E402


PROJECT_ROOT: Path = Path.cwd().resolve()
RUNS_DIR: Path = AIMUX_HOME / "runs" / "default"
LAST_RUN_STATE: dict[str, Any] | None = None


def project_slug(path: Path) -> str:
    return str(path.resolve()).replace(os.sep, "-").lstrip("-") or "root"


def project_context_path(path: Path | None = None) -> Path:
    return CONTEXTS_DIR / project_slug(path or PROJECT_ROOT) / "context.md"


def set_project_root(path: Path) -> None:
    global PROJECT_ROOT, RUNS_DIR
    PROJECT_ROOT = path.resolve()
    RUNS_DIR = AIMUX_HOME / "runs" / project_slug(PROJECT_ROOT)


set_project_root(PROJECT_ROOT)


# The submodules below cycle back into things that import from here, so we
# load them after the mutable state above is set up. Importing them at the
# bottom mirrors the original single-file load order and avoids partial-
# init ``ImportError``s.

# Path constants — re-exported for callers that used the legacy
# ``from aimux._monolith import HISTORY_LOG`` pattern. New code should
# import from :mod:`aimux.paths` directly.
from aimux.paths import (  # noqa: E402, F401
    CACHE_DIR,
    CONFIG_PATH,
    COOLDOWNS_PATH,
    EXAMPLE_CONFIG_PATH,
    HISTORY_LOG,
    INPUT_HISTORY_PATH,
    LAST_RUN_STATE_PATH,
    MODELS_CACHE,
    PLANS_LOG,
    PROMPTS_DIR,
    SCRIPT_DIR,
    SESSION_LOG,
    SESSIONS_DIR,
    STEPS_LOG,
)


# Typed records — also re-exported for legacy callers.
from aimux.types import (  # noqa: E402, F401
    ContextBundle,
    CooldownRecord,
    ExecutionPlan,
    ExecutionStep,
    FailureInfo,
    FailureType,
    ModelProfile,
    PlanResult,
    RefinementResult,
    Route,
    RoutingAttempt,
    RoutingDecision,
    RoutingRequest,
    ScoredModel,
    StepResult,
    ToolLaunchSpec,
    _new_plan_id,
    _new_step_id,
)


# Eagerly load every functional subsystem the legacy single-file exposed.
# Callers that want a single import surface can still ``from aimux import X``
# (the package ``__init__`` re-exports via ``from aimux._monolith import *``).
from aimux.config import (  # noqa: E402, F401
    _BUILTIN_TOOL_ENV,
    _BUILTIN_TOOL_EXTRA_ARGS,
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    bootstrap_config_from_example,
    cooldown_config,
    ensure_project_layout,
    handoff_config,
    load_config,
    refinement_config,
    require_yaml,
    routing_config,
    save_config,
    tool_runtime_config,
)
from aimux.constants import (  # noqa: E402, F401
    CONTEXT_ACTIVITY_MARKER,
    CONTEXT_MAX_ENTRIES,
    COST_PENALTIES,
    LATENCY_PENALTY,
    MAX_COMMAND_OUTPUT_CHARS,
    MAX_CONTEXT_CHARS,
    MODES,
    ORCHESTRATION_DEFAULT,
    ORCHESTRATION_IMPLEMENTED,
    ORCHESTRATION_MODES,
    REFINEMENT_MODES,
    STEP_ROLES,
    TIER_VALUE,
    TREE_MAX_ENTRIES,
    WORKFLOW_CAPABILITY_WEIGHTS,
    WORKFLOWS,
)
from aimux.cooldowns import (  # noqa: E402, F401
    CooldownManager,
    _seconds_for_unit,
    classify_failure,
    failure_allows_retry,
    normalize_tool_output_for_failure,
    parse_iso_datetime,
    parse_reset_time,
    read_output_excerpt,
    utc_now,
)
from aimux.models import (  # noqa: E402, F401
    _CAPABILITY_KEYS,
    _JUDGEABLE_SOURCES,
    _capabilities_to_text,
    _extract_first_json_object,
    _normalize_model_entry,
    _normalize_tool_entry,
    _opencode_capabilities,
    _opencode_cost_tier,
    _opencode_latency_tier,
    _opencode_seed,
    _parse_opencode_models_verbose,
    _pick_judge_model,
    _picker_read_key,
    _picker_render,
    append_model_arg,
    as_list,
    command_template_for_model,
    context_window_penalty,
    discover_models_from_tools,
    effective_mode,
    humanize_model_id,
    load_models,
    model_cli_name,
    models_doctor,
    models_import_discovered,
    models_judge,
    models_picker,
    models_refresh,
    models_validate,
    normalize_latency_tier,
    normalize_mode,
    normalize_user_model_input,
    related_capability_score,
    resolve_model_for_tool,
    rough_token_estimate,
    score_model,
    strengths_to_capabilities,
    task_profile,
    tier_value,
    tool_available,
    workflow_weights,
)
from aimux.prompts import load_prompt_template, render_prompt  # noqa: E402, F401
from aimux.project import (  # noqa: E402, F401
    _split_context,
    analyze_project_for_init,
    append_context_entry,
    context_template,
    init_project_context,
    read_project_context,
)
from aimux.rendering import (  # noqa: E402, F401
    ANSI_STYLES,
    COLOR_THEMES,
    RICH_STYLES,
    SECTION_STYLES,
    STATUS_SYMBOLS,
    TOOL_DISPLAY,
    TerminalRenderer,
    UI_STYLES,
    display_label,
    display_tool,
    get_renderer,
    redact_command,
    relative_path,
    ui_config,
)
from aimux.routing import (  # noqa: E402, F401
    attempt_to_route,
    build_routing_request,
    next_request_after_failure,
    route_from_scored_model,
    select_route,
    select_routing_decision,
)
from aimux.workflow.classifier import classify_task  # noqa: E402, F401
from aimux.workflow.context import (  # noqa: E402, F401
    SENSITIVE_NAME_TERMS,
    SKIP_DIRS,
    _name_is_sensitive,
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
    run_command,
    run_diagnostics,
)
from aimux.workflow.refiner import (  # noqa: E402, F401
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
from aimux.telemetry import (  # noqa: E402, F401
    _load_last_run_state,
    _load_plans_jsonl,
    _persist_last_run_state,
    append_session,
    context_sources_for_workflow,
    continue_last_run,
    create_run_dir,
    history_dispatch,
    last_route_data,
    print_context_plan,
    print_history,
    print_last,
    print_stats,
    print_transcript,
    print_why,
    record_attempts,
    record_launch_spec,
    save_last_run_state,
    timestamp,
    update_route_attempts,
    write_run_files,
)
from aimux.launchers import (  # noqa: E402, F401
    OneShotTelemetry,
    _continuation_fallback,
    _parse_oneshot_response,
    build_launch_spec,
    build_tool_command,
    choose_handoff_mode,
    confirm_launch,
    follow_up_loop,
    launch_continuation,
    launch_pty,
    launcher_prompt_for_file,
    print_model_selection,
    print_preview,
    prompt_file_for_run,
    render_command_template,
    run_one_shot_model,
    run_one_shot_model_with_telemetry,
    run_route,
    sync_pty_size,
)
from aimux.auth import (  # noqa: E402, F401
    _AUTH_RAW_FALLBACK_HINT,
    _get_claude_auth,
    _get_opencode_providers,
    _models_by_provider,
    _parse_opencode_providers,
    _run_inherit,
    auth_login,
    auth_logout,
    auth_status,
)
from aimux.commands.help import (  # noqa: E402, F401
    clear_cooldowns,
    print_cooldowns,
    print_help,
    print_models,
    print_routes,
)
from aimux.commands.config_edit import (  # noqa: E402, F401
    set_config_default_mode,
    update_default_mode,
    update_model_command,
    update_model_override,
    update_refine_show,
    update_refinement_mode,
)
from aimux.orchestrator import (  # noqa: E402, F401
    BudgetExceeded,
    MODE_DEFAULTS,
    OrchestrationRecommendation,
    PlanCancelled,
    PlanPreview,
    _PreviewStep,
    _SigintGuard,
    _append_jsonl,
    _approve_plan,
    _baseline_model_id,
    _budget_for_plan,
    _build_single_step_plan,
    _check_budget,
    _compute_baseline,
    _estimate_cost,
    _estimate_cost_usd,
    _estimate_tokens,
    _format_dollars,
    _guarded_step,
    _log_plan,
    _log_step,
    _parse_json_blob,
    _preview_plan,
    _rate_for_model,
    _recommend_orchestration,
    _render_plan_table,
    _render_preview,
    _render_role_template,
    _resolve_role_models,
    _run_consensus,
    _run_critic,
    _run_plan_then_execute,
    _run_step_oneshot,
    _run_step_streaming,
    _run_steps_parallel,
    orchestration_config,
    run_plan,
)
from aimux.tui import _ascii_splash, _rectangle, show_splash  # noqa: E402, F401
from aimux.tui.smart_input import (  # noqa: E402, F401
    _ANSI_STRIP_RE,
    _SLASH_COMMANDS,
    _highlight_match,
    _history_lines,
    _install_input_history,
    _render_smart_input,
    _slash_filter,
    _smart_input_read_key,
    smart_input,
    textual_prompt,
)
from aimux.tui.app import (  # noqa: E402, F401
    _SessionState,
    _aimux_textual_app,
    _dispatch_line,
    _interactive_loop_legacy,
    interactive_loop,
)
from aimux.tui.setup import setup_wizard  # noqa: E402, F401
from aimux.cli import main  # noqa: E402, F401


if __name__ == "__main__":
    raise SystemExit(main())
