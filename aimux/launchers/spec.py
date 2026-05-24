"""Pure-data helpers: build the launch spec, argv, prompt files, handoff mode.

Separated from ``route.py`` so ``run_route``'s cooldown/fallback loop reads
cleanly without 250 lines of argv assembly inline.
"""

from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config
from aimux.config.tools import (
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    handoff_config,
    tool_runtime_config,
)
from aimux.constants import MAX_CONTEXT_CHARS
from aimux.models.cli_name import append_model_arg, model_cli_name, resolve_model_for_tool
from aimux.models.registry import humanize_model_id
from aimux.rendering.renderer import display_tool, relative_path
from aimux.types import (
    ContextBundle,
    ModelProfile,
    Route,
    RoutingDecision,
    ScoredModel,
    ToolLaunchSpec,
)

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def print_preview(route: Route, context: ContextBundle, run_dir: Path, command: list[str]) -> None:
    print(f"Intent: {route.workflow}")
    print(f"Mode: {route.mode}")
    print(f"Selected model: {route.model_id}")
    print(f"Provider/tool: {route.provider} / {route.tool}")
    print("Reason:")
    for item in route.reason:
        print(f"- {item}")
    print(
        "Tradeoff: "
        f"speed={route.tradeoff['speed']}, "
        f"cost={route.tradeoff['cost']}, "
        f"reasoning={route.tradeoff['reasoning_quality']}, "
        f"context={route.tradeoff['context']}"
    )
    if route.cheaper_alternative:
        print(f"Alternative cheaper option: {route.cheaper_alternative}")
    if route.stronger_alternative:
        print(f"Alternative stronger option: {route.stronger_alternative}")
    if route.fallbacks:
        print(f"Fallbacks: {', '.join(route.fallbacks)}")
    print(f"Context: {', '.join(context.labels)}")
    if context.truncated:
        print(f"Context was truncated to {MAX_CONTEXT_CHARS} characters.")
    print(f"Command: {shlex.join(command)}")
    print(f"Run metadata: {relative_path(run_dir)}")


def confirm_launch(default_yes: bool = True) -> bool:
    if os.environ.get("AIMUX_NATIVE_AUTO_CONFIRM") == "1":
        return True
    suffix = "Enter/Y run · n cancel" if default_yes else "y run · Enter/N cancel"
    answer = input(f"Decision [{suffix}] > ").strip().lower()
    if not answer:
        return default_yes
    return answer in {"y", "yes"}


def render_command_template(route: Route, task: str, prompt: str, run_dir: Path) -> str:
    prompt_file = run_dir / "prompt.txt"
    context_file = run_dir / "context.txt"
    replacements = {
        "{workflow}": shlex.quote(route.workflow),
        "{tool}": shlex.quote(route.tool),
        "{model_hint}": shlex.quote(route.model_hint),
        "{model_id}": shlex.quote(route.model_id),
        "{provider}": shlex.quote(route.provider),
        "{mode}": shlex.quote(route.mode),
        "{task}": shlex.quote(task),
        "{prompt_file}": shlex.quote(str(prompt_file)),
        "{context_file}": shlex.quote(str(context_file)),
    }
    rendered = route.command
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)
    return rendered


def build_tool_command(route: Route, task: str, prompt: str, run_dir: Path) -> list[str]:
    rendered_command = render_command_template(route, task, prompt, run_dir)
    command = shlex.split(rendered_command)
    if not command:
        raise ValueError("Route command is empty")

    # Optional config hook for local CLI setups that accept an initial prompt.
    # Leave unset by default to preserve interactivity across different installs.
    config = load_config()
    pass_prompt = bool(config.get("pass_prompt_as_argument", False))
    if pass_prompt:
        command.append(prompt)
    return command


def prompt_file_for_run(run_dir: Path) -> Path:
    return run_dir / "prompt.md"


def launcher_prompt_for_file(prompt_file: Path) -> str:
    return "\n".join(
        [
            "The full task prompt and context have been prepared at:",
            relative_path(prompt_file),
            "",
            "Please read that file first, then execute the task. Do not ignore the instructions inside it.",
        ]
    )


def choose_handoff_mode(config: dict[str, Any], tool_cfg: dict[str, Any], prompt: str) -> str:
    requested = str(tool_cfg.get("prompt_mode") or handoff_config(config).get("default_mode", "auto"))
    if requested != "auto":
        return requested
    handoff_cfg = handoff_config(config)
    large = len(prompt) >= int(handoff_cfg.get("large_prompt_char_threshold", 24_000))
    if large and bool(handoff_cfg.get("write_prompt_file", True)):
        if bool(tool_cfg.get("supports_prompt_file", False)):
            return "temp_file"
        return "paste_after_launch"
    if bool(tool_cfg.get("supports_prompt_arg", False)):
        return "arg"
    return "paste_after_launch"


