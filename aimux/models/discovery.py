"""Model discovery via the upstream CLIs (opencode models, etc.)."""

from __future__ import annotations

import datetime as dt
import json
import re
import shlex
import shutil
import subprocess
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config, save_config
from aimux.config.tools import tool_runtime_config
from aimux.models.cli_name import model_cli_name
from aimux.models.registry import as_list, load_models
from aimux.paths import MODELS_CACHE
from aimux.rendering.renderer import get_renderer, relative_path

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def _parse_opencode_models_verbose(text: str) -> list[dict[str, Any]]:
    """Parse opencode's mixed id-line + JSON-block output into a list of dicts."""
    out: list[dict[str, Any]] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line.startswith("{"):
            i += 1
            continue
        depth = 0
        in_str = False
        escape = False
        buf: list[str] = []
        j = i
        finished = False
        while j < len(lines) and not finished:
            buf.append(lines[j])
            for ch in lines[j]:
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
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        finished = True
                        break
            j += 1
        try:
            out.append(json.loads("\n".join(buf)))
        except json.JSONDecodeError:
            pass
        i = j + 1
    return out


def _opencode_cost_tier(meta: dict[str, Any]) -> str:
    cost = (meta.get("cost") or {})
    output_cost = cost.get("output") or 0
    if isinstance(output_cost, (int, float)):
        if output_cost == 0:
            return "low"
        if output_cost <= 2:
            return "low"
        if output_cost <= 10:
            return "medium"
    return "high"


def _opencode_latency_tier(model_id: str) -> str:
    name = model_id.lower()
    if any(tag in name for tag in ("fast", "mini", "flash")):
        return "fast"
    if any(tag in name for tag in ("pro", "reasoner", "reasoning", "opus")):
        return "slow"
    return "medium"


def _opencode_capabilities(meta: dict[str, Any]) -> dict[str, int]:
    caps = {
        "reasoning": 7,
        "coding": 7,
        "debugging": 7,
        "review": 7,
        "architecture": 7,
        "summarization": 7,
        "long_context": 7,
        "tool_use": 7,
    }
    flags = meta.get("capabilities") or {}
    if flags.get("reasoning"):
        caps["reasoning"] = 8
    if flags.get("toolcall"):
        caps["tool_use"] = 8
    ctx_window = ((meta.get("limit") or {}).get("context") or 0)
    if isinstance(ctx_window, (int, float)) and ctx_window >= 200_000:
        caps["long_context"] = 9
    name = (meta.get("id") or "").lower()
    if any(tag in name for tag in ("codex", "coder")):
        caps["coding"] = 9
        caps["debugging"] = 8
    if any(tag in name for tag in ("reasoner", "pro")):
        caps["reasoning"] = max(caps["reasoning"], 9)
        caps["architecture"] = max(caps["architecture"], 8)
    return caps


def _opencode_seed(meta: dict[str, Any]) -> dict[str, Any]:
    provider = meta.get("providerID") or "opencode"
    model_id = meta.get("id") or "unknown"
    cli_value = f"{provider}/{model_id}"
    ctx_window = ((meta.get("limit") or {}).get("context") or 128_000)
    priority = 65
    if _opencode_cost_tier(meta) != "low":
        priority += 5
    if any(tag in model_id.lower() for tag in ("pro", "reasoner")):
        priority += 5
    if model_id.endswith("-free") or provider == "opencode":
        priority -= 5
    return {
        "display_name": meta.get("name") or model_id,
        "tool_model_id": model_id,
        "cli_model_arg_value": cli_value,
        "provider": provider,
        "tool": "opencode",
        "family": meta.get("family") or provider,
        "validated": False,
        "source": "opencode_models",
        "capabilities": _opencode_capabilities(meta),
        "cost_tier": _opencode_cost_tier(meta),
        "latency_tier": _opencode_latency_tier(model_id),
        "context_window": int(ctx_window) if isinstance(ctx_window, (int, float)) else 128_000,
        "priority": priority,
    }


