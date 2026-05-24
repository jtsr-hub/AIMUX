"""Resolve the ``--model`` flag value for a launched CLI."""

from __future__ import annotations

from typing import Any

from aimux.types import ModelProfile


def model_cli_name(tool_cfg: dict[str, Any], model_id: str, model: ModelProfile | None = None) -> str | None:
    """Return the value to pass to the tool's --model flag, or None to omit it.

    Precedence:
      1. ModelProfile.cli_model_arg_value when explicitly configured (incl. null).
      2. ModelProfile.tool_model_id when set.
      3. tool_cfg.model_aliases mapping for legacy IDs.
      4. The model id itself.
    """
    if model is not None:
        if model.cli_model_arg_value_set:
            return model.cli_model_arg_value if model.cli_model_arg_value else None
        if model.tool_model_id is not None:
            return model.tool_model_id or None
    aliases = tool_cfg.get("model_aliases", {}) or {}
    if model_id in aliases:
        value = aliases[model_id]
        return str(value) if value else None
    return model_id


def append_model_arg(argv: list[str], tool_cfg: dict[str, Any], model_id: str, model: ModelProfile | None = None) -> None:
    model_arg = str(tool_cfg.get("model_arg") or "").strip()
    model_name = model_cli_name(tool_cfg, model_id, model)
    if model_arg and model_name:
        argv.extend([model_arg, model_name])


def resolve_model_for_tool(config: dict[str, Any], model_id: str) -> ModelProfile | None:
    """Look up the loaded ``ModelProfile`` for the given id."""
    from aimux.models.registry import load_models  # noqa: PLC0415

    try:
        for model in load_models(config):
            if model.id == model_id:
                return model
    except (ValueError, OSError):
        return None
    return None


__all__ = ["model_cli_name", "append_model_arg", "resolve_model_for_tool"]
