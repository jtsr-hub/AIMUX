"""Continuation flow — ``/c`` follow-up handler with cross-tool fallback."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config, tool_runtime_config
from aimux.config.tools import (
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
)
from aimux.cooldowns import classify_failure
from aimux.cooldowns.failures import failure_allows_retry, read_output_excerpt
from aimux.cooldowns.manager import CooldownManager
from aimux.launchers.pty import launch_pty
from aimux.launchers.native import launch_native, native_supported
from aimux.launchers.spec import build_launch_spec
from aimux.models.cli_name import append_model_arg
from aimux.models.registry import load_models
from aimux.project.context import append_context_entry
from aimux.routing.decision import (
    attempt_to_route,
    build_routing_request,
    select_routing_decision,
)
from aimux.telemetry import (
    append_session,
    create_run_dir,
    record_attempts,
    record_launch_spec,
    update_route_attempts,
)
from aimux.telemetry.sessions import _persist_last_run_state
from aimux.types import (
    ContextBundle,
    FailureInfo,
    FailureType,
    ModelProfile,
    Route,
    RoutingAttempt,
    ToolLaunchSpec,
)
from aimux.util.text import truncate

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def launch_continuation(message: str, renderer: TerminalRenderer) -> int:
    if _mono.LAST_RUN_STATE is None:
        renderer.warning("No previous session to continue. Send a regular prompt first.")
        return 1
    if _mono.LAST_RUN_STATE.get("cwd") != str(_mono.PROJECT_ROOT):
        renderer.warning(
            f"Previous session ran in {_mono.LAST_RUN_STATE.get('cwd')}; current cwd is {_mono.PROJECT_ROOT}. The tool's --continue resolves the last session per-cwd, so this may not match.",
        )
    config = load_config()
    tool = _mono.LAST_RUN_STATE["tool"]
    tool_cfg = tool_runtime_config(config, tool)
    if not bool(tool_cfg.get("supports_continue", False)):
        renderer.warning(f"Tool '{tool}' is not configured with supports_continue: true.")
        return 1
    continue_arg = str(tool_cfg.get("continue_arg") or "-c")
    base_command = str(tool_cfg.get("command") or "")
    argv = shlex.split(base_command)
    extra_args = _merged_tool_extra_args(config, tool, argv)
    if extra_args:
        pos = _extra_args_insertion_index(argv)
        argv = [*argv[:pos], *extra_args, *argv[pos:]]
    argv = argv + [continue_arg, message]

    workflow = _mono.LAST_RUN_STATE.get("workflow", "continuation")
    run_dir = create_run_dir(f"followup-{workflow}")
    (run_dir / "task.txt").write_text(message, encoding="utf-8")

    embedded_native = __import__("os").environ.get("AIMUX_EMBEDDED_NATIVE") == "1" and native_supported(tool)
    spec = ToolLaunchSpec(
        tool_id=tool,
        command=base_command,
        argv=argv,
        env=_merged_tool_env(config, tool),
        cwd=_mono.PROJECT_ROOT,
        prompt_handoff_mode="continue" if embedded_native else "arg",
        prompt_text=message if embedded_native else "",
        prompt_file_path=None,
        model_id=_mono.LAST_RUN_STATE.get("model_id", ""),
        provider=_mono.LAST_RUN_STATE.get("provider", ""),
        run_id=run_dir.name,
        cli_model_arg_value=_mono.LAST_RUN_STATE.get("cli_model_arg_value"),
        display_model_name=_mono.LAST_RUN_STATE.get("model_id", ""),
    )
    (run_dir / "command.txt").write_text(spec.redact_for_logs() + "\n", encoding="utf-8")

    renderer.info(f"↪ continuing {tool} session in {_mono.PROJECT_ROOT}")
    renderer.external_output_start(tool)
    if embedded_native:
        exit_code = launch_native(config, spec, run_dir, output_log_name="transcript.log")
    else:
        exit_code = launch_pty(argv, run_dir, output_log_name="transcript.log", launch_spec=spec)
    renderer.external_output_end(exit_code, tool)

    output = read_output_excerpt(run_dir / "transcript.log")
    fi = classify_failure(exit_code, output)
    if fi.failure_type not in {FailureType.UNKNOWN, FailureType.USER_CANCELLED}:
        models = load_models(config)
        model = next((m for m in models if m.id == _mono.LAST_RUN_STATE.get("model_id")), None)
        if model is not None:
            cm = CooldownManager(config)
            rec = cm.apply_failure(model, fi)
            renderer.model_failed(model.id, fi)
            if rec is not None:
                renderer.cooldown_applied(rec)
            if failure_allows_retry(fi.failure_type) and fi.failure_type != FailureType.UNKNOWN:
                fallback_exit = _continuation_fallback(
                    config=config,
                    renderer=renderer,
                    failing_model=model,
                    failing_tool=tool,
                    failure=fi,
                    prior_run_dir=run_dir,
                    message=message,
                    cooldowns=cm,
                )
                if fallback_exit is not None:
                    return fallback_exit

    if exit_code == 0 and _mono.LAST_RUN_STATE is not None:
        _mono.LAST_RUN_STATE["run_dir"] = str(run_dir)
        _mono.LAST_RUN_STATE["last_message"] = message
        _persist_last_run_state()
    try:
        append_context_entry(
            workflow=f"continuation-{_mono.LAST_RUN_STATE.get('workflow', 'plan') if _mono.LAST_RUN_STATE else 'plan'}",
            tool=tool,
            model_id=_mono.LAST_RUN_STATE.get("model_id", "") if _mono.LAST_RUN_STATE else "",
            prompt=message,
            outcome=f"exit {exit_code}" + (f" ({fi.failure_type.value})" if fi.failure_type != FailureType.UNKNOWN else ""),
        )
    except OSError:
        pass
    return exit_code


def _continuation_fallback(
    config: dict[str, Any],
    renderer: TerminalRenderer,
    failing_model: ModelProfile,
    failing_tool: str,
    failure: FailureInfo,
    prior_run_dir: Path,
    message: str,
    cooldowns: CooldownManager,
) -> int | None:
    request = build_routing_request(
        workflow="implement",
        mode=None,
        context=ContextBundle(labels=["continuation_fallback"], text=""),
        excluded_models={failing_model.id},
        excluded_tools={failing_tool},
        config=config,
    )
    try:
        decision = select_routing_decision(config, request, cooldowns=cooldowns)
    except ValueError:
        renderer.warning(f"No alternative tool available; cannot fall back from {failing_tool}.")
        return None

    transcript_excerpt = read_output_excerpt(prior_run_dir / "transcript.log", max_chars=8_000)
    synthesized = (
        f"Continuation fallback from {failing_tool}/{failing_model.id}, which failed with {failure.failure_type.value}.\n\n"
        f"User reply to the previous session: {message}\n\n"
        "Below is the transcript excerpt from the previous session. Continue the work directly and apply any pending edits.\n\n"
        "--- previous transcript ---\n"
        f"{transcript_excerpt}\n"
        "--- end transcript ---\n"
    )

    fallback_run_dir = create_run_dir(f"fallback-{decision.primary.model.tool}")
    (fallback_run_dir / "task.txt").write_text(message, encoding="utf-8")
    (fallback_run_dir / "prompt.txt").write_text(synthesized, encoding="utf-8")
    route = attempt_to_route(config, "implement", request.routing_mode, decision.primary, decision.fallbacks, decision.reasons)
    launch_spec = build_launch_spec(config, route, synthesized, fallback_run_dir, model=decision.primary.model)
    (fallback_run_dir / "command.txt").write_text(launch_spec.redact_for_logs() + "\n", encoding="utf-8")

    renderer.fallback_started(failing_model.id, failure, decision)
    renderer.external_output_start(route.tool)
    exit_code = launch_pty(launch_spec.argv, fallback_run_dir, output_log_name="transcript.log", launch_spec=launch_spec)
    renderer.external_output_end(exit_code, route.tool)

    if exit_code == 0 and _mono.LAST_RUN_STATE is not None:
        _mono.LAST_RUN_STATE["tool"] = route.tool
        _mono.LAST_RUN_STATE["model_id"] = route.model_id
        _mono.LAST_RUN_STATE["provider"] = route.provider
        _mono.LAST_RUN_STATE["run_dir"] = str(fallback_run_dir)
        _mono.LAST_RUN_STATE["last_message"] = message
        _persist_last_run_state()
    return exit_code


def follow_up_loop(renderer: TerminalRenderer) -> None:
    while True:
        try:
            answer = input("↪ follow-up (Enter para voltar): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not answer:
            return
        launch_continuation(answer, renderer)





__all__ = [
    "_continuation_fallback",
    "follow_up_loop",
    "launch_continuation",
]
