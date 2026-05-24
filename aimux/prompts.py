"""Prompt-template loader and rendering.

The actual ``.md`` templates live in ``.aimux/prompts/`` so users can
override them; this module is only the Python loader that fills in
placeholders for the executor stage.
"""

from __future__ import annotations

from aimux.paths import PROMPTS_DIR
from aimux.types import ContextBundle, Route


def load_prompt_template(workflow: str) -> str:
    path = PROMPTS_DIR / f"{workflow}.md"
    if not path.exists():
        raise FileNotFoundError(f"Missing prompt template: {path}")
    return path.read_text(encoding="utf-8")


def render_prompt(workflow: str, task: str, context: ContextBundle, route: Route) -> str:
    template = load_prompt_template(workflow)
    return template.format(
        task=task,
        context=context.text,
        workflow=workflow,
        tool=route.tool,
        model_hint=route.model_hint,
    )


__all__ = ["load_prompt_template", "render_prompt"]
