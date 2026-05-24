"""TerminalRenderer — high-level lifecycle output for an AIMUX run.

Other modules give it a stream of events (``workflow_detected``,
``model_selected``, ``error``, ...) and the renderer handles all the
ANSI/Rich/plain rendering decisions.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import shutil
import sys
import textwrap
from pathlib import Path
from typing import Any

from aimux import _monolith as _mono
from aimux.config import cooldown_config, refinement_config, routing_config
from aimux.config.tools import tool_runtime_config
from aimux.constants import (
    COST_PENALTIES,
    LATENCY_PENALTY,
    MODES,
    ORCHESTRATION_DEFAULT,
    ORCHESTRATION_MODES,
    REFINEMENT_MODES,
)
from aimux.cooldowns.manager import CooldownManager, parse_iso_datetime, utc_now
from aimux.models.registry import as_list, humanize_model_id, load_models
from aimux.models.scoring import effective_mode, score_model, task_profile, tool_available
from aimux.paths import AIMUX_HOME, SCRIPT_DIR
from aimux.rendering.style import (
    ANSI_STYLES,
    COLOR_THEMES,
    RICH_STYLES,
    SECTION_STYLES,
    STATUS_SYMBOLS,
    TOOL_DISPLAY,
    UI_STYLES,
    ui_config,
)
from aimux.types import (
    ContextBundle,
    CooldownRecord,
    FailureInfo,
    FailureType,
    ModelProfile,
    RefinementResult,
    Route,
    RoutingDecision,
    RoutingRequest,
    ScoredModel,
)

try:
    from rich import box
    from rich.console import Console
    from rich.panel import Panel
    from rich.text import Text
except ImportError:  # pragma: no cover
    box = None
    Console = None
    Panel = None
    Text = None


def display_label(value: str) -> str:
    return str(value).strip().replace(" ", "_") or "unknown"


def display_tool(tool: str) -> str:
    return TOOL_DISPLAY.get(tool, tool)


def relative_path(path: Path | str | None) -> str:
    if path is None:
        return ""
    path_obj = Path(path)
    for base in (_mono.PROJECT_ROOT, AIMUX_HOME, SCRIPT_DIR):
        try:
            return str(path_obj.relative_to(base))
        except ValueError:
            continue
    return str(path_obj)


def redact_command(command: list[str] | str) -> str:
    parts = shlex.split(command) if isinstance(command, str) else list(command)
    redacted: list[str] = []
    sensitive_markers = ("token", "secret", "key", "password", "credential")
    skip_next = False
    for index, part in enumerate(parts):
        lowered = part.lower()
        if skip_next:
            redacted.append("[redacted]")
            skip_next = False
            continue
        if any(marker in lowered for marker in sensitive_markers):
            if "=" in part:
                redacted.append(part.split("=", 1)[0] + "=[redacted]")
            else:
                redacted.append(part)
                if index + 1 < len(parts):
                    skip_next = True
            continue
        redacted.append(part)
    return shlex.join(redacted)


class TerminalRenderer:
    def __init__(self, config: dict[str, Any] | None = None, file: Any | None = None, width: int | None = None) -> None:
        self.config = ui_config(config)
        self.file = file or sys.stdout
        self.style = str(self.config.get("style", "normal"))
        self.width = int(width or self.config.get("terminal_width") or shutil.get_terminal_size((100, 20)).columns)
        self.theme = str(self.config.get("color_theme", "default"))
        self.color_enabled = self._color_enabled()
        use_rich = bool(self.config.get("use_rich", True)) and Console is not None and Panel is not None and Text is not None
        self.rich_console = None
        if use_rich:
            force_terminal = True if self.color_enabled else False
            self.rich_console = Console(file=self.file, width=self.width, force_terminal=force_terminal, color_system="auto")

    def _color_enabled(self) -> bool:
        if not bool(self.config.get("use_color", True)) or self.theme == "none":
            return False
        if os.environ.get("FORCE_COLOR"):
            return True
        if os.environ.get("NO_COLOR") is not None:
            return False
        return bool(getattr(self.file, "isatty", lambda: False)())

    @property
    def compact(self) -> bool:
        return self.style == "compact"

    @property
    def verbose(self) -> bool:
        return self.style in {"verbose", "debug"}

    @property
    def focused(self) -> bool:
        return self.style == "focused"

    @property
    def debug_enabled(self) -> bool:
        return self.style == "debug"

    def _ansi(self, text: str, style: str) -> str:
        if not self.color_enabled:
            return text
        code = ANSI_STYLES.get(self.theme, ANSI_STYLES["default"]).get(style)
        return f"{code}{text}\033[0m" if code else text

    def _rich_style(self, style: str) -> str | None:
        if not self.color_enabled:
            return ""
        return RICH_STYLES.get(self.theme, RICH_STYLES["default"]).get(style, "")

    def _emit(self, text: str = "") -> None:
        print(text, file=self.file)

    def flush(self) -> None:
        flush = getattr(self.file, "flush", None)
        if flush:
            flush()

    def symbol(self, name: str) -> str:
        icon, label = STATUS_SYMBOLS[name]
        return icon if bool(self.config.get("show_icons", True)) else label

    def _section_style(self, title: str) -> str:
        return SECTION_STYLES.get(title, "bold")

    def _wrap(self, line: str, width: int) -> list[str]:
        if not line:
            return [""]
        return textwrap.wrap(line, width=max(20, width), break_long_words=False, break_on_hyphens=False) or [line]

    def _section(self, title: str, lines: list[str], style: str | None = None) -> None:
        lines = [str(line).rstrip() for line in lines if str(line).rstrip() or self.verbose]
        if not lines:
            return
        style = style or self._section_style(title)
        if self.compact:
            for line in lines:
                self._emit(line)
            return
        if self.focused:
            self._emit(self._ansi(f"{title}", style))
            for line in lines:
                for wrapped in self._wrap(line, self.width - 4):
                    self._emit(f"  {wrapped}")
            return
        if self.width < 80 or not bool(self.config.get("show_section_borders", True)):
            self._emit(self._ansi(f"-- {title} --", style))
            for line in lines:
                for wrapped in self._wrap(line, self.width - 2):
                    self._emit(wrapped)
            return
        if self.rich_console and self.width >= 80:
            body = Text()
            for index, line in enumerate(lines):
                if index:
                    body.append("\n")
                body.append(line)
            self.rich_console.print(Panel(body, title=title, title_align="left", border_style=self._rich_style(style), box=box.SQUARE))
            return
        inner_width = max(20, self.width - 4)
        title_text = f"─ {title} "
        top = "┌" + title_text + "─" * max(0, self.width - len(title_text) - 2) + "┐"
        bottom = "└" + "─" * max(0, self.width - 2) + "┘"
        self._emit(self._ansi(top, style))
        for line in lines:
            for wrapped in self._wrap(line, inner_width):
                self._emit("│ " + wrapped.ljust(inner_width) + " │")
        self._emit(self._ansi(bottom, style))

    def banner(self, state: dict[str, Any]) -> None:
        if self.compact or self.focused:
            return
        lines = [
            f"mode: {state.get('mode', 'balanced')}   workflow: {state.get('workflow', 'auto')}   model: {state.get('model', 'auto')}",
            f"refinement: {state.get('refinement', 'auto')}",
        ]
        self._section("AI Terminal", lines, "bold")

    def prompt_text(self, mode: str | None = None, workflow: str = "auto", model: str = "auto") -> str:
        prompt_style = str(self.config.get("prompt_style", "simple"))
        mode = mode or "balanced"
        if prompt_style == "full":
            prompt = f"aimux[workflow:{workflow} model:{model} mode:{mode}] ❯ "
        elif prompt_style == "status":
            prompt = f"aimux[{mode}] ❯ "
        else:
            prompt = "aimux ❯ "
        return self._ansi(prompt, "user")

    def user_input(self, text: str) -> None:
        self._emit(self._ansi(f"› {text}", "user"))

    def phase_start(self, phase_name: str) -> None:
        if self.verbose:
            self._section(phase_name, [f"{self.symbol('running')} Starting"], SECTION_STYLES.get(phase_name, "bold"))

    def phase_done(self, phase_name: str, summary: str | None = None) -> None:
        if self.debug_enabled:
            self._section(phase_name, [f"{self.symbol('success')} {summary or 'Done'}"], SECTION_STYLES.get(phase_name, "bold"))

    def workflow_detected(self, workflow: str, confidence: float | None = None) -> None:
        if self.compact or self.focused:
            self._emit(f"Workflow: {workflow}")
            return
        line = f"Detected: {workflow}"
        if confidence is not None:
            line += f" ({confidence:.0%})"
        self._section("Workflow", [line])

    def prompt_refined(self, result: RefinementResult | None = None, mode: str | None = None, changed: bool | None = None, preview: str | None = None) -> None:
        mode = mode or (result.mode if result else "auto")
        changed = bool(result.used_refined) if changed is None and result else bool(changed)
        if self.compact:
            if self.verbose or changed:
                self._emit(f"Prompt: refinement {mode}")
            return
        lines = [f"Refined: {'yes' if changed else 'no'}", f"Mode: {mode}"]
        if result and result.method:
            lines.append(f"Method: {result.method}")
        if result and result.failure:
            lines.append(f"{self.symbol('warning')} Refinement fallback: {result.failure}")
        # Show the actual refined prompt when the user has asked for it
        # (prompt_refinement.show_refined_prompt), or when the renderer is
        # verbose, or — most importantly — whenever the user is going to be
        # asked to approve it (preview/strict modes). Approving blindly is
        # the bug the user hit.
        refine_cfg = (self.config.get("prompt_refinement") or {}) if isinstance(self.config, dict) else {}
        wants_preview = bool(
            refine_cfg.get("show_refined_prompt", True)
            or self.config.get("show_prompt_preview", False)
            or self.verbose
            or mode in ("preview", "strict")
        )
        if wants_preview:
            preview = preview if preview is not None else (result.refined_prompt if result else "")
            if preview:
                lines.append("Preview:")
                # Preserve line breaks so multi-line refined prompts render readably.
                for raw_line in preview.splitlines() or [preview]:
                    wrapped = self._wrap(raw_line, self.width - 8) or [""]
                    lines.extend("  " + item for item in wrapped)
        elif changed:
            lines.append("Scope preserved; task instructions normalized")
        self._section("Prompt", lines)

    def context_loaded(self, items: ContextBundle | list[str]) -> None:
        if isinstance(items, ContextBundle):
            labels = items.labels
            text_len = len(items.text)
            truncated = items.truncated
        else:
            labels = items
            text_len = 0
            truncated = False
        labels = [display_label(item) for item in labels]
        if self.compact or self.focused:
            self._emit(f"Context: {', '.join(labels)}")
            return
        max_items = int(self.config.get("max_context_items_normal", 6))
        visible = labels if self.verbose or bool(self.config.get("show_context_details", False)) else labels[:max_items]
        lines = [f"Loaded {len(labels)} source{'s' if len(labels) != 1 else ''}"]
        lines.extend(f"{self.symbol('success')} {label}" for label in visible)
        if len(labels) > len(visible):
            lines.append(f"... {len(labels) - len(visible)} more")
        if self.verbose:
            lines.append(f"Size: {text_len:,} chars")
            lines.append(f"Truncated: {str(truncated).lower()}")
        elif truncated:
            lines.append(f"{self.symbol('warning')} Context truncated")
        self._section("Context", lines)

    def model_selected(self, decision: RoutingDecision | Route, request: RoutingRequest | None = None) -> None:
        cli_value: str | None = None
        display_name: str = ""
        if isinstance(decision, Route):
            selected = decision.model_id
            provider = decision.provider
            tool = decision.tool
            score = decision.score
            reasons = decision.reason
            fallbacks = decision.fallbacks or []
            candidates: list[ScoredModel] = []
            workflow = decision.workflow
            routing_mode = decision.mode
            context_estimate = None
            cli_value = decision.cli_model_arg_value
            display_name = decision.display_name
        else:
            primary = decision.primary
            selected = primary.model.id
            provider = primary.model.provider
            tool = primary.model.tool
            score = primary.score
            reasons = decision.reasons
            fallbacks = [item.model.id for item in decision.fallbacks]
            candidates = decision.ranked_candidates
            display_name = primary.model.display_name
            cli_value = primary.model.cli_model_arg_value if primary.model.cli_model_arg_value_set else (primary.model.tool_model_id or None)
            workflow = request.workflow if request else "unknown"
            routing_mode = request.routing_mode if request else "unknown"
            context_estimate = request.context_token_estimate if request else None
        if self.compact or self.focused:
            self._emit(f"Model: {selected} via {tool}")
            return
        lines: list[str] = []
        if self.verbose:
            lines.append(f"Workflow: {workflow}")
            lines.append(f"Routing mode: {routing_mode}")
            if context_estimate is not None:
                lines.append(f"Context estimate: {context_estimate:,} tokens")
        lines.append(f"Selected: {selected}")
        if display_name and display_name != selected:
            lines.append(f"Display: {display_name}")
        lines.extend([
            f"Provider: {provider}",
            f"Tool: {tool}",
        ])
        if bool(self.config.get("show_model_cli_id", True)) and (cli_value is not None or self.verbose):
            lines.append(f"Tool model id: {cli_value or '(tool default — --model omitted)'}")
        if self.verbose or self.debug_enabled:
            lines.append(f"Score: {score:.2f}")
        if bool(self.config.get("show_model_reason", True)) and reasons:
            max_reasons = len(reasons) if self.verbose else int(self.config.get("max_reason_items_normal", 4))
            lines.append("Reason:")
            lines.extend(f"• {reason}" for reason in reasons[:max_reasons])
            if len(reasons) > max_reasons:
                lines.append(f"... {len(reasons) - max_reasons} more reasons")
        if self.verbose and candidates:
            lines.append("Top candidates:")
            for index, item in enumerate(candidates[:10 if self.debug_enabled else 4], start=1):
                lines.append(f"  {index}. {item.model.id:<18} score {item.score:.2f}   available")
                if self.debug_enabled:
                    lines.append(f"     raw: capability={item.capability_score:.2f}, quality={item.quality_score:.2f}")
        if bool(self.config.get("show_fallbacks", True)):
            if self.verbose and fallbacks:
                lines.append(f"Fallback candidates: {', '.join(fallbacks)}")
            else:
                lines.append(f"Fallbacks: {len(fallbacks)} available")
        self._section("Model Selection", lines)

    def model_failed(self, previous_model: str, failure: FailureInfo) -> None:
        lines = [f"{previous_model} failed: {failure.failure_type.value}"]
        if failure.message_excerpt:
            lines.append(f"Reason: {failure.message_excerpt.splitlines()[0]}")
        if self.debug_enabled and failure.raw_message:
            lines.append("Raw failure:")
            lines.extend("  " + line for line in failure.raw_message.splitlines()[:20])
        self._section("Model Failed", lines, "error")

    def fallback_started(self, previous_model: str, failure: FailureInfo, next_model: RoutingDecision | ScoredModel | Route) -> None:
        if isinstance(next_model, RoutingDecision):
            model_id = next_model.primary.model.id
            provider = next_model.primary.model.provider
            tool = next_model.primary.model.tool
            reasons = next_model.reasons
        elif isinstance(next_model, ScoredModel):
            model_id = next_model.model.id
            provider = next_model.model.provider
            tool = next_model.model.tool
            reasons = next_model.reasons
        else:
            model_id = next_model.model_id
            provider = next_model.provider
            tool = next_model.tool
            reasons = next_model.reason
        if self.compact:
            self._emit(f"Fallback: {previous_model} -> {model_id}")
            return
        max_reasons = len(reasons) if self.verbose else int(self.config.get("max_reason_items_normal", 4))
        lines = [f"Switching to: {model_id}", f"Provider: {provider}", f"Tool: {tool}"]
        if reasons:
            lines.append("Reason:")
            lines.extend(f"• {reason}" for reason in reasons[:max_reasons])
        self._section("Fallback", lines, "fallback")

    def cooldown_applied(self, scope: str | CooldownRecord, key: str | None = None, duration: int | None = None, reason: str | None = None) -> None:
        if isinstance(scope, CooldownRecord):
            record = scope
            scope_name = record.scope
            key_name = record.key
            reason = record.reason
            until = parse_iso_datetime(record.until)
            duration = max(0, int((until - utc_now()).total_seconds() / 60))
            expires = until.astimezone().strftime("%Y-%m-%d %H:%M")
        else:
            scope_name = scope
            key_name = key or "unknown"
            expires = None
        lines = [f"{scope_name.title()} paused: {key_name}"]
        if duration is not None:
            lines.append(f"Duration: {duration} minutes")
        if reason:
            lines.append(f"Reason: {reason}")
        if self.verbose and expires:
            lines.append(f"Expires: {expires}")
        self._section("Cooldown", lines, "cooldown")

    def launch_started(
        self,
        tool: str,
        model: str,
        provider: str,
        command: list[str] | None = None,
        run_dir: Path | None = None,
        handoff_mode: str | None = None,
        cli_model_arg_value: str | None = None,
        prompt_file: Path | None = None,
    ) -> None:
        embedded_native = os.environ.get("AIMUX_EMBEDDED_NATIVE") == "1"
        if self.compact or self.focused:
            show_handoff = handoff_mode and bool(self.config.get("show_handoff_mode", True)) and not embedded_native
            handoff = f" ({handoff_mode})" if show_handoff else ""
            self._emit(f"Launch: {display_tool(tool)} · {model} · {provider}{handoff}")
            if prompt_file:
                self._emit(f"Prompt: {relative_path(prompt_file)}")
            if embedded_native:
                self._emit(f"Output: streaming {display_tool(tool)} below")
            else:
                self._emit(f"Return: exit {display_tool(tool)} to come back to aimux")
            return
        lines = [f"Tool: {display_tool(tool)}", f"Model: {model}", f"Provider: {provider}"]
        if bool(self.config.get("show_model_cli_id", True)):
            if cli_model_arg_value:
                lines.append(f"Tool model id: {cli_model_arg_value}")
            else:
                lines.append("Tool model id: (tool default — --model omitted)")
        if handoff_mode and bool(self.config.get("show_handoff_mode", True)) and not embedded_native:
            lines.append(f"Handoff: {handoff_mode}")
        lines.append("Prompt: prepared automatically and will be injected")
        if prompt_file:
            lines.append(f"Prompt file: {relative_path(prompt_file)}")
        if embedded_native:
            lines.append(f"Streaming {display_tool(tool)} output inside AIMUX")
        else:
            lines.append(f"Type /exit inside {display_tool(tool)} to return to aimux")
        lines.append("External tool output begins below")
        if self.debug_enabled and command:
            lines.append(f"argv: {redact_command(command)}")
        if self.verbose and run_dir:
            lines.append(f"Prompt/context: {relative_path(run_dir)}")
        self._section("Launch", lines, "launch")

    def external_output_start(self, tool: str) -> None:
        self._emit(self._ansi(f"{display_tool(tool)} output:", "external"))
        self.flush()

    def external_output_end(self, exit_code: int | None, tool: str = "External Output") -> None:
        label = display_tool(tool)
        self._emit(self._ansi(f"End {label}: exit {exit_code}", "external"))

    def run_summary(self, summary: dict[str, Any]) -> None:
        if not bool(self.config.get("show_run_summary", True)):
            return
        if self.compact or self.focused:
            suffix = f" · log {summary.get('log')}" if summary.get("log") else ""
            self._emit(f"Done: exit {summary.get('exit_code', 'n/a')}{suffix}")
            return
        lines = [
            f"Workflow: {summary.get('workflow', 'unknown')}",
            f"Model: {summary.get('model', 'unknown')}",
            f"Attempts: {summary.get('attempts', 0)}",
            f"Exit code: {summary.get('exit_code', 'n/a')}",
        ]
        if summary.get("log"):
            lines.append(f"Log: {summary['log']}")
        self._section("Run Summary", lines, "summary")

    def returned_to_ai(self, tool: str, exit_code: int | None) -> None:
        if self.compact or self.focused:
            return
        self._section(
            "Returned to AI Terminal",
            [
                f"Previous tool: {tool}",
                f"Exit code: {exit_code}",
                "You can enter another request now",
            ],
            "summary",
        )

    def error(self, message: str, details: dict[str, Any] | str | None = None) -> None:
        lines = [message]
        if isinstance(details, dict):
            if details.get("reason"):
                lines.append(f"Reason: {details['reason']}")
            if details.get("next_step"):
                lines.append("")
                lines.append("Next step:")
                lines.append(str(details["next_step"]))
            if self.debug_enabled and details.get("traceback"):
                lines.append("Traceback:")
                lines.extend(str(details["traceback"]).splitlines())
        elif details:
            lines.append(str(details))
        self._section("Error", lines, "error")

    def warning(self, message: str) -> None:
        self._section("Warning", [f"{self.symbol('warning')} {message}"], "warning")

    def info(self, message: str) -> None:
        self._section("Info", [message], "info")

    def active_cooldowns(self, records: list[CooldownRecord], models: list[ModelProfile] | None = None) -> None:
        if not records:
            self.info("No active cooldowns.")
            return
        model_list = models or []
        lines: list[str] = []
        for index, record in enumerate(records):
            if index:
                lines.append("")
            until = parse_iso_datetime(record.until).astimezone().strftime("%Y-%m-%d %H:%M")
            affected = [model.id for model in model_list if (record.scope == "provider" and model.provider == record.key) or (record.scope == "model" and model.id == record.key)]
            lines.append(f"{record.scope.title()}: {record.key}")
            lines.append(f"Reason: {record.reason}")
            lines.append(f"Expires: {until}")
            if affected:
                lines.append(f"Affected models: {', '.join(affected)}")
            if self.verbose and record.message_excerpt:
                lines.append(f"Message: {record.message_excerpt}")
        self._section("Active Cooldowns", lines, "cooldown")

    def models(self, config: dict[str, Any], models: list[ModelProfile], cooldowns: CooldownManager) -> None:
        request = RoutingRequest(workflow="review", routing_mode=str(routing_config(config).get("mode", "balanced")))
        active = cooldowns.list_active()
        lines: list[str] = []
        for index, model in enumerate(models):
            if index:
                lines.append("")
            scored = score_model(model, request)
            status = "available"
            record = next((item for item in active if (item.scope == "provider" and item.key == model.provider) or (item.scope == "model" and item.key == model.id)), None)
            if not model.enabled:
                status = "disabled"
            elif record:
                status = f"cooldown until {parse_iso_datetime(record.until).astimezone().strftime('%H:%M')}"
            elif not tool_available(config, model):
                status = "tool missing"
            strengths = model.strengths or [key for key, value in sorted(model.capabilities.items()) if value >= 8]
            lines.append(model.id)
            lines.append(f"  provider: {model.provider}")
            lines.append(f"  tool: {model.tool}")
            lines.append(f"  status: {status}")
            lines.append(f"  strengths: {', '.join(strengths) or 'balanced'}")
            if self.verbose:
                lines.append(f"  score(review): {scored.score:.2f}" if scored else "  score(review): n/a")
                lines.append(f"  tiers: cost={model.cost_tier}, latency={model.latency_tier}, context_window={model.context_window}")
                lines.append(f"  capabilities: {', '.join(f'{k}={v:g}' for k, v in sorted(model.capabilities.items()))}")
            if self.debug_enabled:
                lines.append(f"  command: {command_template_for_model(config, model)}")
        self._section("Models", lines, "model")

    def last_run(self, last: dict[str, Any]) -> None:
        lines = [
            f"Request: {last.get('task', '')}",
            f"Workflow: {last.get('workflow', 'unknown')}",
            f"Model: {last.get('selected_model', 'unknown')}",
            f"Provider: {last.get('provider', 'unknown')}",
            f"Tool: {last.get('tool', 'unknown')}",
            f"Attempts: {last.get('attempts', 1)}",
            f"Exit code: {last.get('exit_code', 'n/a')}",
        ]
        if last.get("run_dir"):
            lines.append(f"Log: {last['run_dir']}")
        if self.debug_enabled:
            lines.append(f"Command: {last.get('command', '')}")
        self._section("Last Run", lines, "summary")

    def context_plan(self, workflow: str, sources: list[str], details: list[str] | None = None) -> None:
        if self.compact:
            self._emit(f"Context: {', '.join(display_label(item) for item in sources)}")
            return
        lines = [f"Workflow: {workflow}", "Sources:"]
        lines.extend(f"{self.symbol('success')} {display_label(item)}" for item in sources)
        if self.verbose and details:
            lines.append("Details:")
            lines.extend(f"  {detail}" for detail in details)
        self._section("Current Context Plan", lines, "context")

    def why(self, route_data: dict[str, Any]) -> None:
        selected = route_data.get("selected_model", "unknown")
        reasons = as_list(route_data.get("reason"))
        candidates = route_data.get("ranked_candidates") or []
        lines = [f"Selected: {selected}", "", "Main reasons:"]
        max_reasons = len(reasons) if self.verbose else int(self.config.get("max_reason_items_normal", 4))
        lines.extend(f"• {reason}" for reason in reasons[:max_reasons])
        if candidates:
            lines.append("")
            lines.append("Not selected:")
            for item in candidates:
                if item.get("id") == selected:
                    continue
                score = f" score {float(item.get('score', 0)):.2f}" if self.verbose else ""
                reason = as_list(item.get("reasons"))[0] if item.get("reasons") else "lower route score"
                lines.append(f"• {item.get('id', 'unknown')}: {reason}{score}")
                if not self.verbose and len(lines) > max_reasons + 5:
                    break
        self._section("Why This Model", lines, "model")


def get_renderer(config: dict[str, Any] | None = None) -> TerminalRenderer:
    return TerminalRenderer(config or load_config())


def get_renderer(config: dict[str, Any] | None = None) -> TerminalRenderer:
    from aimux.config import load_config  # noqa: PLC0415

    return TerminalRenderer(config or load_config())


__all__ = [
    "TerminalRenderer",
    "display_label",
    "display_tool",
    "get_renderer",
    "redact_command",
    "relative_path",
]