def build_launch_spec(
    config: dict[str, Any],
    route: Route,
    final_prompt: str,
    run_dir: Path,
    handoff_mode: str | None = None,
    model: ModelProfile | None = None,
) -> ToolLaunchSpec:
    tool_cfg = tool_runtime_config(config, route.tool)
    if not bool(tool_cfg.get("enabled", True)):
        raise ValueError(f"Tool is disabled: {route.tool}")
    command_template = str(tool_cfg.get("command") or route.command)
    route_for_command = Route(
        workflow=route.workflow,
        mode=route.mode,
        model_id=route.model_id,
        provider=route.provider,
        tool=route.tool,
        model_hint=route.model_hint,
        command=command_template,
        required_capabilities=route.required_capabilities,
        reason=route.reason,
        tradeoff=route.tradeoff,
        cheaper_alternative=route.cheaper_alternative,
        stronger_alternative=route.stronger_alternative,
        fallbacks=route.fallbacks,
        score=route.score,
    )
    rendered_command = render_command_template(route_for_command, "", final_prompt, run_dir)
    argv = shlex.split(rendered_command)
    if not argv:
        raise ValueError("Tool command is empty")

    extra_args = _merged_tool_extra_args(config, route.tool, argv)
    if extra_args:
        pos = _extra_args_insertion_index(argv)
        argv = [*argv[:pos], *extra_args, *argv[pos:]]
    tool_env = _merged_tool_env(config, route.tool)

    model = model or resolve_model_for_tool(config, route.model_id)
    cli_value = model_cli_name(tool_cfg, route.model_id, model)

    mode = handoff_mode or choose_handoff_mode(config, tool_cfg, final_prompt)
    prompt_file_path: Path | None = None
    prompt_text = final_prompt
    handoff_cfg = handoff_config(config)
    large = len(final_prompt) >= int(handoff_cfg.get("large_prompt_char_threshold", 24_000))

    if bool(handoff_cfg.get("write_prompt_file", True)) or mode == "temp_file":
        prompt_file_path = prompt_file_for_run(run_dir)
        prompt_file_path.write_text(final_prompt, encoding="utf-8")

    if mode == "arg":
        append_model_arg(argv, tool_cfg, route.model_id, model)
        argv.append(final_prompt)
    elif mode == "temp_file":
        if prompt_file_path is None:
            prompt_file_path = prompt_file_for_run(run_dir)
            prompt_file_path.write_text(final_prompt, encoding="utf-8")
        append_model_arg(argv, tool_cfg, route.model_id, model)
        if bool(tool_cfg.get("supports_prompt_file", False)):
            prompt_file_arg = str(tool_cfg.get("prompt_file_arg") or "--prompt-file")
            argv.extend([prompt_file_arg, str(prompt_file_path)])
            prompt_text = ""
        else:
            mode = "paste_after_launch"
            prompt_text = launcher_prompt_for_file(prompt_file_path)
    elif mode == "paste_after_launch":
        append_model_arg(argv, tool_cfg, route.model_id, model)
        if large and prompt_file_path is not None:
            prompt_text = launcher_prompt_for_file(prompt_file_path)
    elif mode == "stdin":
        append_model_arg(argv, tool_cfg, route.model_id, model)

    return ToolLaunchSpec(
        tool_id=route.tool,
        command=command_template,
        argv=argv,
        env=tool_env,
        cwd=_mono.PROJECT_ROOT,
        prompt_handoff_mode=mode,
        prompt_text=prompt_text,
        prompt_file_path=prompt_file_path,
        model_id=route.model_id,
        provider=route.provider,
        run_id=run_dir.name,
        paste_delay_ms=int(tool_cfg.get("paste_delay_ms", 500)),
        submit_after_paste=bool(tool_cfg.get("submit_after_paste", True)),
        cli_model_arg_value=cli_value,
        display_model_name=(model.display_name if model else "") or humanize_model_id(route.model_id),
    )




# Failure classification helpers moved to ``aimux.cooldowns.failures``.
from aimux.cooldowns import (  # noqa: E402
    _seconds_for_unit,
    classify_failure,
    failure_allows_retry,
    normalize_tool_output_for_failure,
    parse_reset_time,
    read_output_excerpt,
)




def print_model_selection(decision: RoutingDecision) -> None:
    primary = decision.primary
    print("[model selection]")
    print(f"selected: {primary.model.id}")
    print(f"provider: {primary.model.provider}")
    print(f"tool: {primary.model.tool}")
    print(f"score: {primary.score:.2f}")
    if decision.fallbacks:
        print("fallbacks:")
        for index, fallback in enumerate(decision.fallbacks[:3], start=1):
            print(f"{index}. {fallback.model.id} via {fallback.model.tool}")
    print("reason:")
    for reason in decision.reasons:
        print(f"- {reason}")


# Project context scaffolding moved to ``aimux.project.context``.
from aimux.project import (  # noqa: E402
    _split_context,
    analyze_project_for_init,
    append_context_entry,
    context_template,
    init_project_context,
    read_project_context,
)




# All four functions above moved to ``aimux.project.context`` via the
# ``from aimux.project import ...`` block earlier in this module.


# attempt_to_route lives in ``aimux.routing.decision``.
from aimux.routing import attempt_to_route  # noqa: E402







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
]
