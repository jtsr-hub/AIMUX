"""Step runners: oneshot, streaming, parallel + role model resolution."""

from __future__ import annotations

import asyncio
import json
import os
import re
import select
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config.tools import (
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    tool_runtime_config,
)
from aimux.cooldowns import classify_failure, failure_allows_retry
from aimux.cooldowns.failures import normalize_tool_output_for_failure
from aimux.launchers import (
    OneShotTelemetry,
    _parse_oneshot_response,
    launch_pty,
    run_one_shot_model,
    run_one_shot_model_with_telemetry,
    run_route,
)
from aimux.models.cli_name import append_model_arg
from aimux.models.judge import _extract_first_json_object
from aimux.models.registry import as_list, humanize_model_id, load_models
from aimux.models.scoring import score_model, tool_available
from aimux.orchestrator.budgets import (
    _estimate_cost,
    _estimate_cost_usd,
    _estimate_tokens,
    _log_step,
)
from aimux.prompts import load_prompt_template
from aimux.types import (
    ContextBundle,
    ExecutionPlan,
    ExecutionStep,
    ModelProfile,
    RoutingRequest,
    StepResult,
)
from aimux.util.text import truncate

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer



def _resolve_role_models(
    config: dict[str, Any],
    role_cfg: dict[str, Any],
    cooldowns: "CooldownManager | None" = None,
) -> list[ModelProfile]:
    """Pick an ordered list of candidate models for one role.

    Precedence:
      1. role_cfg.preferred (explicit ids) — then role_cfg.fallback appended
      2. score every enabled+available model, biased by capabilities + cost_preference
    """
    all_models = [m for m in load_models(config) if m.enabled and tool_available(config, m)]
    if cooldowns is not None:
        all_models = [m for m in all_models if cooldowns.is_available(m)]
    by_id = {m.id: m for m in all_models}

    explicit_pref = list(role_cfg.get("preferred") or [])
    explicit_fb = list(role_cfg.get("fallback") or [])
    if explicit_pref or explicit_fb:
        seq: list[ModelProfile] = []
        seen: set[str] = set()
        for mid in [*explicit_pref, *explicit_fb]:
            m = by_id.get(mid)
            if m and m.id not in seen:
                seq.append(m)
                seen.add(m.id)
        if seq:
            return seq

    caps_pref: list[str] = list(role_cfg.get("preferred_capabilities") or [])
    cost_pref = role_cfg.get("cost_preference") or "balanced"
    from aimux.orchestrator.plan import _COST_PREF_ORDER  # noqa: E402
    cost_order = _COST_PREF_ORDER.get(cost_pref, _COST_PREF_ORDER["balanced"])
    cost_rank = {tier: i for i, tier in enumerate(cost_order)}

    def score(m: ModelProfile) -> tuple[int, int, int]:
        cap_score = -sum((m.capabilities or {}).get(k, 5) for k in caps_pref) if caps_pref else 0
        cost_score = cost_rank.get(m.cost_tier, 9)
        return (cost_score, cap_score, -m.priority)

    return sorted(all_models, key=score)


def _render_role_template(
    role: str,
    *,
    raw_input: str,
    workflow: str,
    context: str,
    extras: dict[str, str] | None = None,
    max_output_chars: int = 6000,
) -> str:
    """Load .aimux/prompts/<role>.md and substitute placeholders."""
    template = load_prompt_template(role)
    payload: dict[str, str] = {
        "raw_input": raw_input or "",
        "workflow": workflow or "",
        "context": context or "(no context)",
        "max_output_chars": str(max_output_chars),
        "executor_output": "",
        "candidate_outputs": "",
        "critic_feedback": "",
    }
    if extras:
        payload.update({k: str(v) for k, v in extras.items()})
    try:
        return template.format(**payload)
    except (KeyError, IndexError) as exc:
        # Missing placeholder in template — surface plainly rather than crashing.
        return f"# {role}\n\n{raw_input}\n\n[template error: {exc}]"


