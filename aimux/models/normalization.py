"""Form → config coercion helpers used by the setup wizard."""

from __future__ import annotations

from typing import Any


def _normalize_model_entry(data: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Coerce raw form data into the model entry shape used in config.yaml."""
    entry: dict[str, Any] = dict(existing or {})
    entry["id"] = (data.get("id") or "").strip()
    entry["display_name"] = (data.get("display_name") or entry["id"]).strip()
    entry["provider"] = (data.get("provider") or "").strip().lower()
    entry["tool"] = (data.get("tool") or "").strip()
    cli_arg = (data.get("cli_model_arg_value") or "").strip()
    if cli_arg:
        entry["cli_model_arg_value"] = cli_arg
    tool_mid = (data.get("tool_model_id") or "").strip()
    if tool_mid:
        entry["tool_model_id"] = tool_mid
    entry["enabled"] = bool(data.get("enabled", entry.get("enabled", True)))
    entry["cost_tier"] = data.get("cost_tier") or entry.get("cost_tier") or "medium"
    entry["latency_tier"] = data.get("latency_tier") or entry.get("latency_tier") or "medium"
    try:
        entry["priority"] = int(data.get("priority") or entry.get("priority") or 50)
    except (TypeError, ValueError):
        entry["priority"] = 50
    cw_raw = data.get("context_window") or entry.get("context_window") or ""
    try:
        if cw_raw not in ("", None):
            entry["context_window"] = int(cw_raw)
    except (TypeError, ValueError):
        pass
    entry["cooldown_scope"] = data.get("cooldown_scope") or entry.get("cooldown_scope") or "provider"
    entry["supports_interactive"] = bool(data.get("supports_interactive", entry.get("supports_interactive", True)))
    caps_raw = data.get("capabilities_raw")
    if caps_raw is not None:
        caps: dict[str, int] = {}
        for chunk in caps_raw.replace("\n", ",").split(","):
            chunk = chunk.strip()
            if not chunk or ":" not in chunk:
                continue
            name, _, score = chunk.partition(":")
            try:
                caps[name.strip()] = max(1, min(10, int(score.strip())))
            except ValueError:
                continue
        if caps:
            entry["capabilities"] = caps
    return entry


def _capabilities_to_text(caps: dict[str, Any] | None) -> str:
    if not caps:
        return ""
    return ", ".join(f"{k}:{v}" for k, v in caps.items())


def _normalize_tool_entry(data: dict[str, Any], existing: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Coerce form data into (tool_id, tool_entry)."""
    entry: dict[str, Any] = dict(existing or {})
    tool_id = (data.get("id") or "").strip()
    entry["command"] = (data.get("command") or "").strip()
    oneshot = (data.get("oneshot_command") or "").strip()
    if oneshot:
        entry["oneshot_command"] = oneshot
    elif "oneshot_command" in entry and not data.get("oneshot_command"):
        del entry["oneshot_command"]
    entry["enabled"] = bool(data.get("enabled", entry.get("enabled", True)))
    entry["prompt_mode"] = data.get("prompt_mode") or entry.get("prompt_mode") or "auto"
    model_arg = (data.get("model_arg") or "").strip()
    if model_arg:
        entry["model_arg"] = model_arg
    entry["supports_prompt_arg"] = bool(data.get("supports_prompt_arg", entry.get("supports_prompt_arg", True)))
    cont_arg = (data.get("continue_arg") or "").strip()
    if cont_arg:
        entry["continue_arg"] = cont_arg
    entry["supports_continue"] = bool(data.get("supports_continue", entry.get("supports_continue", True)))
    try:
        pdms = int(data.get("paste_delay_ms") or entry.get("paste_delay_ms") or 500)
    except (TypeError, ValueError):
        pdms = 500
    entry["paste_delay_ms"] = max(0, pdms)
    entry["submit_after_paste"] = bool(data.get("submit_after_paste", entry.get("submit_after_paste", True)))
    return tool_id, entry


__all__ = ["_normalize_model_entry", "_capabilities_to_text", "_normalize_tool_entry"]
