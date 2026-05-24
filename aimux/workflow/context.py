"""Per-workflow context gathering: git, repo tree, project metadata, diagnostics."""

from __future__ import annotations

from aimux.util.text import truncate, section

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.constants import MAX_COMMAND_OUTPUT_CHARS, MAX_CONTEXT_CHARS, TREE_MAX_ENTRIES
from aimux.paths import AIMUX_HOME, PROMPTS_DIR
from aimux.types import ContextBundle

if TYPE_CHECKING:  # pragma: no cover
    from aimux._monolith import TerminalRenderer


SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".aimux",
    "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
    ".venv", "venv", "env", ".env", "virtualenv",
    "dist", "build", "target", "out", ".next", ".nuxt", ".turbo", ".cache", ".parcel-cache",
    ".gradle", ".idea", ".vscode", ".vs",
    "bower_components", "vendor", "Pods", "DerivedData",
    ".terraform",
})

REPO_TREE_MAX_DEPTH = 4

SENSITIVE_NAME_TERMS = ("token", "secret", "credential", "credentials", ".env", "oauth", "key", "password")




def run_command(command: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            command,
            cwd=_mono.PROJECT_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=False,
        )
        output = proc.stdout or ""
        return proc.returncode, truncate(output, MAX_COMMAND_OUTPUT_CHARS)
    except FileNotFoundError:
        return 127, f"Command not found: {command[0]}\n"
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        return 124, truncate(output + f"\nCommand timed out after {timeout}s.\n", MAX_COMMAND_OUTPUT_CHARS)


def _name_is_sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(term in lowered for term in SENSITIVE_NAME_TERMS)


def path_is_safe_for_context(path: Path) -> bool:
    parts = set(path.parts)
    if parts & SKIP_DIRS:
        return False
    lowered = path.name.lower()
    return not any(term in lowered for term in SENSITIVE_NAME_TERMS)


def repo_tree_summary() -> str:
    entries: list[str] = []
    root = str(_mono.PROJECT_ROOT)
    root_depth = root.count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        depth = dirpath.count(os.sep) - root_depth
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not _name_is_sensitive(d))
        if depth >= REPO_TREE_MAX_DEPTH:
            dirnames[:] = []
        if dirpath != root:
            rel_dir = os.path.relpath(dirpath, root)
            entries.append(f"{rel_dir}/")
            if len(entries) >= TREE_MAX_ENTRIES:
                entries.append(f"[truncated: showing first {TREE_MAX_ENTRIES} entries]")
                return "\n".join(entries)
        for name in sorted(filenames):
            if _name_is_sensitive(name):
                continue
            rel_file = os.path.relpath(os.path.join(dirpath, name), root)
            entries.append(rel_file)
            if len(entries) >= TREE_MAX_ENTRIES:
                entries.append(f"[truncated: showing first {TREE_MAX_ENTRIES} entries]")
                return "\n".join(entries)
    return "\n".join(entries) if entries else "No project files found."


def read_small_file(path: Path, max_chars: int = 12_000) -> str:
    if not path.exists() or not path.is_file() or not path_is_safe_for_context(path):
        return ""
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"Could not read {path.name}: {exc}"
    return truncate(data, max_chars)


def first_existing(names: list[str]) -> list[Path]:
    return [_mono.PROJECT_ROOT / name for name in names if (_mono.PROJECT_ROOT / name).exists()]


def git_context() -> tuple[str, str, str]:
    status_code, status = run_command(["git", "status", "--short"], timeout=15)
    diff_code, diff = run_command(["git", "diff", "--stat"], timeout=15)
    commits_code, commits = run_command(["git", "log", "--oneline", "-5"], timeout=15)
    if status_code != 0:
        status = status.strip() or "Not a git repository or git status unavailable."
    if diff_code != 0:
        diff = diff.strip() or "Git diff unavailable."
    if commits_code != 0:
        commits = commits.strip() or "Recent commits unavailable."
    return status, diff, commits


def full_git_diff() -> str:
    unstaged_code, unstaged = run_command(["git", "diff"], timeout=30)
    staged_code, staged = run_command(["git", "diff", "--cached"], timeout=30)
    chunks: list[str] = []
    if unstaged_code == 0:
        chunks.append(section("Unstaged Diff", unstaged.strip() or "No unstaged diff."))
    else:
        chunks.append(section("Unstaged Diff", unstaged.strip() or "Git diff unavailable."))
    if staged_code == 0:
        chunks.append(section("Staged Diff", staged.strip() or "No staged diff."))
    else:
        chunks.append(section("Staged Diff", staged.strip() or "Staged git diff unavailable."))
    return "\n".join(chunks).strip()


def read_project_metadata() -> str:
    names = [
        "README.md",
        "README.rst",
        "package.json",
        "pyproject.toml",
        "requirements.txt",
        "Cargo.toml",
        "go.mod",
    ]
    chunks: list[str] = []
    for path in first_existing(names):
        body = read_small_file(path)
        if body:
            chunks.append(section(str(path.relative_to(_mono.PROJECT_ROOT)), body))
    return "\n".join(chunks).strip()


