"""Process launching: PTY interactive, one-shot text, route + continuation."""

from __future__ import annotations

from aimux.launchers.continuation import (
    _continuation_fallback,
    follow_up_loop,
    launch_continuation,
)
from aimux.launchers.oneshot import (
    OneShotTelemetry,
    _parse_oneshot_response,
    run_one_shot_model,
    run_one_shot_model_with_telemetry,
)
from aimux.launchers.pty import launch_pty, sync_pty_size
from aimux.launchers.native import launch_native, native_supported, set_native_cancel_provider, set_native_input_provider
from aimux.launchers.route import (
    build_launch_spec,
    build_tool_command,
    choose_handoff_mode,
    confirm_launch,
    launcher_prompt_for_file,
    print_model_selection,
    print_preview,
    prompt_file_for_run,
    render_command_template,
    run_route,
)

__all__ = [
    "OneShotTelemetry",
    "_continuation_fallback",
    "_parse_oneshot_response",
    "build_launch_spec",
    "build_tool_command",
    "choose_handoff_mode",
    "confirm_launch",
    "follow_up_loop",
    "launch_continuation",
    "launch_pty",
    "launch_native",
    "launcher_prompt_for_file",
    "print_model_selection",
    "print_preview",
    "prompt_file_for_run",
    "render_command_template",
    "run_one_shot_model",
    "run_one_shot_model_with_telemetry",
    "run_route",
    "sync_pty_size",
    "native_supported",
    "set_native_cancel_provider",
    "set_native_input_provider",
]
