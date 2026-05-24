"""LAST_RUN_STATE persistence: survives restarts so /c can replay."""

from __future__ import annotations

import json
from pathlib import Path

from aimux import _monolith as _mono
from aimux.paths import LAST_RUN_STATE_PATH, SESSIONS_DIR
from aimux.types import Route


def _persist_last_run_state() -> None:
    if _mono.LAST_RUN_STATE is None:
        return
    try:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        LAST_RUN_STATE_PATH.write_text(json.dumps(_mono.LAST_RUN_STATE, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _load_last_run_state() -> None:
    if not LAST_RUN_STATE_PATH.exists():
        return
    try:
        _mono.LAST_RUN_STATE = json.loads(LAST_RUN_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _mono.LAST_RUN_STATE = None


def save_last_run_state(route: Route, run_dir: Path, message: str) -> None:
    _mono.LAST_RUN_STATE = {
        "tool": route.tool,
        "model_id": route.model_id,
        "provider": route.provider,
        "workflow": route.workflow,
        "cwd": str(_mono.PROJECT_ROOT),
        "run_dir": str(run_dir),
        "last_message": message,
        "cli_model_arg_value": route.cli_model_arg_value,
    }
    _persist_last_run_state()



__all__ = [
    "_load_last_run_state",
    "_persist_last_run_state",
    "save_last_run_state",
]
