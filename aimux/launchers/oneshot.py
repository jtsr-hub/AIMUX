"""One-shot, non-interactive model invocation + telemetry parsing."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

from aimux import _monolith as _mono
from aimux.config.tools import (
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    tool_runtime_config,
)
from aimux.cooldowns.failures import classify_failure, normalize_tool_output_for_failure
from aimux.cooldowns.manager import CooldownManager
from aimux.models.cli_name import append_model_arg
from aimux.types import FailureType, ModelProfile


@dataclass
class OneShotTelemetry:
    """Adapter-reported telemetry for one one-shot model call.

    All fields are best-effort. ``tokens_prompt`` / ``tokens_completion`` /
    ``cost_usd`` come from the adapter's structured output (e.g. claude
    --output-format=json -> ``usage.input_tokens`` / ``total_cost_usd``).
    When unset, the caller falls back to chars/4 estimation + the local
    pricing table.

    ``schema_warnings`` is populated by :func:`_parse_oneshot_response` when
    the structured envelope is recognisable but a field is missing or has a
    wrong type. Empty list means "parsed cleanly".
    """

    tokens_prompt: int | None = None
    tokens_completion: int | None = None
    cost_usd: float | None = None
    schema_warnings: list[str] | None = None


def _parse_oneshot_response(stdout: str) -> tuple[str, OneShotTelemetry]:
    """Detect adapter-structured JSON output and extract text + telemetry.

    Today this recognises Claude Code 2.x ``--output-format=json``:
        {"result": "...", "usage": {"input_tokens": N, "output_tokens": M},
         "total_cost_usd": 0.0123, ...}

    Other tools fall through to plain text + empty telemetry (the caller
    then falls back to chars/4 estimation).

    Defensive behaviour: when the JSON envelope is recognised but a field
    is missing or has an unexpected type, the parser logs a warning to
    stderr, records it on ``telemetry.schema_warnings``, and continues
    with the cleanly-extracted parts. Never raises.
    """
    text = normalize_tool_output_for_failure(stdout or "").strip()
    telemetry = OneShotTelemetry(schema_warnings=[])
    if not text:
        return text, telemetry
    parsed: dict | None = None
    if text.startswith("{") and text.endswith("}"):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, dict):
                parsed = loaded
        except json.JSONDecodeError:
            parsed = None
    if parsed and "result" in parsed:
        result_field = parsed.get("result")
        if not isinstance(result_field, str):
            telemetry.schema_warnings.append(
                f"`result` field is {type(result_field).__name__}, expected str"
            )
        text = str(result_field or "").strip() or text
        usage = parsed.get("usage")
        if usage is None:
            telemetry.schema_warnings.append("`usage` block missing — token counts unknown")
        elif not isinstance(usage, dict):
            telemetry.schema_warnings.append(
                f"`usage` is {type(usage).__name__}, expected dict — token counts unknown"
            )
        else:
            in_tok = usage.get("input_tokens") or usage.get("prompt_tokens")
            out_tok = usage.get("output_tokens") or usage.get("completion_tokens")
            if in_tok is None:
                telemetry.schema_warnings.append("`usage.input_tokens` missing")
            elif not isinstance(in_tok, (int, float)):
                telemetry.schema_warnings.append(
                    f"`usage.input_tokens` is {type(in_tok).__name__}, expected number"
                )
            else:
                telemetry.tokens_prompt = int(in_tok)
            if out_tok is None:
                telemetry.schema_warnings.append("`usage.output_tokens` missing")
            elif not isinstance(out_tok, (int, float)):
                telemetry.schema_warnings.append(
                    f"`usage.output_tokens` is {type(out_tok).__name__}, expected number"
                )
            else:
                telemetry.tokens_completion = int(out_tok)
        cost = parsed.get("total_cost_usd") or parsed.get("cost_usd")
        if cost is None:
            telemetry.schema_warnings.append("`total_cost_usd` missing — using estimate")
        elif not isinstance(cost, (int, float)):
            telemetry.schema_warnings.append(
                f"`total_cost_usd` is {type(cost).__name__}, expected number"
            )
        else:
            telemetry.cost_usd = float(cost)
        if telemetry.schema_warnings:
            # Surface ONE consolidated warning so noisy outputs don't drown
            # the user in repeated parser complaints.
            print(
                "aimux: one-shot telemetry parse drifted from expected schema — "
                "falling back to estimates. Details: "
                + "; ".join(telemetry.schema_warnings),
                file=sys.stderr,
            )
    # Always return a list (possibly empty) instead of None for downstream simplicity.
    if telemetry.schema_warnings is None:
        telemetry.schema_warnings = []
    return text, telemetry


def run_one_shot_model_with_telemetry(
    config: dict[str, Any],
    model: ModelProfile,
    prompt: str,
    timeout_seconds: int = 60,
) -> tuple[str, OneShotTelemetry] | None:
    """Non-interactive call to a specific model.

    Returns ``(text, telemetry)`` on success, or ``None`` on failure. The
    telemetry fields are populated when the adapter emits structured JSON
    (see :func:`_parse_oneshot_response`); otherwise they stay ``None`` and
    the caller falls back to chars/4 estimation.
    """
    tool_cfg = tool_runtime_config(config, model.tool)
    base_command = str(tool_cfg.get("oneshot_command") or tool_cfg.get("command") or model.tool)
    argv = shlex.split(base_command)
    if not argv:
        return None
    extra_args = _merged_tool_extra_args(config, model.tool, argv)
    if extra_args:
        pos = _extra_args_insertion_index(argv)
        argv = [*argv[:pos], *extra_args, *argv[pos:]]
    append_model_arg(argv, tool_cfg, model.id, model)
    argv.append(prompt)
    env = os.environ | _merged_tool_env(config, model.tool)
    try:
        proc = subprocess.run(
            argv,
            cwd=str(_mono.PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None

    combined_output = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    failure = classify_failure(proc.returncode, combined_output)
    if proc.returncode != 0 or failure.failure_type != FailureType.UNKNOWN:
        CooldownManager(config).apply_failure(model, failure)
        return None
    text, telemetry = _parse_oneshot_response(proc.stdout or "")
    return (text, telemetry) if text else None


def run_one_shot_model(
    config: dict[str, Any],
    model: ModelProfile,
    prompt: str,
    timeout_seconds: int = 60,
) -> str | None:
    """Back-compat wrapper that returns only the text (no telemetry).

    Used by ``refine_task``, ``models_judge``, ``analyze_project_for_init``,
    and other call sites that don't (yet) care about cost reporting.
    """
    pair = run_one_shot_model_with_telemetry(config, model, prompt, timeout_seconds)
    return pair[0] if pair else None




__all__ = [
    "OneShotTelemetry",
    "_parse_oneshot_response",
    "run_one_shot_model",
    "run_one_shot_model_with_telemetry",
]