def discover_models_from_tools(config: dict[str, Any]) -> dict[str, Any]:
    sources: dict[str, Any] = {}
    for tool_id in ("claude_code", "opencode"):
        tool_cfg = tool_runtime_config(config, tool_id)
        command = shlex.split(str(tool_cfg.get("command") or tool_id))
        if not command or not shutil.which(command[0]):
            sources[tool_id] = {"status": "tool_missing", "models": []}
            continue
        seeds: list[dict[str, Any]] = []
        if tool_id == "claude_code":
            for alias, display, cost_tier, latency_tier, caps in (
                ("sonnet", "Claude Sonnet", "medium", "medium",
                 {"reasoning": 8, "coding": 8, "debugging": 8, "review": 8,
                  "architecture": 7, "summarization": 7, "long_context": 7, "tool_use": 8}),
                ("opus", "Claude Opus", "high", "slow",
                 {"reasoning": 9, "coding": 8, "debugging": 8, "review": 9,
                  "architecture": 9, "summarization": 9, "long_context": 9, "tool_use": 7}),
                ("haiku", "Claude Haiku", "low", "fast",
                 {"reasoning": 5, "coding": 6, "debugging": 5, "review": 5,
                  "architecture": 4, "summarization": 6, "long_context": 5, "tool_use": 6}),
            ):
                seeds.append({
                    "display_name": display,
                    "tool_model_id": alias,
                    "cli_model_arg_value": alias,
                    "provider": "anthropic",
                    "tool": tool_id,
                    "validated": False,
                    "source": "built_in_alias",
                    "cost_tier": cost_tier,
                    "latency_tier": latency_tier,
                    "capabilities": caps,
                    "priority": 50,
                })
        else:
            try:
                proc = subprocess.run(
                    [command[0], "models", "--verbose"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if proc.returncode == 0:
                    metas = _parse_opencode_models_verbose(proc.stdout or "")
                    seeds.extend(_opencode_seed(meta) for meta in metas)
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                pass
            if not seeds:
                seeds.append({
                    "display_name": "OpenCode Default",
                    "tool_model_id": None,
                    "cli_model_arg_value": None,
                    "provider": "opencode",
                    "tool": tool_id,
                    "validated": True,
                    "source": "built_in_default",
                })
        sources[tool_id] = {"status": "ok", "models": seeds}
    return sources


def models_refresh(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    sources = discover_models_from_tools(config)
    payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sources": sources,
    }
    MODELS_CACHE.parent.mkdir(parents=True, exist_ok=True)
    MODELS_CACHE.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    summary_lines = [f"Cache: {relative_path(MODELS_CACHE)}"]
    for tool_id, info in sources.items():
        count = len(info.get("models") or [])
        summary_lines.append(f"{tool_id}: {info.get('status')} ({count} models)")
    renderer._section("Models Refresh", summary_lines, "model")


def models_validate(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    lines: list[str] = []
    for model in load_models(config):
        tool_cfg = tool_runtime_config(config, model.tool)
        cli_value = model_cli_name(tool_cfg, model.id, model)
        if not tool_available(config, model):
            lines.append(f"{model.id}: tool unavailable ({model.tool})")
            continue
        if model.cli_model_arg_value_set and model.cli_model_arg_value is None:
            lines.append(f"{model.id}: ok (uses tool default — no --model)")
            continue
        if cli_value is None:
            lines.append(f"{model.id}: unvalidated (no CLI value configured)")
            continue
        lines.append(f"{model.id}: cli_model_arg_value={cli_value} (no paid validation; mark validated=true after a successful run)")
    if not lines:
        lines.append("No models configured.")
    renderer._section("Models Validate", lines, "model")


def models_import_discovered(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    if not MODELS_CACHE.exists():
        renderer.warning("No model cache found. Run /models refresh first.")
        return
    try:
        cache = json.loads(MODELS_CACHE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        renderer.error("Could not parse model cache.")
        return
    existing_ids = {model.id for model in load_models(config)}
    added: list[str] = []
    for tool_id, info in (cache.get("sources") or {}).items():
        for entry in info.get("models") or []:
            display = entry.get("display_name") or humanize_model_id(entry.get("tool_model_id") or tool_id)
            slug = "-".join(re.split(r"\W+", display.lower())).strip("-") or tool_id
            candidate_id = f"discovered-{slug}"
            if candidate_id in existing_ids:
                continue
            caps = entry.get("capabilities") or {
                "reasoning": 7, "coding": 7, "debugging": 7, "review": 7,
                "architecture": 7, "summarization": 7, "long_context": 7, "tool_use": 7,
            }
            caps_source = "discovered" if entry.get("capabilities") else "estimated"
            new_entry = {
                "id": candidate_id,
                "display_name": display,
                "provider": entry.get("provider") or tool_id,
                "tool": tool_id,
                "family": entry.get("family") or "discovered",
                "internal_aliases": [],
                "cli_model_arg_value": entry.get("cli_model_arg_value"),
                "tool_model_id": entry.get("tool_model_id"),
                "enabled": False,
                "validated": bool(entry.get("validated", False)),
                "source": "discovered",
                "capabilities": caps,
                "capabilities_source": caps_source,
                "cost_tier": entry.get("cost_tier") or "medium",
                "latency_tier": entry.get("latency_tier") or "medium",
                "context_window": entry.get("context_window") or 128000,
                "priority": entry.get("priority") or 60,
                "supports_interactive": True,
                "cooldown_scope": "provider",
            }
            config.setdefault("models", []).append(new_entry)
            existing_ids.add(candidate_id)
            added.append(candidate_id)
    if added:
        save_config(config)
        renderer._section("Models Import", [f"Added {len(added)} discovered model(s) (disabled by default):"] + [f"• {item}" for item in added], "model")
    else:
        renderer.info("No new discovered models to import.")



__all__ = [
    "_opencode_capabilities",
    "_opencode_cost_tier",
    "_opencode_latency_tier",
    "_opencode_seed",
    "_parse_opencode_models_verbose",
    "discover_models_from_tools",
    "models_import_discovered",
    "models_refresh",
    "models_validate",
]
