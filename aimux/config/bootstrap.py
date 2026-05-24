"""Bootstrap helpers: directory layout, optional-dep guards, first-run copy."""

from __future__ import annotations

import shutil
import sys

from aimux.paths import (
    AIMUX_HOME,
    CACHE_DIR,
    CONFIG_PATH,
    EXAMPLE_CONFIG_PATH,
    PROMPTS_DIR,
    SESSIONS_DIR,
)

try:
    import yaml  # noqa: F401
    _HAVE_YAML = True
except ImportError:  # pragma: no cover
    _HAVE_YAML = False


def ensure_project_layout() -> None:
    """Create the on-disk layout AIMUX expects on first run."""
    # `RUNS_DIR` is mutable (rebound by `set_project_root`) so we read it
    # dynamically rather than caching the value from import time.
    from aimux import _monolith  # noqa: PLC0415

    AIMUX_HOME.mkdir(exist_ok=True)
    PROMPTS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    _monolith.RUNS_DIR.mkdir(parents=True, exist_ok=True)


def require_yaml() -> None:
    if not _HAVE_YAML:
        print(
            "Missing dependency: PyYAML. Install with: pip install -r requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(2)


def bootstrap_config_from_example() -> bool:
    """Copy the shipped example to config.yaml on first run.

    Returns True if a fresh copy was made.
    """
    if CONFIG_PATH.exists():
        return False
    if not EXAMPLE_CONFIG_PATH.exists():
        return False
    AIMUX_HOME.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXAMPLE_CONFIG_PATH, CONFIG_PATH)
    return True


__all__ = [
    "ensure_project_layout",
    "require_yaml",
    "bootstrap_config_from_example",
]
