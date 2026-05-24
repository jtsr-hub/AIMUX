"""Model doctor + picker UIs."""

from __future__ import annotations

import os
import select
import sys
import termios
import tty
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config, save_config
from aimux.config.tools import tool_runtime_config
from aimux.models.cli_name import model_cli_name
from aimux.models.registry import humanize_model_id, load_models
from aimux.models.scoring import tool_available
from aimux.paths import CONFIG_PATH
from aimux.rendering.renderer import get_renderer

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer
    from aimux.types import ModelProfile


def _picker_read_key() -> str:
    ch = sys.stdin.read(1)
    if ch == "\x1b":
        r, _, _ = select.select([sys.stdin], [], [], 0.05)
        if r:
            seq = sys.stdin.read(1)
            if seq == "[":
                code = sys.stdin.read(1)
                return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(code, "other")
        return "esc"
    if ch in ("\r", "\n"):
        return "enter"
    if ch == " ":
        return "space"
    if ch in ("q", "Q"):
        return "q"
    return ch


def _picker_render(models: list[ModelProfile], states: list[bool], cursor: int, dirty: bool) -> None:
    sys.stdout.write("\x1b[2J\x1b[H")
    header = "aimux models picker  —  ↑↓ navigate · space toggle · enter save · q cancel"
    if dirty:
        header += "   [unsaved changes]"
    sys.stdout.write(header + "\n\n")
    rows: list[tuple[str, str, str, str]] = []
    for model in models:
        cost_lat = f"{model.cost_tier}/{model.latency_tier}"
        rows.append((model.id, model.provider, model.tool, f"{cost_lat}  pri {model.priority}"))
    w_id = max((len(r[0]) for r in rows), default=20)
    w_prov = max((len(r[1]) for r in rows), default=10)
    w_tool = max((len(r[2]) for r in rows), default=12)
    for i, (model, state, row) in enumerate(zip(models, states, rows)):
        marker = ">" if i == cursor else " "
        check = "[x]" if state else "[ ]"
        line = f"{marker} {check}  {row[0]:<{w_id}}  {row[1]:<{w_prov}}  {row[2]:<{w_tool}}  {row[3]}"
        sys.stdout.write(line + "\n")
    sys.stdout.write("\n")
    sys.stdout.flush()


def models_picker(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    models = load_models(config)
    if not models:
        renderer.warning("No models configured. Run /models refresh + /models import-discovered first.")
        return
    if not sys.stdin.isatty():
        renderer.warning("Picker requires an interactive terminal.")
        return
    states = [bool(m.enabled) for m in models]
    cursor = 0
    initial = list(states)

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while True:
            dirty = states != initial
            _picker_render(models, states, cursor, dirty)
            key = _picker_read_key()
            if key == "up":
                cursor = (cursor - 1) % len(models)
            elif key == "down":
                cursor = (cursor + 1) % len(models)
            elif key == "space":
                states[cursor] = not states[cursor]
            elif key == "enter":
                break
            elif key in ("q", "esc"):
                states = initial
                break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\x1b[2J\x1b[H")
        sys.stdout.flush()

    if states == initial:
        renderer.info("No changes.")
        return
    # Persist back to config.yaml using model ids as the join key
    state_by_id = {m.id: s for m, s in zip(models, states)}
    cfg_models = config.get("models") or []
    changed: list[str] = []
    for entry in cfg_models:
        mid = entry.get("id")
        if mid in state_by_id and bool(entry.get("enabled", True)) != state_by_id[mid]:
            entry["enabled"] = state_by_id[mid]
            changed.append(f"{mid} → {'enabled' if state_by_id[mid] else 'disabled'}")
    save_config(config)
    renderer.info(f"Saved {len(changed)} changes to {CONFIG_PATH}")
    for line in changed:
        renderer.info(f"  {line}")







def models_doctor(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    lines: list[str] = []
    for index, model in enumerate(load_models(config)):
        if index:
            lines.append("")
        tool_cfg = tool_runtime_config(config, model.tool)
        cli_value = model_cli_name(tool_cfg, model.id, model)
        if model.cli_model_arg_value_set:
            cli_source = "config:cli_model_arg_value"
        elif model.tool_model_id:
            cli_source = "config:tool_model_id"
        elif model.id in (tool_cfg.get("model_aliases") or {}):
            cli_source = "tool_alias"
        else:
            cli_source = "model_id (passed as-is)"
        status_bits = []
        if not model.enabled:
            status_bits.append("disabled")
        if not tool_available(config, model):
            status_bits.append("tool missing")
        if model.validated:
            status_bits.append("validated")
        else:
            status_bits.append("unvalidated")
        status = ", ".join(status_bits) if status_bits else "available"
        lines.append(f"Internal id: {model.id}")
        lines.append(f"Display: {model.display_name or '(none — using internal id)'}")
        lines.append(f"Provider: {model.provider}")
        lines.append(f"Tool: {model.tool}")
        if cli_value is None:
            lines.append("CLI value: (omitted — tool will use its default)")
        else:
            lines.append(f"CLI value: {cli_value}")
        lines.append(f"CLI source: {cli_source}")
        lines.append(f"Source: {model.source}")
        lines.append(f"Status: {status}")
        if not model.enabled:
            lines.append("Fix: enable in config or remove from models list")
        elif not tool_available(config, model):
            lines.append(f"Fix: install the {model.tool} CLI or update tool_commands")
        elif not model.cli_model_arg_value_set and model.id not in (tool_cfg.get("model_aliases") or {}) and model.tool_model_id is None:
            if model.provider == "anthropic":
                lines.append("Fix: set cli_model_arg_value to a known alias such as sonnet, opus, or haiku")
            else:
                lines.append("Fix: set cli_model_arg_value to a valid tool model id, or use the tool's default by setting it to null")
    renderer._section("Model Doctor", lines, "model")




__all__ = [
    "_picker_read_key",
    "_picker_render",
    "models_doctor",
    "models_picker",
]
