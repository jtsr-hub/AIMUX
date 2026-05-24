"""Environment + runtime health checks.

Used in two places:

- ``aimux doctor`` (CLI subcommand wired up in Fase B) prints a one-line
  ✓/✗ per check with a concrete hint.
- ``aimux doctor --recent-failures`` walks the last N run directories and
  surfaces parse/exec failures so users can correlate a regression to an
  upstream CLI update without having to grep JSON by hand.
"""

from __future__ import annotations

import fnmatch
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from aimux.paths import (
    AIMUX_HOME,
    CONFIG_PATH,
    EXAMPLE_CONFIG_PATH,
    PROMPTS_DIR,
    SCRIPT_DIR,
)


@dataclass
class Check:
    name: str
    status: str           # "ok" | "warn" | "fail" | "skip"
    detail: str = ""
    hint: str = ""


# ─── Version pin parsing ──────────────────────────────────────────────────

_FIXTURE_PATH = SCRIPT_DIR / "tests" / "fixtures" / "cli_versions.txt"


def _load_version_pins(path: Path | None = None) -> dict[str, str]:
    target = path or _FIXTURE_PATH
    if not target.exists():
        return {}
    pins: dict[str, str] = {}
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        pins[key.strip()] = value.strip()
    return pins


def _detect_cli_version(executable: str) -> str | None:
    if shutil.which(executable) is None:
        return None
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    raw = (proc.stdout or proc.stderr or "").strip().splitlines()
    if not raw:
        return None
    return raw[0].split(" ", 1)[0].strip() or None


def _version_check(name: str, pin: str | None) -> Check:
    if pin is None:
        return Check(name=f"{name} version", status="skip", detail="no pin recorded")
    version = _detect_cli_version(name)
    if version is None:
        return Check(
            name=f"{name} version",
            status="warn",
            detail=f"{name} not installed",
            hint=f"Install {name} CLI and authenticate — see project README.",
        )
    if fnmatch.fnmatch(version, pin):
        return Check(name=f"{name} version", status="ok", detail=f"{version} (pin {pin})")
    return Check(
        name=f"{name} version",
        status="warn",
        detail=f"{version} outside pin {pin}",
        hint=(
            f"AIMUX is tested against {name} {pin}. If you hit parsing issues, "
            f"please open an issue and include this version line."
        ),
    )


# ─── Environment checks ──────────────────────────────────────────────────


def _python_check() -> Check:
    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 10):
        return Check(name="Python", status="ok", detail=f"{major}.{minor}.{sys.version_info.micro}")
    return Check(
        name="Python",
        status="fail",
        detail=f"{major}.{minor} (need >= 3.10)",
        hint="Install Python 3.10 or newer and re-create the venv.",
    )


def _config_check() -> Check:
    if CONFIG_PATH.exists():
        return Check(name="Config file", status="ok", detail=str(CONFIG_PATH))
    if EXAMPLE_CONFIG_PATH.exists():
        return Check(
            name="Config file",
            status="warn",
            detail="missing; example present",
            hint="Run `aimux` once to bootstrap `.aimux/config.yaml` from the example.",
        )
    return Check(
        name="Config file",
        status="fail",
        detail="missing and no example shipped",
        hint="This shouldn't happen — re-clone the repo or restore .aimux/config.example.yaml.",
    )


def _prompts_check() -> Check:
    required = {"plan.md", "implement.md", "review.md", "debug.md", "architecture.md", "summarize.md", "refiner.md"}
    if not PROMPTS_DIR.exists():
        return Check(
            name="Prompt templates",
            status="fail",
            detail="`.aimux/prompts/` missing",
            hint="Restore the directory from the repo or `git checkout .aimux/prompts/`.",
        )
    have = {p.name for p in PROMPTS_DIR.iterdir() if p.is_file()}
    missing = required - have
    if missing:
        return Check(
            name="Prompt templates",
            status="warn",
            detail=f"missing: {', '.join(sorted(missing))}",
            hint="Copy the missing template(s) from the repo.",
        )
    return Check(name="Prompt templates", status="ok", detail=f"{len(required)} present")