def read_architecture_notes() -> str:
    candidates = [_mono.PROJECT_ROOT / ".aimux" / "architecture.md", AIMUX_HOME / "architecture.md"]
    for path in candidates:
        if not path.exists() or not path.is_file():
            continue
        try:
            return truncate(path.read_text(encoding="utf-8", errors="replace"), 12_000)
        except OSError as exc:
            return f"Could not read {path}: {exc}"
    return ""


def has_package_script(script: str) -> bool:
    package_json = _mono.PROJECT_ROOT / "package.json"
    if not package_json.exists():
        return False
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return script in data.get("scripts", {})


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def run_diagnostics(run_dir: Path, renderer: "TerminalRenderer | None" = None) -> str:
    commands: list[list[str]] = []
    if (_mono.PROJECT_ROOT / "package.json").exists() and command_exists("npm"):
        if has_package_script("test"):
            commands.append(["npm", "test"])
        if has_package_script("lint"):
            commands.append(["npm", "run", "lint"])
        if has_package_script("typecheck"):
            commands.append(["npm", "run", "typecheck"])
    if (_mono.PROJECT_ROOT / "pyproject.toml").exists() and command_exists("pytest"):
        commands.append(["pytest"])

    if not commands:
        diagnostics = "No safe diagnostics detected. Checked package.json scripts and pyproject.toml/pytest.\n"
        (run_dir / "diagnostics.log").write_text(diagnostics, encoding="utf-8")
        return diagnostics

    chunks: list[str] = []
    for command in commands:
        rendered = shlex.join(command)
        if renderer and renderer.verbose:
            renderer.info(f"Running safe diagnostic: {rendered}")
        code, output = run_command(command, timeout=180)
        chunks.append(f"$ {rendered}\nExit code: {code}\n\n{output.strip()}\n")
    diagnostics = "\n".join(chunks)
    (run_dir / "diagnostics.log").write_text(diagnostics, encoding="utf-8")
    return diagnostics


def prepare_context(workflow: str, run_dir: Path, renderer: "TerminalRenderer | None" = None) -> ContextBundle:
    labels: list[str] = []
    chunks: list[str] = []
    diagnostics = ""

    if workflow == "review":
        status, _diff_stat, commits = git_context()
        diff = full_git_diff()
        labels.extend(["git status", "git diff", "recent commits"])
        chunks.extend([section("Git Status", status), section("Git Diff", diff), section("Recent Commits", commits)])
    elif workflow == "debug":
        status, _diff_stat, _commits = git_context()
        diagnostics = run_diagnostics(run_dir, renderer=renderer)
        labels.extend(["git status", "safe diagnostics"])
        chunks.extend([section("Git Status", status), section("Diagnostics", diagnostics)])
    elif workflow == "plan":
        status, _diff_stat, _commits = git_context()
        metadata = read_project_metadata()
        labels.extend(["repo tree summary", "git status"])
        if metadata:
            labels.append("project metadata")
        chunks.extend([section("Repo Tree", repo_tree_summary()), section("Git Status", status), section("Project Metadata", metadata)])
    elif workflow == "implement":
        labels.append("repo tree summary")
        chunks.append(section("Repo Tree", repo_tree_summary()))
        metadata = read_project_metadata()
        if metadata:
            labels.append("project metadata")
            chunks.append(section("Project Metadata", metadata))
        chunks.append(
            section(
                "Implementation Context Note",
                "Relevant files were not obvious from the task. Ask the user which files/modules matter before making broad changes, unless the target is clear after exploration.",
            )
        )
    elif workflow == "architecture":
        metadata = read_project_metadata()
        labels.extend(["README/project metadata", "repo tree summary"])
        chunks.extend([section("Project Metadata", metadata), section("Repo Tree", repo_tree_summary())])
        arch = read_architecture_notes()
        if arch:
            labels.append(".aimux/architecture.md")
            chunks.append(section("Architecture Notes", arch))
    elif workflow == "summarize":
        status, _diff_stat, _commits = git_context()
        metadata = read_project_metadata()
        labels.extend(["repo tree summary", "README/project metadata", "git status"])
        chunks.extend([section("Repo Tree", repo_tree_summary()), section("Project Metadata", metadata), section("Git Status", status)])

    project_context = _mono.read_project_context()
    if project_context.strip():
        labels.append("project context")
        chunks.insert(0, section("Project Context (.aimux/contexts)", project_context))

    text = "\n".join(chunks).strip() or "No context collected."
    truncated = len(text) > MAX_CONTEXT_CHARS
    return ContextBundle(labels=labels or ["none"], text=truncate(text, MAX_CONTEXT_CHARS), diagnostics=diagnostics, truncated=truncated)


__all__ = [
    "SKIP_DIRS",
    "REPO_TREE_MAX_DEPTH",
    "SENSITIVE_NAME_TERMS",
    "_name_is_sensitive",
    "command_exists",
    "first_existing",
    "full_git_diff",
    "git_context",
    "has_package_script",
    "path_is_safe_for_context",
    "prepare_context",
    "read_architecture_notes",
    "read_project_metadata",
    "read_small_file",
    "repo_tree_summary",
    "run_command",
    "run_diagnostics",
]