def _parse_json_blob(text: str) -> dict | None:
    """Best-effort JSON parse, tolerating ```json fences and prose around the object."""
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        # Strip code fence
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:].lstrip()
        s = s.rstrip("`").strip()
    try:
        loaded = json.loads(s)
        return loaded if isinstance(loaded, dict) else None
    except json.JSONDecodeError:
        pass
    # Try the existing extractor (finds first balanced {...})
    extracted = _extract_first_json_object(s)
    return extracted if isinstance(extracted, dict) else None


def _mirror_stdout(chunk: bytes) -> None:
    """Write subprocess bytes live, even when stdout is captured by tests."""
    try:
        os.write(sys.stdout.fileno(), chunk)
    except (AttributeError, OSError, ValueError):
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:
            buffer.write(chunk)
        else:
            sys.stdout.write(chunk.decode("utf-8", errors="replace"))
    sys.stdout.flush()


def _run_step_oneshot(
    config: dict[str, Any],
    step: ExecutionStep,
    prompt: str,
    candidate_models: list[ModelProfile],
    renderer: TerminalRenderer,
    timeout_seconds: int | None = None,
    *,
    plan_id: str | None = None,
    mode: str | None = None,
) -> StepResult:
    """Run one non-streaming step: try each candidate model until one returns output.

    When both ``plan_id`` and ``mode`` are provided, the result is appended to
    .aimux/sessions/steps.jsonl for phase-4 analytics.
    """
    timeout = timeout_seconds or step.timeout_seconds or 120
    if not candidate_models:
        result = StepResult(
            step_id=step.step_id, role=step.role, status="failed",
            error="no candidate models available for this role",
        )
        if plan_id and mode:
            _log_step(plan_id, mode, result)
        return result
    started_label = "running" if step.role != "synthesizer" else "synthesizing"
    for model in candidate_models:
        renderer.info(f"▶ step {step.step_id} ({step.role}): {started_label} with {model.id}…")
        start = time.monotonic()
        pair = run_one_shot_model_with_telemetry(config, model, prompt, timeout_seconds=timeout)
        elapsed_ms = int((time.monotonic() - start) * 1000)
        if pair:
            output, telemetry = pair
            # Use adapter-reported numbers when available; otherwise fall back
            # to chars/4 estimate + the local pricing table.
            ptok = telemetry.tokens_prompt if telemetry.tokens_prompt is not None else _estimate_tokens(prompt)
            ctok = telemetry.tokens_completion if telemetry.tokens_completion is not None else _estimate_tokens(output)
            if telemetry.cost_usd is not None:
                cost = round(telemetry.cost_usd, 6)
                known = True
            else:
                cost, known = _estimate_cost(model.id, ptok, ctok)
            result = StepResult(
                step_id=step.step_id, role=step.role, status="ok",
                model=model.id, provider=model.provider, output=output,
                latency_ms=elapsed_ms,
                tokens_prompt=ptok, tokens_completion=ctok,
                cost_usd=cost, cost_known=known,
            )
            if plan_id and mode:
                _log_step(plan_id, mode, result)
            return result
        renderer.warning(f"  ↳ {model.id} returned no output; trying next…")
    result = StepResult(
        step_id=step.step_id, role=step.role, status="failed",
        error=f"all {len(candidate_models)} candidate model(s) failed",
    )
    if plan_id and mode:
        _log_step(plan_id, mode, result)
    return result


