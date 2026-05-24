"""Route → launch pipeline.

Owns ``run_route`` (the single-step executor in PTY mode) plus the
helpers that build the launch spec, prompt files, and command argv.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import (
    cooldown_config,
    load_config,
    refinement_config,
    routing_config,
    tool_runtime_config,
)
from aimux.config.tools import (
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    handoff_config,
)
from aimux.cooldowns.manager import utc_now
from aimux.project.context import append_context_entry
from aimux.constants import MODES, REFINEMENT_MODES
from aimux.cooldowns import (
    CooldownManager,
    classify_failure,
    failure_allows_retry,
    read_output_excerpt,
)
from aimux.launchers.pty import launch_pty
from aimux.launchers.native import launch_native, native_supported
from aimux.models.cli_name import append_model_arg, model_cli_name, resolve_model_for_tool
from aimux.models.registry import (
    as_list,
    humanize_model_id,
    load_models,
    normalize_user_model_input,
)
from aimux.models.scoring import (
    command_template_for_model,
    rough_token_estimate,
)
from aimux.paths import AIMUX_HOME, COOLDOWNS_PATH, PROMPTS_DIR, SCRIPT_DIR
from aimux.prompts import load_prompt_template, render_prompt
from aimux.rendering.renderer import get_renderer  # noqa: F401
from aimux.rendering.renderer import (
    display_label,
    display_tool,
    redact_command,
    relative_path,
)
from aimux.routing import (
    attempt_to_route,
    build_routing_request,
    next_request_after_failure,
    select_routing_decision,
)
from aimux.telemetry import (
    append_session,
    create_run_dir,
    record_attempts,
    record_launch_spec,
    save_last_run_state,
    update_route_attempts,
    write_run_files,
)
from aimux.types import (
    ContextBundle,
    FailureInfo,
    FailureType,
    ModelProfile,
    RefinementResult,
    Route,
    RoutingAttempt,
    RoutingDecision,
    RoutingRequest,
    ScoredModel,
    ToolLaunchSpec,
)
from aimux.util.text import truncate
from aimux.workflow import classify_task, decide_refined_use, prepare_context, refine_task

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


from aimux.launchers.spec import (
    build_launch_spec,
    build_tool_command,
    choose_handoff_mode,
    confirm_launch,
    launcher_prompt_for_file,
    print_model_selection,
    print_preview,
    prompt_file_for_run,
    render_command_template,
)







def run_route(
    task: str,
    dry_run: bool = False,
    mode: str | None = None,
    preferred_provider: str | None = None,
    refinement_mode: str | None = None,
    model_override: str | None = None,
) -> None:
    config = load_config()
    renderer = get_renderer(config)
    raw_input = task
    # Dry-run is a preview — never spend a refiner call on it. Force refinement
    # off so refine_task short-circuits to raw_input without calling any model.
    if dry_run:
        refinement_mode = "off"
    renderer.banner(
        {
            "mode": mode or routing_config(config).get("mode", config.get("default_mode", "balanced")),
            "workflow": "auto",
            "model": model_override or "auto",
            "refinement": refinement_mode or refinement_config(config).get("mode", "auto"),
        }
    )
    renderer.user_input(raw_input)
    workflow = classify_task(raw_input)
    renderer.workflow_detected(workflow)
    run_dir = create_run_dir(workflow)
    # Phase 1: pre-create the per-step subdir for the single-executor plan. The
    # existing top-level run files (route.json, command.txt, transcript.log, …)
    # stay where they are so /history and other tooling don't break. Phase 4
    # writes per-step JSONL entries inside this subdir.
    try:
        (run_dir / "steps" / "s_01").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    refinement = refine_task(config, raw_input, workflow, run_dir, override_mode=refinement_mode, renderer=renderer)
    renderer.prompt_refined(refinement)
    effective_mode = refinement_mode or refinement.mode
    def _regen() -> RefinementResult:
        return refine_task(config, raw_input, workflow, run_dir, override_mode=refinement_mode, renderer=renderer)
    task, used_refined, final_refined = decide_refined_use(refinement, effective_mode, renderer=renderer, regenerate=_regen)
    refinement.effective_task = task
    refinement.used_refined = used_refined
    refinement.refined_prompt = final_refined
    context = prepare_context(workflow, run_dir, renderer=renderer)
    renderer.context_loaded(context)
    cooldowns = CooldownManager(config)
    request = build_routing_request(
        workflow=workflow,
        mode=mode,
        context=context,
        provider_override=preferred_provider or config.get("preferred_provider"),
        model_override=model_override,
        config=config,
    )
    try:
        decision = select_routing_decision(config, request, cooldowns=cooldowns)
    except Exception as exc:
        renderer.error("Could not select a model", {"reason": str(exc), "next_step": "Check /models and /cooldowns, or adjust disabled providers/tools in the config."})
        raise SystemExit(1) from exc
    renderer.model_selected(decision, request)
    route = attempt_to_route(config, workflow, request.routing_mode, decision.primary, decision.fallbacks, decision.reasons)
    prompt = render_prompt(workflow, task, context, route)
    prepared_prompt = prompt
    launch_spec = build_launch_spec(config, route, prompt, run_dir, model=decision.primary.model)
    command = launch_spec.argv
    write_run_files(run_dir, task, route, context, prompt, command, refinement, decision=decision, command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
    record_launch_spec(run_dir, launch_spec)

    if dry_run:
        append_session(run_dir, task, route, launched=False, command=command, attempts=0, command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
        renderer.run_summary(
            {
                "workflow": route.workflow,
                "model": route.model_id,
                "attempts": 0,
                "exit_code": "dry-run",
                "log": relative_path(run_dir),
            }
        )
        return

    if not confirm_launch(default_yes=True):
        append_session(run_dir, task, route, launched=False, command=command, attempts=0, command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
        renderer.warning("Launch cancelled.")
        renderer.run_summary(
            {
                "workflow": route.workflow,
                "model": route.model_id,
                "attempts": 0,
                "exit_code": "cancelled",
                "log": relative_path(run_dir),
            }
        )
        return

    max_attempts = int(routing_config(config).get("max_attempts", 3))
    allow_forced_fallback = bool(routing_config(config).get("allow_fallback_from_forced_model", True))
    attempts: list[RoutingAttempt] = []
    final_exit_code: int | None = None
    current_request = request
    last_failure: FailureInfo | None = None
    previous_model_id = route.model_id

    for attempt_number in range(1, max_attempts + 1):
        if attempt_number > 1:
            try:
                decision = select_routing_decision(config, current_request, cooldowns=cooldowns)
            except ValueError as exc:
                renderer.error("No fallback model available", {"reason": str(exc), "next_step": "Clear cooldowns, enable another model, or retry after provider limits reset."})
                break
            if last_failure is not None:
                renderer.fallback_started(previous_model_id, last_failure, decision)
            route = attempt_to_route(config, workflow, current_request.routing_mode, decision.primary, decision.fallbacks, decision.reasons)
            prompt = prepared_prompt
            launch_spec = build_launch_spec(config, route, prompt, run_dir, model=decision.primary.model)
            command = launch_spec.argv
            (run_dir / f"prompt-attempt-{attempt_number}.txt").write_text(prompt, encoding="utf-8")
            (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
            (run_dir / "command.txt").write_text(launch_spec.redact_for_logs() + "\n", encoding="utf-8")
            write_run_files(run_dir, task, route, context, prompt, command, refinement, decision=decision, command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
            record_launch_spec(run_dir, launch_spec)

        output_log_name = f"transcript-attempt-{attempt_number}.log"
        attempt = RoutingAttempt(
            attempt_number=attempt_number,
            model_id=route.model_id,
            provider=route.provider,
            tool=route.tool,
            score=route.score,
            started_at=utc_now().isoformat(),
            command=launch_spec.redact_for_logs(),
            fallback_reason="primary" if attempt_number == 1 else "fallback_after_failure",
        )
        renderer.launch_started(
            route.tool,
            launch_spec.display_model_name or route.display_name or route.model_id,
            route.provider,
            command=command,
            run_dir=run_dir,
            handoff_mode=launch_spec.prompt_handoff_mode,
            cli_model_arg_value=launch_spec.cli_model_arg_value,
            prompt_file=launch_spec.prompt_file_path,
        )
        renderer.external_output_start(route.tool)
        if os.environ.get("AIMUX_EMBEDDED_NATIVE") == "1" and native_supported(route.tool):
            exit_code = launch_native(config, launch_spec, run_dir, output_log_name=output_log_name)
        else:
            exit_code = launch_pty(command, run_dir, output_log_name=output_log_name, launch_spec=launch_spec)
        # Mirror this attempt's transcript to the canonical transcript.log so
        # /transcript and run.json always point to the last attempt.
        try:
            transcript_data = (run_dir / output_log_name).read_bytes()
            (run_dir / "transcript.log").write_bytes(transcript_data)
        except OSError:
            pass
        renderer.external_output_end(exit_code, route.tool)
        record_launch_spec(run_dir, launch_spec, exit_code=exit_code)
        renderer.returned_to_ai(route.tool, exit_code)
        final_exit_code = exit_code
        output = read_output_excerpt(run_dir / output_log_name)
        failure_info = classify_failure(exit_code, output)
        attempt.ended_at = utc_now().isoformat()
        attempt.exit_code = exit_code

        if exit_code == 0 and failure_info.failure_type == FailureType.UNKNOWN:
            attempt.failure_type = None
            attempts.append(attempt)
            record_attempts(run_dir, attempts)
            update_route_attempts(run_dir, attempts)
            append_session(run_dir, task, route, launched=True, exit_code=exit_code, command=command, attempts=len(attempts), command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
            renderer.run_summary(
                {
                    "workflow": route.workflow,
                    "model": route.model_id,
                    "attempts": len(attempts),
                    "exit_code": exit_code,
                    "log": relative_path(run_dir),
                }
            )
            save_last_run_state(route, run_dir, task)
            try:
                append_context_entry(
                    workflow=route.workflow,
                    tool=route.tool,
                    model_id=route.model_id,
                    prompt=task,
                    outcome=f"exit {exit_code}",
                )
            except OSError:
                pass
            if os.environ.get("AIMUX_EMBEDDED_NATIVE") != "1":
                follow_up_loop(renderer)
            return

        attempt.failure_type = failure_info.failure_type.value
        attempt.failure_message_excerpt = failure_info.message_excerpt
        model = decision.primary.model
        cooldown_record = cooldowns.apply_failure(model, failure_info)
        if cooldown_record:
            attempt.cooldown_applied = cooldown_record.__dict__
        attempts.append(attempt)
        record_attempts(run_dir, attempts)
        update_route_attempts(run_dir, attempts)
        renderer.model_failed(route.model_id, failure_info)
        if cooldown_record:
            renderer.cooldown_applied(cooldown_record)

        if failure_info.failure_type == FailureType.USER_CANCELLED:
            renderer.warning("User cancelled; not falling back.")
            break
        if failure_info.failure_type == FailureType.UNKNOWN and attempt_number >= 2:
            renderer.warning("Unknown failure repeated after one fallback; stopping.")
            break
        if request.model_override and not allow_forced_fallback:
            renderer.warning("Forced model failed and fallback from forced model is disabled.")
            break
        if not failure_allows_retry(failure_info.failure_type):
            break
        if attempt_number >= max_attempts:
            renderer.warning("Max routing attempts reached.")
            break
        previous_model_id = route.model_id
        last_failure = failure_info
        current_request = next_request_after_failure(current_request, model, failure_info, config)

    append_session(run_dir, task, route, launched=True, exit_code=final_exit_code, command=command, attempts=len(attempts), command_log=launch_spec.redact_for_logs(), launch_spec=launch_spec)
    final_run_json_path = run_dir / "run.json"
    if final_run_json_path.exists():
        try:
            run_payload = json.loads(final_run_json_path.read_text(encoding="utf-8"))
            run_payload["attempts"] = [attempt.__dict__ for attempt in attempts]
            run_payload["final_exit_code"] = final_exit_code
            run_payload["prompt_injected"] = launch_spec.prompt_injected
            run_payload["prompt_submitted"] = launch_spec.submit_newline_sent
            final_run_json_path.write_text(json.dumps(run_payload, indent=2) + "\n", encoding="utf-8")
        except json.JSONDecodeError:
            pass
    renderer.run_summary(
        {
            "workflow": route.workflow,
            "model": route.model_id,
            "attempts": len(attempts),
            "exit_code": final_exit_code,
            "log": relative_path(run_dir),
        }
    )
    last_failure_type = attempts[-1].failure_type if attempts else None
    try:
        append_context_entry(
            workflow=route.workflow,
            tool=route.tool,
            model_id=route.model_id,
            prompt=task,
            outcome=f"exit {final_exit_code}" + (f" ({last_failure_type})" if last_failure_type else ""),
        )
    except OSError:
        pass


# Help / routes / models / cooldowns commands moved to ``aimux.commands.help``.
from aimux.commands.help import (  # noqa: E402
    clear_cooldowns,
    print_cooldowns,
    print_help,
    print_models,
    print_routes,
)






















































































# Launchers moved to ``aimux.launchers``.
from aimux.launchers import (  # noqa: E402
    OneShotTelemetry,
    _parse_oneshot_response,
    follow_up_loop,
    launch_pty,
    run_one_shot_model,
    run_one_shot_model_with_telemetry,
    sync_pty_size,
)


# Auth wrappers moved to ``aimux.auth``.
from aimux.auth import (  # noqa: E402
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


# Discovery / judge / doctor / picker moved to ``aimux.models``.
from aimux.models import (  # noqa: E402
    _CAPABILITY_KEYS,
    _JUDGEABLE_SOURCES,
    _extract_first_json_object,
    _opencode_capabilities,
    _opencode_cost_tier,
    _opencode_latency_tier,
    _opencode_seed,
    _parse_opencode_models_verbose,
    _pick_judge_model,
    _picker_read_key,
    _picker_render,
    discover_models_from_tools,
    models_doctor,
    models_import_discovered,
    models_judge,
    models_picker,
    models_refresh,
    models_validate,
)




# /stats /history /last /transcript /why /c moved to ``aimux.telemetry.stats``.
from aimux.telemetry.stats import (  # noqa: E402
    _load_plans_jsonl,
    context_sources_for_workflow,
    continue_last_run,
    history_dispatch,
    last_route_data,
    print_context_plan,
    print_history,
    print_last,
    print_stats,
    print_transcript,
    print_why,
)
























































































































# Setup wizard moved to ``aimux.tui.setup``.
from aimux.tui.setup import setup_wizard  # noqa: E402






__all__ = [
    "build_launch_spec",
    "build_tool_command",
    "choose_handoff_mode",
    "confirm_launch",
    "launcher_prompt_for_file",
    "print_model_selection",
    "print_preview",
    "prompt_file_for_run",
    "render_command_template",
    "run_route",
]
