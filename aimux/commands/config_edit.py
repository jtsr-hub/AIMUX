"""Slash commands that mutate ``.aimux/config.yaml`` on disk."""

from __future__ import annotations

from typing import Any

from aimux import _monolith as _mono
from aimux.config import load_config, save_config
from aimux.constants import MODES, REFINEMENT_MODES
from aimux.models.registry import load_models
from aimux.paths import CONFIG_PATH


def update_model_command(args: str) -> None:
    parts = args.split(maxsplit=1)
    if len(parts) != 2:
        print("Usage: /model <model_id> <command>")
        return
    model_id, command = parts
    config = load_config()
    for model in config.get("models", []):
        if isinstance(model, dict) and model.get("id") == model_id:
            model["command"] = command
            save_config(config)
            print(f"Updated {model_id} command in {CONFIG_PATH}")
            return
    print(f"Unknown model: {model_id}. Type /models to list configured models.")


def update_model_override(value: str) -> str | None:
    value = value.strip()
    if value == "auto":
        print("Model override cleared; router will select automatically.")
        return None
    config = load_config()
    if any(model.id == value for model in load_models(config)):
        print(f"Session model override set to {value}")
        return value
    print(f"Unknown model: {value}. Type /models to list configured models.")
    return None


def update_default_mode(mode: str) -> str | None:
    if mode not in MODES:
        print(f"Usage: /mode <{'|'.join(MODES)}>")
        return None
    print(f"Session mode set to {mode}")
    return mode


def set_config_default_mode(mode: str) -> None:
    if mode not in MODES:
        print(f"Usage: /default-mode <{'|'.join(MODES)}>")
        return
    config = load_config()
    config["default_mode"] = mode
    save_config(config)
    print(f"Updated default_mode to {mode} in {CONFIG_PATH}")


def update_refinement_mode(value: str) -> str | None:
    aliases = {"on": "auto", "off": "off", "preview": "preview", "auto": "auto", "strict": "strict"}
    mode = aliases.get(value)
    if not mode:
        print("Usage: /refine <on|off|preview|auto|strict>")
        return None
    print(f"Session prompt refinement set to {mode}")
    return mode


def update_refine_show(value: str) -> None:
    if value not in {"on", "off"}:
        print("Usage: /refine-show <on|off>")
        return
    config = load_config()
    config.setdefault("prompt_refinement", {})["show_refined_prompt"] = value == "on"
    save_config(config)
    print(f"Updated prompt_refinement.show_refined_prompt to {value == 'on'} in {CONFIG_PATH}")


__all__ = [
    "set_config_default_mode",
    "update_default_mode",
    "update_model_command",
    "update_model_override",
    "update_refine_show",
    "update_refinement_mode",
]
