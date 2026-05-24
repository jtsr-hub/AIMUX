"""Per-project context file: scaffolding, activity log, and auto-overview."""

from __future__ import annotations

from aimux.util.text import truncate

from pathlib import Path

from aimux import _monolith as _mono
from aimux.constants import CONTEXT_ACTIVITY_MARKER, CONTEXT_MAX_ENTRIES
from aimux.cooldowns.manager import utc_now



def context_template(project_path: Path) -> str:
    name = project_path.name or "project"
    return (
        f"# {name}\n\n"
        "## Project Overview\n"
        "<describe this project in 1-3 lines>\n\n"
        "## Goals\n"
        "- \n\n"
        "## Constraints\n"
        "- \n\n"
        f"{CONTEXT_ACTIVITY_MARKER}\n"
    )


def init_project_context(project_path: Path | None = None, analyze: bool = True) -> tuple[Path, bool]:
    """Create the per-project context file if missing.

    Returns ``(path, created)``. If ``analyze`` is True and the context was
    newly created, attempts a non-interactive LLM call to fill in the
    Project Overview. Silent on failure.
    """
    project_path = project_path or _mono.PROJECT_ROOT
    path = _mono.project_context_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path, False
    path.write_text(context_template(project_path), encoding="utf-8")
    if analyze:
        try:
            analysis = analyze_project_for_init()
        except Exception:
            analysis = None
        if analysis:
            text = path.read_text(encoding="utf-8")
            text = text.replace("<describe this project in 1-3 lines>", analysis, 1)
            path.write_text(text, encoding="utf-8")
    return path, True


def analyze_project_for_init(timeout_seconds: int = 120) -> str | None:
    """Non-interactive call to a cheap model to produce a Project Overview.

    Returns ``None`` on failure (missing config, no models, etc.).
    """
    try:
        config = _mono.load_config()
    except (FileNotFoundError, RuntimeError):
        return None
    run_dir = _mono.create_run_dir("init-analysis")
    context = _mono.prepare_context("summarize", run_dir)
    request = _mono.build_routing_request(
        workflow="summarize",
        mode="cheap",
        context=context,
        config=config,
    )
    try:
        decision = _mono.select_routing_decision(config, request)
    except ValueError:
        return None
    prompt = (
        "Analyze this project for a per-project context file. Return ONLY markdown content "
        "for a 'Project Overview' section (5-10 lines, no heading, no preamble). Cover: what "
        "the project does, primary language and framework, key directories/modules, current state.\n\n"
        "Repository context follows:\n\n"
        f"{context.text}"
    )
    result = _mono.run_one_shot_model(config, decision.primary.model, prompt, timeout_seconds=timeout_seconds)
    return truncate(result, 2000) if result else None


def _split_context(text: str) -> tuple[str, list[str]]:
    """Split context.md into ``(header, list_of_entry_blocks)``."""
    if CONTEXT_ACTIVITY_MARKER not in text:
        return text.rstrip() + "\n\n" + CONTEXT_ACTIVITY_MARKER + "\n", []
    head, _, tail = text.partition(CONTEXT_ACTIVITY_MARKER)
    header = head + CONTEXT_ACTIVITY_MARKER + "\n"
    raw = tail.lstrip("\n")
    if not raw.strip():
        return header, []
    blocks: list[str] = []
    current: list[str] = []
    for line in raw.splitlines():
        if line.startswith("### ") and current:
            blocks.append("\n".join(current).rstrip() + "\n")
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current).rstrip() + "\n")
    return header, blocks


def append_context_entry(
    workflow: str,
    tool: str,
    model_id: str,
    prompt: str,
    outcome: str,
    summary: str = "",
    project_path: Path | None = None,
) -> Path:
    project_path = project_path or _mono.PROJECT_ROOT
    path = _mono.project_context_path(project_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(context_template(project_path), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    header, entries = _split_context(text)
    ts = utc_now().astimezone().strftime("%Y-%m-%d %H:%M")
    block = (
        f"### {ts}  {workflow}  {tool}/{model_id}\n"
        f"**Prompt:** {truncate(prompt.strip(), 1000)}\n"
        f"**Outcome:** {outcome}\n"
    )
    if summary:
        block += f"**Summary:** {summary}\n"
    entries.append(block)
    entries = entries[-CONTEXT_MAX_ENTRIES:]
    path.write_text(header + "\n" + "\n".join(entries), encoding="utf-8")
    return path


def read_project_context(project_path: Path | None = None) -> str:
    path = _mono.project_context_path(project_path or _mono.PROJECT_ROOT)
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


__all__ = [
    "CONTEXT_ACTIVITY_MARKER",
    "CONTEXT_MAX_ENTRIES",
    "_split_context",
    "analyze_project_for_init",
    "append_context_entry",
    "context_template",
    "init_project_context",
    "read_project_context",
]
