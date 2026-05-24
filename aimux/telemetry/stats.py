"""``aimux stats``, history dispatcher, last/why/continue commands."""

from __future__ import annotations

import datetime as dt
import json
import shlex
from collections import defaultdict
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.config import load_config
from aimux.constants import WORKFLOWS
from aimux.paths import AIMUX_HOME, HISTORY_LOG, PLANS_LOG, SESSION_LOG, STEPS_LOG
from aimux.rendering.renderer import get_renderer, relative_path
from aimux.util.text import truncate
from aimux.workflow.classifier import classify_task

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def print_transcript(args: str = "", renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    if not HISTORY_LOG.exists() and not SESSION_LOG.exists():
        renderer.info("No runs yet.")
        return
    source = HISTORY_LOG if HISTORY_LOG.exists() else SESSION_LOG
    lines = [line for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        renderer.info("No runs yet.")
        return
    try:
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        renderer.error("Could not parse last run")
        return
    transcript_path = last.get("transcript_path")
    if not transcript_path:
        run_dir = last.get("run_dir")
        transcript_path = f"{run_dir}/transcript.log" if run_dir else None
    if not transcript_path:
        renderer.warning("No transcript path recorded for last run.")
        return
    full_path = (AIMUX_HOME / transcript_path).resolve()
    if not full_path.exists():
        full_path = (_mono.PROJECT_ROOT / transcript_path).resolve()
    if not full_path.exists():
        renderer.warning(f"Transcript file missing: {transcript_path}")
        return
    payload = [f"Transcript: {transcript_path}"]
    if args.strip() == "open":
        payload.append(f"Full path: {full_path}")
    else:
        try:
            excerpt = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            renderer.error(f"Could not read transcript: {exc}")
            return
        tail = excerpt[-4000:]
        payload.append("Last 4000 chars:")
        payload.extend(tail.splitlines()[-30:])
    renderer._section("Transcript", payload, "summary")


def print_history(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    source = HISTORY_LOG if HISTORY_LOG.exists() else SESSION_LOG
    if not source.exists():
        renderer.info("No runs recorded yet.")
        return
    lines = [line for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        renderer.info("No runs recorded yet.")
        return
    recent_n = int(((config.get("session_history") or {}).get("max_recent_runs") or 5))
    recent = lines[-recent_n:]
    out: list[str] = []
    for index, raw in enumerate(reversed(recent), start=1):
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if index > 1:
            out.append("")
        out.append(f"{index}. {record.get('task', '')[:80]}")
        out.append(f"   workflow: {record.get('workflow')}  exit: {record.get('exit_code')}")
        out.append(f"   model: {record.get('display_model_name') or record.get('selected_model')}  tool: {record.get('tool')}")
        out.append(f"   cli: {record.get('cli_model_arg_value') or '(tool default)'}")
        if record.get("transcript_path"):
            out.append(f"   transcript: {record['transcript_path']}")
    renderer._section("Recent Runs", out, "summary")


def print_last(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    if not SESSION_LOG.exists():
        renderer.info("No runs yet.")
        return
    lines = [line for line in SESSION_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        renderer.info("No runs yet.")
        return
    try:
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        renderer.error("Could not parse last run", {"reason": lines[-1]})
        return
    renderer.last_run(last)


def context_sources_for_workflow(workflow: str) -> list[str]:
    return {
        "review": ["git_status", "git_diff", "recent_commits"],
        "debug": ["git_status", "safe_diagnostics"],
        "plan": ["repo_tree_summary", "git_status", "project_metadata"],
        "implement": ["repo_tree_summary", "project_metadata"],
        "architecture": ["README/project_metadata", "repo_tree_summary", ".aimux/architecture.md"],
        "summarize": ["repo_tree_summary", "README/project_metadata", "git_status"],
    }.get(workflow, ["repo_tree_summary", "git_status"])


def print_context_plan(args: str = "", renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    workflow = args.strip() or "review"
    if workflow not in WORKFLOWS:
        workflow = classify_task(args)
    details = [
        "Normal mode shows source names only.",
        "Verbose/debug modes include collected size and truncation after a run.",
    ]
    renderer.context_plan(workflow, context_sources_for_workflow(workflow), details=details)


def _load_plans_jsonl() -> list[dict[str, Any]]:
    """Tail .aimux/sessions/plans.jsonl, skipping corrupt lines."""
    if not PLANS_LOG.exists():
        return []
    out: list[dict[str, Any]] = []
    for raw in PLANS_LOG.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return out


def print_stats(window_days: tuple[int, ...] = (7, 30)) -> None:
    """Aggregate spend + savings across all logged plans.

    Pulls from .aimux/sessions/plans.jsonl. Each line was written by run_plan
    at the end of every run (single, plan-then-execute, critic, consensus).
    """
    config = load_config()
    renderer = get_renderer(config)
    plans = _load_plans_jsonl()
    if not plans:
        renderer.info(f"No plans recorded yet. Run a few tasks, then re-run `aimux stats`. Log: {PLANS_LOG}")
        return

    now = dt.datetime.now(dt.timezone.utc)

    def _ts(entry: dict) -> dt.datetime | None:
        raw = entry.get("ts")
        if not raw:
            return None
        try:
            return dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None

    def _filter_window(days: int) -> list[dict]:
        cutoff = now - dt.timedelta(days=days)
        return [p for p in plans if (t := _ts(p)) and t >= cutoff]

    # Top section: per-window totals
    lines: list[str] = [f"plans logged: {len(plans)}    file: {relative_path(PLANS_LOG)}"]
    for days in window_days:
        window = _filter_window(days)
        if not window:
            lines.append(f"  last {days}d: no runs")
            continue
        total_cost = sum(p.get("total_cost_usd") or 0.0 for p in window)
        total_baseline = sum(p.get("baseline_cost_usd") or 0.0 for p in window if p.get("baseline_cost_known"))
        total_saving = sum(p.get("saving_usd") or 0.0 for p in window if p.get("baseline_cost_known"))
        saving_pct = (total_saving / total_baseline * 100) if total_baseline > 0 else None
        runs_with_known_cost = sum(1 for p in window if p.get("total_cost_known"))
        lines.append(
            f"  last {days}d: {len(window)} run(s), spent ~${total_cost:.4f}"
            + (f"  vs baseline ~${total_baseline:.4f}  ⇒ saving ~${total_saving:.4f} ({saving_pct:+.0f}%)" if saving_pct is not None else "")
            + (f"  ({runs_with_known_cost}/{len(window)} fully priced)" if runs_with_known_cost < len(window) else "")
        )
    renderer._section("Aimux Stats", lines, "summary")

    # Per-mode breakdown
    per_mode: dict[str, dict[str, float | int]] = {}
    for p in plans:
        m = str(p.get("mode") or "?")
        bucket = per_mode.setdefault(m, {"runs": 0, "total_cost": 0.0, "total_baseline": 0.0, "total_saving": 0.0, "latency_ms": 0})
        bucket["runs"] = int(bucket["runs"]) + 1
        bucket["total_cost"] = float(bucket["total_cost"]) + float(p.get("total_cost_usd") or 0.0)
        if p.get("baseline_cost_known"):
            bucket["total_baseline"] = float(bucket["total_baseline"]) + float(p.get("baseline_cost_usd") or 0.0)
            bucket["total_saving"] = float(bucket["total_saving"]) + float(p.get("saving_usd") or 0.0)
        bucket["latency_ms"] = int(bucket["latency_ms"]) + int(p.get("total_latency_ms") or 0)

    mode_lines: list[str] = []
    for mode_name, b in sorted(per_mode.items(), key=lambda kv: -int(kv[1]["runs"])):
        runs = int(b["runs"])
        avg_cost = float(b["total_cost"]) / runs
        avg_lat = float(b["latency_ms"]) / runs / 1000.0
        avg_saving_str = ""
        if b["total_baseline"]:
            avg_saving = float(b["total_saving"]) / runs
            saving_pct = float(b["total_saving"]) / float(b["total_baseline"]) * 100
            avg_saving_str = f"  avg saving ~${avg_saving:.4f} ({saving_pct:+.0f}%)"
        mode_lines.append(
            f"  {mode_name:<22} runs={runs:<3} avg ${avg_cost:.4f}/run  avg {avg_lat:.1f}s/run{avg_saving_str}"
        )
    renderer._section("Per-mode breakdown", mode_lines, "summary")


def history_dispatch(args: str, renderer: TerminalRenderer | None = None) -> None:
    """Single entry point for /history subcommands.

    Forms:
        /history                          → list recent runs
        /history last                     → summary of the most recent run
        /history transcript [open]        → excerpt (or path) of the last transcript
        /history context [workflow]       → context plan that will be loaded for a workflow
    """
    parts = args.strip().split(maxsplit=1)
    sub = parts[0] if parts else ""
    rest = parts[1] if len(parts) > 1 else ""
    if sub == "" or sub == "list":
        print_history(renderer)
    elif sub == "last":
        print_last(renderer)
    elif sub == "transcript":
        print_transcript(rest, renderer)
    elif sub == "context":
        print_context_plan(rest, renderer)
    else:
        renderer = renderer or get_renderer(load_config())
        renderer.warning(
            f"Unknown subcommand: /history {sub}. "
            "Try /history, /history last, /history transcript, /history context [workflow]."
        )


def last_route_data() -> dict[str, Any] | None:
    if not SESSION_LOG.exists():
        return None
    lines = [line for line in SESSION_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        return None
    run_dir = last.get("run_dir")
    if not run_dir:
        return None
    route_path = AIMUX_HOME / run_dir / "route.json"
    if not route_path.exists():
        route_path = _mono.PROJECT_ROOT / run_dir / "route.json"
    if not route_path.exists():
        return None
    try:
        return json.loads(route_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def print_why(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    data = last_route_data()
    if not data:
        renderer.info("No model selection has been recorded yet.")
        return
    renderer.why(data)


def continue_last_run(args: str, renderer: TerminalRenderer | None = None) -> None:
    """Run the underlying tool with its `--continue` flag plus a new message.

    Despite the historical name, this is NOT about attached PTY sessions
    (which were removed). It just continues the previous one-shot run.
    """
    renderer = renderer or get_renderer(load_config())
    message = args.strip()
    if not message:
        print("Usage: /c <message>  (continues the last run via the tool's --continue)")
        return
    from aimux.launchers.continuation import launch_continuation  # noqa: E402
    launch_continuation(message, renderer)



__all__ = [
    "_load_plans_jsonl",
    "context_sources_for_workflow",
    "continue_last_run",
    "history_dispatch",
    "last_route_data",
    "print_context_plan",
    "print_history",
    "print_last",
    "print_stats",
    "print_transcript",
    "print_why",
]
