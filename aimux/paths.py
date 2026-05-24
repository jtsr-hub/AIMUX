"""Filesystem layout for an AIMUX install.

The repository ships with a ``.aimux/`` directory next to the package; per-user
state (config, cache, sessions, runs, contexts) all lives under that tree. The
constants below are derived from the package location so they keep working
regardless of where the repo is cloned.

Note: `PROJECT_ROOT`, `RUNS_DIR`, and `LAST_RUN_STATE` are intentionally
*not* defined here — they mutate at runtime via ``set_project_root`` and the
mutation needs to be visible to all the modules that read them. They still
live in :mod:`aimux._monolith` for now and will move to a dedicated state
module once the orchestrator extraction lands.
"""

from __future__ import annotations

from pathlib import Path

# Repository root: ``paths.py`` lives at ``<repo>/aimux/paths.py``.
SCRIPT_DIR = Path(__file__).resolve().parent.parent

AIMUX_HOME = SCRIPT_DIR / ".aimux"
CONFIG_PATH = AIMUX_HOME / "config.yaml"
EXAMPLE_CONFIG_PATH = AIMUX_HOME / "config.example.yaml"
PROMPTS_DIR = AIMUX_HOME / "prompts"
CACHE_DIR = AIMUX_HOME / "cache"
COOLDOWNS_PATH = CACHE_DIR / "cooldowns.json"
SESSION_LOG = AIMUX_HOME / "session.jsonl"
SESSIONS_DIR = AIMUX_HOME / "sessions"
HISTORY_LOG = SESSIONS_DIR / "history.jsonl"
# Phase 4 telemetry: one line per executed step / plan.
STEPS_LOG = SESSIONS_DIR / "steps.jsonl"
PLANS_LOG = SESSIONS_DIR / "plans.jsonl"
INPUT_HISTORY_PATH = SESSIONS_DIR / "input_history"
LAST_RUN_STATE_PATH = SESSIONS_DIR / "last_run.json"
MODELS_CACHE = CACHE_DIR / "models.json"
CONTEXTS_DIR = AIMUX_HOME / "contexts"

__all__ = [
    "SCRIPT_DIR",
    "AIMUX_HOME",
    "CONFIG_PATH",
    "EXAMPLE_CONFIG_PATH",
    "PROMPTS_DIR",
    "CACHE_DIR",
    "COOLDOWNS_PATH",
    "SESSION_LOG",
    "SESSIONS_DIR",
    "HISTORY_LOG",
    "STEPS_LOG",
    "PLANS_LOG",
    "INPUT_HISTORY_PATH",
    "LAST_RUN_STATE_PATH",
    "MODELS_CACHE",
    "CONTEXTS_DIR",
]
