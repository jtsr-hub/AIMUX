"""Keyword-rule workflow classifier (review/debug/plan/implement/architecture/summarize)."""

from __future__ import annotations


def classify_task(task: str) -> str:
    text = task.lower()
    words = [word.strip(".,:;!?()[]{}\"'") for word in text.split()]
    rules: list[tuple[str, tuple[str, ...]]] = [
        ("review", ("review", "diff", "latest changes", "security", "risk", "revisar", "revise")),
        ("debug", ("fix", "debug", "failing", "failure", "error", "bug", "broken", "crash", "test", "tests", "lint", "typecheck")),
        (
            "architecture",
            ("architecture", "architect", "design", "deep", "think", "scalability", "database", "db schema"),
        ),
        (
            "implement",
            (
                "implement",
                "build",
                "code",
                "create",
                "add feature",
                "add",
                "write",
                "make",
                "improve",
                "better",
                "change",
                "update",
                "modify",
                "edit",
                "rename",
                "move",
                "remove",
                "delete",
                "center",
                "align",
                "style",
                "restyle",
                "redesign",
                "adjust",
                "tweak",
                "refine",
                "do the change",
                "implement it",
                "alteracao",
                "alteração",
                "faz",
                "faca",
                "faça",
            ),
        ),
        ("summarize", ("summarize", "summary", "explain", "overview", "repo state")),
    ]
    for workflow, needles in rules:
        if any(needle in text for needle in needles):
            return workflow

    # Short imperative requests in a codebase are usually asking for a change,
    # even without explicit verbs like "implement" or "add".
    if words and words[0] in {
        "center",
        "align",
        "style",
        "rename",
        "move",
        "remove",
        "delete",
        "update",
        "adjust",
        "tweak",
        "refine",
    }:
        return "implement"
    return "plan"


__all__ = ["classify_task"]
