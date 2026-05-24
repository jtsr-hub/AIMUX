"""Per-run files and history.jsonl entries."""

from __future__ import annotations

import datetime as dt
import json
import shlex
from pathlib import Path
from typing import Any

from aimux import _monolith as _mono
from aimux.models.registry import humanize_model_id
from aimux.paths import HISTORY_LOG, SESSION_LOG, SESSIONS_DIR
from aimux.rendering.renderer import relative_path
from aimux.types import (
    ContextBundle,
    RefinementResult,
    Route,
    RoutingAttempt,
    RoutingDecision,
    ToolLaunchSpec,
)


def timestamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def create_run_dir(workflow: str) -> Path:
    for _attempt in range(10):
        run_dir = _mono.RUNS_DIR / f"{timestamp()}-{workflow}"
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
            return run_dir
        except FileExistsError:
            continue
    raise RuntimeError("Could not create a unique run directory")


def write_run_files(
    run_dir: Path,
    task: str,
    route: Route,
    context: ContextBundle,
    prompt: str,
    command: list[str],
    refinement: RefinementResult,
    decision: RoutingDecision | None = None,
    command_log: str | None = None,
    launch_spec: ToolLaunchSpec | None = None,
) -> None:
    rendered_command_log = command_log or shlex.join(command)
    (run_dir / "task.txt").write_text(task + "\n", encoding="utf-8")
    (run_dir / "raw_input.txt").write_text(refinement.raw_input + "\n", encoding="utf-8")
    (run_dir / "workflow_guess.txt").write_text(refinement.workflow_guess + "\n", encoding="utf-8")
    (run_dir / "refined_prompt.txt").write_text(refinement.refined_prompt + "\n", encoding="utf-8")
    (run_dir / "final_prompt.txt").write_text(prompt, encoding="utf-8")
    # prompt.md is the canonical final prompt file (also written by build_launch_spec).
    prompt_md_path = run_dir / "prompt.md"
    if not prompt_md_path.exists():
        prompt_md_path.write_text(prompt, encoding="utf-8")
    handoff_mode = launch_spec.prompt_handoff_mode if launch_spec else None
    cli_value = launch_spec.cli_model_arg_value if launch_spec else route.cli_model_arg_value
    display_name = (launch_spec.display_model_name if launch_spec else "") or route.display_name or humanize_model_id(route.model_id)
    common = {
        "raw_input": refinement.raw_input,
        "workflow_guess": refinement.workflow_guess,
        "effective_task": refinement.effective_task,
        "prompt_refinement": {
            "mode": refinement.mode,
            "used_refined": refinement.used_refined,
            "method": refinement.method,
            "refiner_model": refinement.refiner_model_id,
            "refiner_provider": refinement.refiner_provider,
            "failure": refinement.failure,
        },
        "workflow": route.workflow,
        "mode": route.mode,
        "selected_model": route.model_id,
        "selected_display_model_name": display_name,
        "provider": route.provider,
        "tool": route.tool,
        "model_hint": route.model_hint,
        "cli_model_arg_value": cli_value,
        "family": route.family,
        "validated": route.validated,
        "handoff_mode": handoff_mode,
        "prompt_file_path": relative_path(launch_spec.prompt_file_path) if launch_spec and launch_spec.prompt_file_path else relative_path(prompt_md_path),
        "transcript_path": relative_path(run_dir / "transcript.log"),
        "command_template": route.command,
        "command": rendered_command_log,
        "required_capabilities": route.required_capabilities,
        "reason": route.reason,
        "tradeoff": route.tradeoff,
        "cheaper_alternative": route.cheaper_alternative,
        "stronger_alternative": route.stronger_alternative,
        "fallbacks": route.fallbacks or [],
        "score": route.score,
        "ranked_candidates": [
            {
                "id": item.model.id,
                "display_name": item.model.display_name or humanize_model_id(item.model.id),
                "provider": item.model.provider,
                "tool": item.model.tool,
                "cli_model_arg_value": item.model.cli_model_arg_value if item.model.cli_model_arg_value_set else (item.model.tool_model_id or None),
                "score": item.score,
                "capability_score": item.capability_score,
                "quality_score": item.quality_score,
                "reasons": item.reasons,
            }
            for item in (decision.ranked_candidates if decision else [])
        ],
        "context_labels": context.labels,
        "context_truncated": context.truncated,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    (run_dir / "route.json").write_text(json.dumps(common, indent=2) + "\n", encoding="utf-8")
    run_json = dict(common)
    run_json["run_id"] = run_dir.name
    run_json["cwd"] = str(_mono.PROJECT_ROOT)
    (run_dir / "run.json").write_text(json.dumps(run_json, indent=2) + "\n", encoding="utf-8")
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    (run_dir / "context.txt").write_text(context.text + "\n", encoding="utf-8")
    (run_dir / "context.json").write_text(
        json.dumps(
            {
                "labels": context.labels,
                "char_count": len(context.text),
                "truncated": context.truncated,
                "sources": [{"source": label, "char_count": len(context.text)} for label in context.labels],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "command.txt").write_text(rendered_command_log + "\n", encoding="utf-8")
    if not (run_dir / "diagnostics.log").exists():
        (run_dir / "diagnostics.log").write_text(context.diagnostics, encoding="utf-8")


def append_session(
    run_dir: Path,
    task: str,
    route: Route,
    launched: bool,
    exit_code: int | None = None,
    command: list[str] | None = None,
    attempts: int = 1,
    command_log: str | None = None,
    launch_spec: ToolLaunchSpec | None = None,
) -> None:
    display_name = (launch_spec.display_model_name if launch_spec else "") or route.display_name or humanize_model_id(route.model_id)
    cli_value = launch_spec.cli_model_arg_value if launch_spec else route.cli_model_arg_value
    transcript_path = relative_path(run_dir / "transcript.log")
    prompt_file_path = relative_path(launch_spec.prompt_file_path) if launch_spec and launch_spec.prompt_file_path else relative_path(run_dir / "prompt.md")
    record = {
        "run_id": run_dir.name,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "task": task,
        "raw_input": task,
        "workflow": route.workflow,
        "mode": route.mode,
        "selected_model": route.model_id,
        "display_model_name": display_name,
        "provider": route.provider,
        "tool": route.tool,
        "model_hint": route.model_hint,
        "cli_model_arg_value": cli_value,
        "handoff_mode": launch_spec.prompt_handoff_mode if launch_spec else None,
        "command_template": route.command,
        "command": command_log or (shlex.join(command) if command else route.command),
        "run_dir": relative_path(run_dir),
        "transcript_path": transcript_path,
        "prompt_file_path": prompt_file_path,
        "metadata_path": relative_path(run_dir / "run.json"),
        "launched": launched,
        "exit_code": exit_code,
        "attempts": attempts,
    }
    line = json.dumps(record) + "\n"
    with SESSION_LOG.open("a", encoding="utf-8") as f:
        f.write(line)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    with HISTORY_LOG.open("a", encoding="utf-8") as f:
        f.write(line)


def record_attempts(run_dir: Path, attempts: list[RoutingAttempt]) -> None:
    data = [attempt.__dict__ for attempt in attempts]
    (run_dir / "routing_attempts.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def update_route_attempts(run_dir: Path, attempts: list[RoutingAttempt]) -> None:
    route_path = run_dir / "route.json"
    if not route_path.exists():
        return
    try:
        data = json.loads(route_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    data["routing_attempts"] = [attempt.__dict__ for attempt in attempts]
    route_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def record_launch_spec(run_dir: Path, spec: ToolLaunchSpec, exit_code: int | None = None) -> None:
    data = {
        "tool_id": spec.tool_id,
        "model_id": spec.model_id,
        "display_model_name": spec.display_model_name,
        "cli_model_arg_value": spec.cli_model_arg_value,
        "provider": spec.provider,
        "handoff_mode": spec.prompt_handoff_mode,
        "prompt_file_path": relative_path(spec.prompt_file_path) if spec.prompt_file_path else None,
        "argv_redacted": spec.redact_for_logs(),
        "prompt_injected": spec.prompt_injected,
        "submit_newline_sent": spec.submit_newline_sent,
        "exit_code": exit_code,
    }
    (run_dir / f"handoff-{spec.run_id}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    route_path = run_dir / "route.json"
    if route_path.exists():
        try:
            route_data = json.loads(route_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return
        route_data["handoff"] = data
        route_path.write_text(json.dumps(route_data, indent=2) + "\n", encoding="utf-8")




__all__ = [
    "append_session",
    "create_run_dir",
    "record_attempts",
    "record_launch_spec",
    "timestamp",
    "update_route_attempts",
    "write_run_files",
]