def _run_step_streaming(
    config: dict[str, Any],
    step: ExecutionStep,
    prompt: str,
    candidate_models: list[ModelProfile],
    renderer: TerminalRenderer,
    timeout_seconds: int | None = None,
    *,
    plan_id: str | None = None,
    mode: str | None = None,
) -> StepResult:
    """Run one step while mirroring bytes to the terminal as they arrive."""
    timeout = timeout_seconds or step.timeout_seconds or 240
    if not candidate_models:
        return StepResult(
            step_id=step.step_id, role=step.role, status="failed",
            error="no candidate models available for this role",
        )
    for model in candidate_models:
        tool_cfg = tool_runtime_config(config, model.tool)
        base = str(tool_cfg.get("oneshot_command") or tool_cfg.get("command") or model.tool)
        argv = shlex.split(base)
        if not argv:
            continue
        extra = _merged_tool_extra_args(config, model.tool, argv)
        if extra:
            pos = _extra_args_insertion_index(argv)
            argv = [*argv[:pos], *extra, *argv[pos:]]
        append_model_arg(argv, tool_cfg, model.id, model)
        argv.append(prompt)
        env = os.environ | _merged_tool_env(config, model.tool)
        renderer.info(f"▶ step {step.step_id} ({step.role}): streaming via {model.id}…")
        start = time.monotonic()
        buf: list[str] = []
        try:
            proc = subprocess.Popen(
                argv, cwd=str(_mono.PROJECT_ROOT), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except (FileNotFoundError, OSError) as exc:
            renderer.warning(f"  ↳ {model.id} launch failed: {exc}; trying next…")
            continue
        try:
            assert proc.stdout is not None
            stdout_fd = proc.stdout.fileno()
            deadline = time.monotonic() + timeout
            raw = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(argv, timeout)
                readable, _, _ = select.select([stdout_fd], [], [], min(0.2, remaining))
                if readable:
                    chunk = os.read(stdout_fd, 4096)
                    if not chunk:
                        break
                    raw.extend(chunk)
                    _mirror_stdout(chunk)
                elif proc.poll() is not None:
                    break
            proc.wait(timeout=1)
            buf.append(raw.decode("utf-8", errors="replace"))
        except subprocess.TimeoutExpired:
            proc.kill()
            renderer.warning(f"  ↳ {model.id} timed out after {timeout}s; trying next…")
            continue
        elapsed_ms = int((time.monotonic() - start) * 1000)
        rc = proc.returncode or 0
        if rc != 0 and not buf:
            renderer.warning(f"  ↳ {model.id} exited {rc}; trying next…")
            continue
        output = normalize_tool_output_for_failure("".join(buf)).strip()
        ptok = _estimate_tokens(prompt)
        ctok = _estimate_tokens(output)
        cost, known = _estimate_cost(model.id, ptok, ctok)
        result = StepResult(
            step_id=step.step_id, role=step.role, status="ok",
            model=model.id, provider=model.provider, output=output,
            latency_ms=elapsed_ms,
            tokens_prompt=ptok, tokens_completion=ctok,
            cost_usd=cost, cost_known=known,
        )
        if plan_id and mode:
            _log_step(plan_id, mode, result)
        return result
    result = StepResult(
        step_id=step.step_id, role=step.role, status="failed",
        error=f"all {len(candidate_models)} candidate model(s) failed (streaming)",
    )
    if plan_id and mode:
        _log_step(plan_id, mode, result)
    return result


def _run_steps_parallel(
    config: dict[str, Any],
    items: list[tuple[ExecutionStep, str, list[ModelProfile]]],
    renderer: TerminalRenderer,
    *,
    plan_id: str | None = None,
    mode: str | None = None,
) -> list[StepResult]:
    """Run several one-shot steps concurrently using threads."""
    import threading
    results: list[StepResult | None] = [None] * len(items)

    def _worker(idx: int, step: ExecutionStep, prompt: str, models: list[ModelProfile]) -> None:
        results[idx] = _run_step_oneshot(
            config, step, prompt, models, renderer,
            plan_id=plan_id, mode=mode,
        )

    threads: list[threading.Thread] = []
    for i, (step, prompt, models) in enumerate(items):
        t = threading.Thread(target=_worker, args=(i, step, prompt, models), daemon=True)
        threads.append(t)
        t.start()
    for t in threads:
        t.join()
    return [r or StepResult(step_id="?", role="?", status="failed", error="worker did not return") for r in results]




__all__ = [
    "_parse_json_blob",
    "_render_role_template",
    "_resolve_role_models",
    "_run_step_oneshot",
    "_run_step_streaming",
    "_run_steps_parallel",
]
