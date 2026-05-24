"""``/help``, ``/routes``, ``/models``, ``/cooldowns`` and related."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from aimux import _monolith as _mono
from aimux.config import load_config, refinement_config
from aimux.constants import WORKFLOWS
from aimux.cooldowns.manager import CooldownManager
from aimux.models.registry import as_list, load_models
from aimux.models.scoring import workflow_weights
from aimux.rendering.renderer import get_renderer

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def print_help() -> None:
    print(
        """Type any natural-language task; aimux classifies, picks a model, and launches.

  /setup                Open the interactive wizard (Auth · Models · Discover ·
                        Tools · Routing · Diag).  All config done in-app —
                        no manual YAML editing required.
  /init [--analyze]     Scaffold .aimux/contexts/<project>/context.md.
                        Add --analyze for an auto-generated Project Overview
                        (calls a cheap model, takes 30-90s).

  /mode <orchestration>   single | plan-then-execute | critic | consensus | auto
                          single is one model.
                          plan-then-execute: cheap planner → strong executor.
                          critic: executor → critic (JSON) → synthesizer.
                          consensus: N executors in parallel → synthesizer.
                          auto: classify, recommend, ask before running.
  /routing <strategy>     cheap | balanced | strong | auto
                          How the router scores candidate models.
  /model <id|auto>        Force one model this session (or `auto` to clear).
  /refine <mode>          on | off | preview | auto | strict
                          Prompt-refinement layer before launch.
  /yes /no                Toggle auto-approval of /mode=auto recommendations.

  /dry-run <task>       Classify + preview the plan WITHOUT launching.
                        Free — no model calls.
  /c <msg>              Continue last run via the tool's --continue flag.
                        Alias: /continue
  /history              Recent runs.
  /history last         Summary of the most recent run.
  /history transcript   Excerpt of the last transcript (add `open` for path).
  /history context [wf] Context sources that would be loaded for a workflow.

  /help                 This help.
  /exit or /quit        Exit.

Outside the prompt (CLI subcommands):
  aimux                       Interactive prompt.
  aimux "<task>"              Run one task and exit.
  aimux --mode auto "<task>"  Recommender path.
  aimux --yes "<task>"        Auto-approve recommendations (CI / scripts).
  aimux --dry-run "<task>"    Preview only.
  aimux init [--analyze]      Scaffold per-project context.
  aimux setup                 Standalone /setup wizard.
  aimux stats                 Spend + savings dashboard."""
    )


def print_routes() -> None:
    config = load_config()
    print(f"default_mode: {config.get('default_mode', 'balanced')}")
    refine_cfg = refinement_config(config)
    print(f"prompt_refinement: enabled={refine_cfg.get('enabled')}, mode={refine_cfg.get('mode')}, show={refine_cfg.get('show_refined_prompt')}")
    print(f"preferred_provider: {config.get('preferred_provider') or 'none'}")
    print(f"disabled_providers: {', '.join(as_list(config.get('disabled_providers'))) or 'none'}")
    print(f"disabled_tools: {', '.join(as_list(config.get('disabled_tools'))) or 'none'}")
    print("workflows:")
    for workflow in WORKFLOWS:
        weights = workflow_weights(workflow)
        print(f"  {workflow}: weights={', '.join(f'{key}:{value:g}' for key, value in weights.items())}")
    print("models:")
    for model in load_models(config):
        state = "enabled" if model.enabled else "disabled"
        print(
            f"  {model.id}: provider={model.provider}, tool={model.tool}, "
            f"cost={model.cost_tier}, speed={model.speed_tier}, context={model.context_tier}, {state}"
        )


def print_models(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    cooldowns = CooldownManager(config)
    renderer.models(config, load_models(config), cooldowns)


def print_cooldowns(renderer: TerminalRenderer | None = None) -> None:
    config = load_config()
    renderer = renderer or get_renderer(config)
    manager = CooldownManager(config)
    active = manager.list_active()
    renderer.active_cooldowns(active, load_models(config))


def clear_cooldowns(args: str) -> None:
    manager = CooldownManager(load_config())
    key = args.strip() or None
    removed = manager.clear(key)
    if key:
        print(f"Cleared {removed} cooldown(s) for {key}.")
    else:
        print(f"Cleared {removed} cooldown(s).")



__all__ = [
    "clear_cooldowns",
    "print_cooldowns",
    "print_help",
    "print_models",
    "print_routes",
]