def _aimux_home_check() -> Check:
    if not AIMUX_HOME.exists():
        return Check(
            name=".aimux/ layout",
            status="warn",
            detail="not present yet",
            hint="Run `aimux` once to create the layout.",
        )
    return Check(name=".aimux/ layout", status="ok", detail=str(AIMUX_HOME))


# ─── Public surface ──────────────────────────────────────────────────────


def run_environment_checks(version_pin_path: Path | None = None) -> list[Check]:
    """Run all environment checks. Each returns one ``Check`` row.

    The CLI prints them with ✓/✗ glyphs and a hint per row.
    """
    pins = _load_version_pins(version_pin_path)
    return [
        _python_check(),
        _config_check(),
        _prompts_check(),
        _aimux_home_check(),
        _version_check("claude", pins.get("claude")),
        _version_check("opencode", pins.get("opencode")),
    ]


# ─── Recent failures ─────────────────────────────────────────────────────


def collect_recent_failures(limit: int = 10, runs_dir: Path | None = None) -> list[dict[str, Any]]:
    """Walk the last ``.aimux/runs/<project>/<ts>-<workflow>/`` dirs and
    return up to ``limit`` failures (parse-level or exec-level) most recent first.

    Failure sources, in priority order:
      1. ``routing_attempts.json`` rows with non-zero ``failure_type``.
      2. ``run.json`` / ``handoff-*.json`` schema_warnings (parser drift).
      3. ``output.log`` non-zero exit codes captured in ``route.json``.
    """
    if runs_dir is None:
        # Walk all project subdirs under <home>/.aimux/runs/.
        from aimux import _monolith as _mono  # noqa: PLC0415
        base = AIMUX_HOME / "runs"
    else:
        base = runs_dir
    if not base.exists():
        return []

    run_dirs: list[Path] = []
    for project_dir in base.iterdir():
        if not project_dir.is_dir():
            continue
        run_dirs.extend(p for p in project_dir.iterdir() if p.is_dir())
    # Most recent first by directory name (which embeds the timestamp).
    run_dirs.sort(key=lambda p: p.name, reverse=True)

    failures: list[dict[str, Any]] = []
    for run_dir in run_dirs:
        if len(failures) >= limit:
            break
        try:
            failures.extend(_failures_from_run(run_dir))
        except OSError:
            continue
    return failures[:limit]


def _failures_from_run(run_dir: Path) -> Iterable[dict[str, Any]]:
    yielded = False
    attempts_path = run_dir / "routing_attempts.json"
    if attempts_path.exists():
        try:
            attempts = json.loads(attempts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            attempts = []
        for attempt in attempts:
            failure_type = attempt.get("failure_type")
            if failure_type and failure_type not in {"None", "null", ""}:
                yielded = True
                yield {
                    "run_id": run_dir.name,
                    "source": "routing_attempts.json",
                    "cause": failure_type,
                    "model": attempt.get("model_id"),
                    "provider": attempt.get("provider"),
                    "excerpt": attempt.get("failure_message_excerpt", "")[:200],
                }
    run_json = run_dir / "run.json"
    if run_json.exists():
        try:
            data = json.loads(run_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        handoff = data.get("handoff") or {}
        warnings = handoff.get("schema_warnings") or []
        for warning in warnings:
            yielded = True
            yield {
                "run_id": run_dir.name,
                "source": "handoff.schema_warnings",
                "cause": "parser_drift",
                "model": handoff.get("model_id"),
                "provider": handoff.get("provider"),
                "excerpt": str(warning)[:200],
            }
    # Even with no per-attempt failure, a non-zero exit recorded at the
    # handoff level still counts as something to surface.
    handoff_files = list(run_dir.glob("handoff-*.json"))
    for handoff_path in handoff_files:
        try:
            handoff_data = json.loads(handoff_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        exit_code = handoff_data.get("exit_code")
        if isinstance(exit_code, int) and exit_code != 0 and not yielded:
            yield {
                "run_id": run_dir.name,
                "source": handoff_path.name,
                "cause": f"exit_code={exit_code}",
                "model": handoff_data.get("model_id"),
                "provider": handoff_data.get("provider"),
                "excerpt": handoff_data.get("argv_redacted", "")[:200],
            }


__all__ = [
    "Check",
    "collect_recent_failures",
    "run_environment_checks",
]
