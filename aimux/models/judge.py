"""LLM-as-judge capability scoring for discovered models."""

from __future__ import annotations

import json
import re
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config, save_config
from aimux.models.registry import load_models
from aimux.models.scoring import tool_available
from aimux.rendering.renderer import get_renderer

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer
    from aimux.types import ModelProfile


_JUDGEABLE_SOURCES = {"opencode_models", "discovered", "built_in_alias", "built_in_default"}
_CAPABILITY_KEYS = ("reasoning", "coding", "debugging", "review", "architecture", "summarization", "long_context", "tool_use")


def _extract_first_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    depth = 0
    in_str = False
    escape = False
    start = -1
    for i, ch in enumerate(text):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    return json.loads(text[start:i + 1])
                except json.JSONDecodeError:
                    start = -1
    return None


def _pick_judge_model(config: dict[str, Any]) -> ModelProfile | None:
    candidates = [m for m in load_models(config) if m.enabled and tool_available(config, m)]
    if not candidates:
        return None
    cost_rank = {"low": 0, "medium": 1, "high": 2}
    return sorted(candidates, key=lambda m: (cost_rank.get(m.cost_tier, 2), -m.priority))[0]


def models_judge(renderer: TerminalRenderer | None = None, force: bool = False) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    judge = _pick_judge_model(config)
    if judge is None:
        renderer.warning("No enabled+available model to act as judge.")
        return
    renderer.info(f"Using {judge.id} ({judge.provider}/{judge.tool}) as judge.")
    cfg_models = config.get("models") or []
    targets = [
        entry for entry in cfg_models
        if entry.get("source") in _JUDGEABLE_SOURCES
        and (force or entry.get("capabilities_source") != "llm_judged")
    ]
    if not targets:
        renderer.info("Nothing to judge (no eligible discovered/built-in entries pending).")
        return
    renderer.info(f"Judging {len(targets)} model(s). This may take a while.")
    judged = 0
    failed: list[str] = []
    for entry in targets:
        mid = entry.get("id") or "?"
        provider = entry.get("provider") or "?"
        model_label = entry.get("tool_model_id") or entry.get("cli_model_arg_value") or mid
        keys = ", ".join(_CAPABILITY_KEYS)
        prompt = (
            f"You are rating an AI coding model. Model: '{provider}/{model_label}'. "
            f"From its public reputation, benchmarks, and documented capabilities, "
            f"rate it from 0 to 10 on each of: {keys}. "
            f"Return ONLY a single JSON object with these exact keys and integer values. "
            f"No prose, no markdown code fence, no signoff. Just JSON."
        )
        from aimux.launchers.oneshot import run_one_shot_model  # noqa: E402
        output = run_one_shot_model(config, judge, prompt, timeout_seconds=60)
        if not output:
            failed.append(mid)
            renderer.warning(f"  judge call failed: {mid}")
            continue
        parsed = _extract_first_json_object(output)
        if not parsed:
            failed.append(mid)
            renderer.warning(f"  could not parse JSON for {mid}")
            continue
        clamped: dict[str, int] = {}
        for key in _CAPABILITY_KEYS:
            value = parsed.get(key)
            if isinstance(value, (int, float)):
                clamped[key] = max(0, min(10, int(round(float(value)))))
        if not clamped:
            failed.append(mid)
            renderer.warning(f"  no usable capability values for {mid}")
            continue
        existing = entry.get("capabilities") or {}
        entry["capabilities"] = {**existing, **clamped}
        entry["capabilities_source"] = "llm_judged"
        judged += 1
        renderer.info(f"  judged: {mid}  ({', '.join(f'{k}={v}' for k, v in clamped.items())})")
    save_config(config)
    summary = f"Judged {judged}/{len(targets)} models."
    if failed:
        summary += f" Failed: {', '.join(failed)}"
    renderer.info(summary)




__all__ = [
    "_CAPABILITY_KEYS",
    "_JUDGEABLE_SOURCES",
    "_extract_first_json_object",
    "_pick_judge_model",
    "models_judge",
]
