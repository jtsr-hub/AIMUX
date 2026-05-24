"""AimuxApp Textual TUI + _SessionState + interactive loop + slash dispatch."""

from __future__ import annotations

import asyncio
import json
import os
import queue
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TYPE_CHECKING

try:
    import readline
except ImportError:
    readline = None  # type: ignore[assignment]

from aimux import _monolith as _mono
from aimux.config import (
    cooldown_config,
    ensure_project_layout,
    load_config,
    refinement_config,
    routing_config,
    save_config,
    tool_runtime_config,
)
from aimux.constants import MODES, ORCHESTRATION_DEFAULT, ORCHESTRATION_MODES, REFINEMENT_MODES
from aimux.cooldowns import CooldownManager, classify_failure, utc_now
from aimux.launchers import (
    follow_up_loop,
    launch_continuation,
    run_route,
)
from aimux.models.registry import as_list, humanize_model_id, load_models, normalize_user_model_input
from aimux.orchestrator import (
    _build_single_step_plan,
    _recommend_orchestration,
    run_plan,
)
from aimux.auth.wrappers import auth_login, auth_logout, auth_status
from aimux.commands.config_edit import (
    set_config_default_mode,
    update_default_mode,
    update_model_command,
    update_model_override,
    update_refine_show,
    update_refinement_mode,
)
from aimux.commands.help import (
    clear_cooldowns,
    print_cooldowns,
    print_help,
    print_models,
    print_routes,
)
from aimux.models.discovery import models_import_discovered, models_refresh, models_validate
from aimux.models.doctor import models_doctor, models_picker
from aimux.models.judge import models_judge
from aimux.paths import CONFIG_PATH, HISTORY_LOG
from aimux.project.context import init_project_context
from aimux.telemetry.sessions import _load_last_run_state
from aimux.telemetry.stats import (
    continue_last_run,
    history_dispatch,
    print_context_plan,
    print_last,
    print_transcript,
    print_why,
)
from aimux.tui.smart_input import _history_lines, _install_input_history, _slash_filter, smart_input
from aimux.tui.splash import show_splash
from aimux.tui.setup.wizard import setup_wizard
from aimux.rendering import get_renderer
from aimux.types import Route
from aimux.workflow.classifier import classify_task

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer


def _copy_to_clipboard(text: str) -> bool:
    # OSC 52: write directly to the terminal to set the system clipboard.
    # Works in most modern terminals: iTerm2, Kitty, WezTerm, foot,
    # Windows Terminal, Alacritty, tmux (with set-clipboard), etc.
    # No external dependencies needed.
    import base64
    encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
    osc52 = f"\x1b]52;c;{encoded}\x07"
    try:
        with open("/dev/tty", "w") as f:
            f.write(osc52)
            f.flush()
        return True
    except (OSError, IOError):
        pass

    for cmd in [
        ["xclip", "-selection", "clipboard"],
        ["wl-copy"],
        ["pbcopy"],
    ]:
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text, text=True, timeout=5)
                return True
            except Exception:
                continue
    return False


@dataclass
class _SessionState:
    """Mutable state carried across one interactive loop iteration.

    ``mode`` is the legacy routing strategy (cheap/balanced/strong/auto).
    ``orchestration`` is the new plan pattern (single/critic/consensus/...).
    ``auto_approve`` skips the auto-mode approval prompt (set by --yes /
    /yes-on; useful in CI / scripts).
    """
    config: dict[str, Any]
    renderer: TerminalRenderer
    mode: str | None                  # routing strategy
    model_override: str | None
    refinement_mode: str | None
    preferred_provider: str | None
    orchestration: str = ORCHESTRATION_DEFAULT  # orchestration pattern
    auto_approve: bool = False        # skip /mode=auto approval prompt


def _dispatch_line(line: str, state: _SessionState) -> str:
    """Single source of truth for the interactive loop's slash + task dispatch.

    Returns 'exit' to stop the loop, 'continue' otherwise. Mutates `state` in
    place when the user changes session mode/model/refinement so both the
    legacy raw-terminal loop and the Textual wrap stay in sync.
    """
    renderer = state.renderer
    if line in {"/exit", "/quit"}:
        return "exit"
    if line in {"/copy", "/y"}:
        renderer.info("Copy is available in the TUI via Ctrl+Y. In this terminal mode you can select text normally and copy with Ctrl+Shift+C / Cmd+C.")
        return "continue"
    if line == "/help":
        print_help()
    elif line == "/routes":
        print_routes()
    elif line == "/models":
        print_models(renderer)
    elif line == "/models doctor":
        models_doctor(renderer)
    elif line == "/models picker":
        models_picker(renderer)
    elif line == "/models judge" or line.startswith("/models judge "):
        models_judge(renderer, force="--refresh" in line.split())
    elif line == "/auth" or line == "/auth status":
        auth_status(renderer)
    elif line.startswith("/auth login"):
        auth_login(line.removeprefix("/auth login").strip() or None, renderer)
    elif line.startswith("/auth logout"):
        auth_logout(line.removeprefix("/auth logout").strip() or None, renderer)
    elif line == "/models refresh":
        models_refresh(renderer)
    elif line == "/models validate":
        models_validate(renderer)
    elif line == "/models import-discovered":
        models_import_discovered(renderer)
    elif line == "/history" or line.startswith("/history "):
        history_dispatch(line.removeprefix("/history").strip(), renderer)
    # Back-compat aliases (no longer in slash dropdown but old muscle memory still works)
    elif line == "/transcript" or line.startswith("/transcript "):
        print_transcript(line.removeprefix("/transcript").strip(), renderer)
    elif line == "/last":
        print_last(renderer)
    elif line == "/context" or line.startswith("/context "):
        print_context_plan(line.removeprefix("/context").strip(), renderer)
    elif line == "/cooldowns":
        print_cooldowns(renderer)
    elif line.startswith("/cooldowns clear"):
        clear_cooldowns(line.removeprefix("/cooldowns clear").strip())
    elif line.startswith("/mode "):
        value = line.removeprefix("/mode ").strip()
        # /mode means orchestration. Routing values (cheap/balanced/strong)
        # were the legacy meaning — accept them as silent /routing aliases
        # for back-compat. `auto` always means orchestration auto (recommender);
        # use `/routing auto` for the routing-strategy auto.
        if value in ORCHESTRATION_MODES:
            state.orchestration = value
            renderer.info(f"orchestration set to {value}")
        elif value in MODES:
            updated = update_default_mode(value)
            if updated:
                state.mode = updated
                renderer.info(f"(routing strategy '{value}' set — use /routing {value} explicitly to avoid this notice)")
        else:
            renderer.warning(f"Unknown /mode value: {value}. Orchestration: {', '.join(ORCHESTRATION_MODES)}. Routing: use /routing {', '.join(MODES)}.")
    elif line.startswith("/routing "):
        updated = update_default_mode(line.removeprefix("/routing ").strip())
        if updated:
            state.mode = updated
    elif line.startswith("/refine "):
        updated = update_refinement_mode(line.removeprefix("/refine ").strip())
        if updated:
            state.refinement_mode = updated
    elif line.startswith("/refine-show "):
        update_refine_show(line.removeprefix("/refine-show ").strip())
    elif line.startswith("/default-mode "):
        set_config_default_mode(line.removeprefix("/default-mode ").strip())
    elif line == "/init" or line.startswith("/init "):
        analyze = "--analyze" in line.split()
        if analyze:
            renderer.info("Analyzing project for initial context (this can take 30-90s)...")
        path, created = init_project_context(analyze=analyze)
        renderer.info(f"{'Created' if created else 'Exists'}: {path}")
        if not analyze and created:
            renderer.info("Tip: re-run with /init --analyze for an auto-filled Project Overview.")
    elif line == "/why":
        print_why(renderer)
    elif line.startswith("/continue ") or line == "/continue":
        continue_last_run(line.removeprefix("/continue").strip(), renderer)
    elif line.startswith("/c ") or line == "/c":
        continue_last_run(line.removeprefix("/c").strip(), renderer)
    elif line == "/setup":
        setup_wizard(renderer)
        # /setup may have changed the on-disk config — refresh in memory so
        # the next loop iteration sees the new state.
        state.config = load_config()
        state.renderer = get_renderer(state.config)
    elif line == "/config":
        print(CONFIG_PATH)
    elif line.startswith("/dry-run "):
        task = line.removeprefix("/dry-run ").strip()
        if task:
            plan = _build_single_step_plan(task)
            plan.orchestration_mode = state.orchestration
            run_plan(
                plan,
                dry_run=True,
                routing=state.mode,
                preferred_provider=state.preferred_provider,
                refinement_mode=state.refinement_mode,
                model_override=state.model_override,
                auto_approve=state.auto_approve,
            )
        else:
            print("Usage: /dry-run <task>")
    elif line.startswith("/model "):
        state.model_override = update_model_override(line.removeprefix("/model ").strip())
    elif line.startswith("/model-command "):
        update_model_command(line.removeprefix("/model-command ").strip())
    elif line == "/yes":
        state.auto_approve = True
        renderer.info("auto-approve is ON; recommended /mode=auto plans run without prompting.")
    elif line == "/no":
        state.auto_approve = False
        renderer.info("auto-approve is OFF; you will be prompted for each /mode=auto recommendation.")
    elif line == "/no-tui":
        renderer.info("To switch to raw terminal mode, restart with: aimux --no-tui")
        renderer.info("Raw terminal mode gives better streaming visibility for Claude Code / OpenCode output.")
    elif line.startswith("/"):
        print("Unknown command. Type /help.")
    else:
        plan = _build_single_step_plan(line)
        plan.orchestration_mode = state.orchestration
        run_plan(
            plan,
            dry_run=False,
            routing=state.mode,
            preferred_provider=state.preferred_provider,
            refinement_mode=state.refinement_mode,
            model_override=state.model_override,
            auto_approve=state.auto_approve,
        )
    return "continue"


def _is_duplicate_inline_state_change(
    line: str,
    last_line: str | None,
    last_at: float,
    now: float,
    window: float = 0.75,
) -> bool:
    """Guard against double Enter/click repeats for instant state commands."""
    state_change_prefixes = ("/mode ", "/routing ", "/refine ", "/model ", "/yes", "/no")
    return line.startswith(state_change_prefixes) and line == last_line and now - last_at <= window


def _interactive_loop_legacy(state: _SessionState, initial_input: str | None) -> None:
    """Original raw-terminal loop. Used when Textual isn't available."""
    renderer = state.renderer
    config = state.config
    renderer.info("AIMUX ready. Type / for commands · /help for the full list · /exit to quit.")
    while True:
        try:
            if initial_input is not None:
                line = initial_input.strip()
                initial_input = None
                sys.stdout.write(renderer.prompt_text(state.mode or routing_config(config).get("mode", "balanced"), model=state.model_override or "auto"))
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
                if readline is not None and line:
                    readline.add_history(line)
            else:
                line = smart_input(renderer.prompt_text(state.mode or routing_config(state.config).get("mode", "balanced"), model=state.model_override or "auto")).strip()
        except EOFError:
            print()
            break
        except KeyboardInterrupt:
            print()
            continue
        if not line:
            continue
        try:
            outcome = _dispatch_line(line, state)
        except KeyboardInterrupt:
            print("\nInterrupted.")
            continue
        if outcome == "exit":
            break


def _build_activity_messages() -> list[str]:
    actions = [
        "bribing", "debugging", "tickling", "polishing", "interrogating",
        "de-spooking", "seasoning", "folding", "summoning", "herding",
        "unclumping", "defrosting", "rebooting", "whispering to", "juggling",
        "combing", "auditing", "microwaving", "stretching", "detangling",
        "calming", "repacking", "bench-pressing", "negotiating with", "teaching",
    ]
    targets = [
        "tokens", "context", "diffs", "semicolons", "goblins",
        "prompts", "logs", "branches", "robots", "breadcrumbs",
        "edge cases", "fallbacks", "plans", "snippets", "stack traces",
        "latency", "assumptions", "YAML", "tool calls", "tiny ducks",
    ]
    suffixes = [
        "carefully", "politely", "with snacks", "under supervision", "in stereo",
        "near the cache", "for science", "very quietly", "with jazz hands", "on hard mode",
    ]
    messages = [f"{action} {target}" for action in actions for target in targets]
    return [f"{message} {suffixes[index % len(suffixes)]}" for index, message in enumerate(messages)]


def _aimux_textual_app(state: _SessionState, initial_input: str | None) -> bool:
    """Try to launch the Textual chrome wrapping the interactive loop.

    Returns True if the Textual app ran successfully (so the caller can stop).
    Returns False if Textual is unavailable, stdin/stdout aren't a real TTY,
    or the app failed to construct — so the caller can fall back to the
    legacy raw-terminal loop.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    try:
        from textual.app import App, ComposeResult
        from textual.binding import Binding
        from textual.screen import Screen
        from textual.widgets import Input, RichLog, Static
    except ImportError:
        return False

    history = _history_lines()

    def _shell_export_lines(env: dict[str, str]) -> list[str]:
        lines: list[str] = []
        for key, value in sorted(env.items()):
            if key.replace("_", "").isalnum() and not key[0].isdigit():
                lines.append(f"export {key}={shlex.quote(str(value))}")
        return lines

    def _write_terminal_wrapper(argv: list[str], env: dict[str, str], spec: Any, output_log_path: Any) -> tuple[str, str]:
        run_dir = output_log_path.parent
        wrapper_path = run_dir / "embedded-terminal.sh"
        exit_code_path = run_dir / "embedded-terminal.exit"
        command = shlex.join(argv)
        log_path = shlex.quote(str(output_log_path))
        script_lines = [
            "#!/bin/sh",
            "set +e",
            f"cd {shlex.quote(str(spec.cwd))} || exit 126",
            *_shell_export_lines(env),
            "if command -v script >/dev/null 2>&1; then",
            f"  script -q -f -c {shlex.quote(command)} {log_path}",
            "  code=$?",
            "else",
            f"  {command}",
            "  code=$?",
            "fi",
            f"printf '%s' \"$code\" > {shlex.quote(str(exit_code_path))}",
            "exit $code",
            "",
        ]
        wrapper_path.write_text("\n".join(script_lines), encoding="utf-8")
        try:
            wrapper_path.chmod(0o700)
        except OSError:
            pass
        return shlex.join(["sh", str(wrapper_path)]), str(exit_code_path)

    class _MainInput(Input):
        def __init__(self, owner: "AimuxApp") -> None:
            super().__init__(placeholder="type a task in natural language, or /command…")
            self._owner = owner

        async def _on_key(self, event) -> None:
            owner = self._owner
            key = event.key
            if owner._bridge_event is not None and owner._bridge_options and key in ("up", "down"):
                if key == "up":
                    owner._bridge_selected = (owner._bridge_selected - 1) % len(owner._bridge_options)
                else:
                    owner._bridge_selected = (owner._bridge_selected + 1) % len(owner._bridge_options)
                owner._render_bridge_options()
                event.stop(); event.prevent_default(); return
            if owner._matches:
                if key == "up":
                    owner._selected = (owner._selected - 1) % len(owner._matches)
                    owner._render_matches()
                    event.stop(); event.prevent_default(); return
                if key == "down":
                    owner._selected = (owner._selected + 1) % len(owner._matches)
                    owner._render_matches()
                    event.stop(); event.prevent_default(); return
                if key == "tab":
                    owner._apply_pick()
                    event.stop(); event.prevent_default(); return
                if key == "enter":
                    value = self.value or ""
                    picked = owner._matches[owner._selected][0]
                    if value.strip() != picked:
                        owner._apply_pick()
                        event.stop(); event.prevent_default(); return
            else:
                if key == "up" and history:
                    owner._history_pos = max(0, owner._history_pos - 1)
                    self.value = history[owner._history_pos] if owner._history_pos < len(history) else ""
                    self.cursor_position = len(self.value)
                    event.stop(); event.prevent_default(); return
                if key == "down" and history:
                    owner._history_pos = min(len(history), owner._history_pos + 1)
                    self.value = history[owner._history_pos] if owner._history_pos < len(history) else ""
                    self.cursor_position = len(self.value)
                    event.stop(); event.prevent_default(); return
            await super()._on_key(event)

    class AimuxApp(App):
        TITLE = f"AIMUX {_mono.__version__}"
        ALLOW_SELECT = True
        ENABLE_SELECT_AUTO_SCROLL = True
        CSS = """
        Screen {
            background: $surface;
            align-horizontal: center;
        }
        #header {
            color: cyan;
            text-style: bold;
            content-align: center middle;
            padding: 1 0 0 0;
            height: 2;
            width: 100%;
        }
        #status {
            color: $text-muted;
            content-align: center middle;
            padding: 0 0 1 0;
            height: 2;
            width: 100%;
        }
        #transcript {
            margin: 0 1;
            height: 1fr;
            padding: 0 1;
            content-align: left bottom;
            width: 100%;
        }
        Input {
            border: none;
            margin: 1 1 0 1;
            width: 100%;
            height: 1;
            padding: 0;
        }
        #suggestions {
            margin: 0 2;
            height: auto;
            color: $text-muted;
            width: 100%;
        }
        #waiting {
            margin: 0 2;
            height: 1;
            color: $text-muted;
            text-style: dim;
            display: none;
            width: 100%;
        }
        #hint {
            color: $text-disabled;
            text-style: dim;
            padding: 0 2 1 2;
            height: 1;
            width: 100%;
            content-align: center middle;
        }
        """
        BINDINGS = [
            Binding("pageup", "scroll_transcript_page_up", "scroll up"),
            Binding("pagedown", "scroll_transcript_page_down", "scroll down"),
            Binding("home", "scroll_transcript_home", "top", show=False),
            Binding("end", "scroll_transcript_end", "bottom", show=False),
            Binding("ctrl+d", "quit", "quit"),
            Binding("ctrl+q", "quit", "quit", show=False),
            Binding("ctrl+y", "yank_output", "copy last output"),
            Binding("f2", "terminal_mode", "raw copy mode"),
        ]

        _matches: list[tuple[str, str]] = []
        _selected: int = 0
        _history_pos: int = 0
        _last_output: str = ""
        _native_running: bool = False
        _transcript_primed: bool = False
        _activity_timer = None
        _activity_frame: int = 0
        _activity_label: str = "idle"
        _activity_progress: float = 0.0
        _activity_message_index: int = 0
        _waiting_frame: int = 0
        _last_output_at: float = 0.0
        _waiting_line_visible: bool = False
        _bridge_event = None
        _bridge_answer: str | None = None
        _bridge_options: list[str] = []
        _bridge_selected: int = 0
        _tool_input_queue = None
        _cancel_requested: bool = False
        _native_output_tail: str = ""
        _awaiting_tool_confirmation: bool = False
        _rich_line_buffer: str = ""
        _rich_partial_last_flush: float = 0.0
        _code_lang: str | None = None
        _code_lines: list[str] = []
        _last_inline_state_change: str | None = None
        _last_inline_state_change_at: float = 0.0

        _ACTIVITY_MESSAGES = _build_activity_messages()

        def __init__(self, st: _SessionState, init_input: str | None) -> None:
            super().__init__()
            self._state = st
            self._initial_input = init_input
            self._history_pos = len(history)

        def compose(self) -> ComposeResult:
            yield Static("AIMUX · decide once, then hand off cleanly", id="header")
            yield Static("", id="status")
            yield RichLog(id="transcript", highlight=True, markup=True, wrap=True, auto_scroll=True)
            yield Static("", id="waiting")
            yield _MainInput(self)
            yield Static("", id="suggestions")
            yield Static(
                "[bold cyan]↑↓[/] dropdown/history · [bold cyan]Tab/→[/] complete · "
                "[bold cyan]Enter[/] run · mouse wheel scroll · [bold cyan]Shift+drag[/] select/copy · [bold cyan]Esc[/] cancel · [bold cyan]Ctrl+D[/] quit",
                id="hint",
            )

        def on_mount(self) -> None:
            self._refresh_status()
            self._prime_transcript_bottom()
            self._log("[bold cyan]AIMUX is ready.[/]")
            self._log("[dim]Type the task once. AIMUX chooses the workflow/model, shows one decision point, then opens Claude Code or OpenCode only for execution.[/]")
            self._log("[dim]Useful: /mode auto for guided plans · /model <name> to force · /dry-run <task> to preview · /help for commands.[/]")
            self.query_one(Input).focus()
            if self._initial_input:
                value = self._initial_input
                self._initial_input = None
                self.call_after_refresh(lambda v=value: self._process(v))

        def _prime_transcript_bottom(self) -> None:
            """Pad the empty transcript so first messages appear near input."""
            if self._transcript_primed:
                return
            self._transcript_primed = True
            try:
                transcript = self.query_one("#transcript", RichLog)
                blank_rows = max(0, transcript.size.height - 7)
                for _ in range(blank_rows):
                    transcript.write(" ")
            except Exception:
                pass

        def _refresh_status(self) -> None:
            s = self._state
            routing_strategy = s.mode or routing_config(s.config).get("mode", "balanced")
            model = s.model_override or "auto"
            refine = s.refinement_mode or refinement_config(s.config).get("mode", "auto")
            orch = s.orchestration or ORCHESTRATION_DEFAULT
            cwd_label = str(_mono.PROJECT_ROOT)
            if len(cwd_label) > 60:
                cwd_label = "…" + cwd_label[-59:]
            self.query_one("#status", Static).update(
                f"mode: [cyan]{orch}[/]   routing: [cyan]{routing_strategy}[/]   "
                f"model: [cyan]{model}[/]   refine: [cyan]{refine}[/]   cwd: [dim]{cwd_label}[/]"
            )

        def _set_activity(self, label: str) -> None:
            self._activity_label = label
            self._refresh_status()

        def _tick_activity(self) -> None:
            if not self._native_running:
                return
            self._activity_frame += 1
            if self._bridge_event is None and self._activity_frame % 24 == 0:
                self._activity_message_index = (self._activity_message_index + 1) % len(self._ACTIVITY_MESSAGES)
                self._activity_label = self._ACTIVITY_MESSAGES[self._activity_message_index]
            if self._bridge_event is None:
                self._show_waiting_line()
            self._flush_rich_partial_if_stale()
            self._refresh_status()

        def _show_waiting_line(self) -> None:
            frames = (
                ".  ", ".. ", "...", " ..", "  .", "   ",
            )
            self._waiting_frame = (self._waiting_frame + 1) % len(frames)
            frame = frames[self._waiting_frame]
            msg = self._ACTIVITY_MESSAGES[self._activity_message_index]
            self._waiting_line_visible = True
            try:
                waiting = self.query_one("#waiting", Static)
                waiting.display = True
                try:
                    waiting.styles.display = "block"
                except Exception:
                    pass
                line = f"{frame} {msg}  Esc cancels"
                width = max(40, getattr(waiting.size, "width", 0) or 0)
                waiting.update(f"[bold cyan]{frame}[/] [dim]{msg}[/]  [yellow]Esc cancels[/]{' ' * max(0, width - len(line))}")
            except Exception:
                pass

        def _hide_waiting_line(self) -> None:
            self._waiting_line_visible = False
            try:
                waiting = self.query_one("#waiting", Static)
                waiting.update("")
                waiting.display = False
                try:
                    waiting.styles.display = "none"
                except Exception:
                    pass
            except Exception:
                pass

        def _update_progress_bar(self, value: float, *, visible: bool) -> None:
            return

        def _log(self, msg: str) -> None:
            try:
                self.query_one("#transcript", RichLog).write(msg)
            except Exception:
                pass

        def _write_output_line(self, line: str) -> None:
            try:
                from rich.syntax import Syntax
                from rich.text import Text
            except Exception:
                self._log(line)
                return
            log = self.query_one("#transcript", RichLog)
            stripped = line.strip()
            if stripped.startswith("```"):
                if self._code_lang is None:
                    self._code_lang = stripped.removeprefix("```").strip() or "text"
                    self._code_lines = []
                    return
                code = "\n".join(self._code_lines).rstrip("\n")
                log.write(Syntax(code or " ", self._code_lang or "text", theme="monokai", word_wrap=True))
                self._code_lang = None
                self._code_lines = []
                return
            if self._code_lang is not None:
                self._code_lines.append(line)
                return
            if stripped.startswith("#"):
                level = len(stripped) - len(stripped.lstrip("#"))
                title = stripped[level:].strip()
                log.write(Text(title, style="bold bright_cyan" if level <= 2 else "bold cyan"))
                return
            if stripped.endswith("?"):
                log.write(Text(line, style="bold yellow"))
                return
            lowered = stripped.lower()
            if lowered.startswith(("question:", "questions:", "clarification:", "clarifications:", "note:", "warning:")):
                log.write(Text(line, style="bold yellow" if "question" in lowered or "clarification" in lowered else "italic bright_blue"))
                return
            if stripped.startswith(("- ", "* ", "• ")):
                log.write(Text(line, style="bright_white"))
                return
            log.write(Text.from_ansi(line))

        def _write_rich_output(self, text: str) -> None:
            if not text:
                return
            self._rich_line_buffer += text
            while "\n" in self._rich_line_buffer:
                line, self._rich_line_buffer = self._rich_line_buffer.split("\n", 1)
                self._write_output_line(line)
                self._rich_partial_last_flush = time.time()
            if (
                self._native_running
                and self._code_lang is None
                and self._rich_line_buffer
                and len(self._rich_line_buffer) >= 96
            ):
                # Live model streams often arrive without newlines. Flush a
                # readable chunk rather than holding everything until the end.
                chunk = self._rich_line_buffer
                self._rich_line_buffer = ""
                self._write_output_line(chunk)
                self._rich_partial_last_flush = time.time()
            if self._rich_line_buffer and not self._native_running:
                line = self._rich_line_buffer
                self._rich_line_buffer = ""
                self._write_output_line(line)

        def _flush_rich_partial_if_stale(self) -> None:
            if (
                self._native_running
                and self._code_lang is None
                and self._rich_line_buffer
                and time.time() - self._rich_partial_last_flush > 0.45
            ):
                line = self._rich_line_buffer
                self._rich_line_buffer = ""
                self._write_output_line(line)
                self._rich_partial_last_flush = time.time()

        def _render_matches(self) -> None:
            try:
                panel = self.query_one("#suggestions", Static)
            except Exception:
                return
            if not self._matches:
                panel.update("")
                return
            shown = self._matches[:8]
            name_w = max(len(m[0]) for m in shown)
            rows: list[str] = []
            for i, (name, desc) in enumerate(shown):
                if i == self._selected:
                    rows.append(f"[reverse bold cyan] › {name.ljust(name_w)} [/]  [dim]{desc}[/]")
                else:
                    rows.append(f"   [cyan]{name.ljust(name_w)}[/]  [dim]{desc}[/]")
            if len(self._matches) > 8:
                rows.append(f"   [dim]… and {len(self._matches) - 8} more[/]")
            panel.update("\n".join(rows))

        def _apply_pick(self) -> None:
            pick = self._matches[self._selected][0]
            inp = self.query_one(Input)
            inp.value = pick + " "
            try:
                inp.cursor_position = len(inp.value)
            except Exception:
                pass

        def on_input_changed(self, event) -> None:
            value = event.value or ""
            self._matches = _slash_filter(value) if value.startswith("/") else []
            self._selected = 0
            self._render_matches()

        def on_input_submitted(self, event) -> None:
            value = (event.value or "").strip()
            inp = self.query_one(Input)
            if self._bridge_event is not None:
                if self._bridge_event.is_set():
                    inp.value = ""
                    try:
                        event.stop()
                        event.prevent_default()
                    except Exception:
                        pass
                    return
                if self._bridge_options:
                    if value.isdigit() and 1 <= int(value) <= len(self._bridge_options):
                        self._bridge_selected = int(value) - 1
                    self._bridge_answer = self._bridge_options[self._bridge_selected]
                else:
                    self._bridge_answer = value
                inp.value = ""
                self._log(f"[dim]answer ❯ {self._bridge_answer or '<enter>'}[/]")
                self._bridge_event.set()
                try:
                    event.stop()
                    event.prevent_default()
                except Exception:
                    pass
                return
            if self._awaiting_tool_confirmation and value and not value.startswith("/"):
                self._awaiting_tool_confirmation = False
                inp.value = ""
                self._matches = []
                self._selected = 0
                self._process(f"/continue {value}")
                try:
                    event.stop()
                except Exception:
                    pass
                return
            if self._native_running and value and not value.startswith("/"):
                if self._tool_input_queue is not None:
                    self._tool_input_queue.put(value)
                    inp.value = ""
                    self._log(f"[dim]tool input ❯ {value}[/]")
                else:
                    self._log("[yellow]Still running. Keep editing this draft and press Enter again when the current task finishes.[/]")
                try:
                    event.stop()
                except Exception:
                    pass
                return
            self._matches = []
            self._selected = 0
            inp.value = ""
            try:
                self.query_one("#suggestions", Static).update("")
            except Exception:
                pass
            if not value:
                return
            try:
                event.stop()
            except Exception:
                pass
            self._process(value)

        # Slash commands whose output is short + text-only and which never
        # call a remote model or open another TUI. These run *inline* (no
        # suspend) — stdout is captured and piped to the RichLog transcript
        # so the user stays in the AimuxApp chrome.
        INLINE_SAFE_HEADS = {
            "/help", "/history", "/last", "/transcript", "/context", "/why",
            "/routes", "/models", "/cooldowns", "/config",
            "/mode", "/routing", "/model", "/refine", "/refine-show",
            "/yes", "/no", "/dry-run",
        }

        def _is_inline_safe(self, line: str) -> bool:
            head = line.split(maxsplit=1)[0]
            if head in self.INLINE_SAFE_HEADS:
                return True
            if head == "/cooldowns" and "clear" in line:
                return True
            # /models doctor / validate are local diagnostics, no model call
            if head == "/models" and any(t in line for t in (" doctor", " validate")):
                return True
            return False

        def _run_inline(self, line: str) -> tuple[str, str]:
            """Capture stdout/stderr from a safe dispatch and return (outcome, text)."""
            import io
            import contextlib
            from aimux.rendering.renderer import TerminalRenderer
            buf = io.StringIO()
            outcome = "continue"
            old_renderer = self._state.renderer
            self._state.renderer = TerminalRenderer(self._state.config, file=buf, width=max(80, self.size.width))
            try:
                with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                    outcome = _dispatch_line(line, self._state)
            except SystemExit as exc:
                outcome = f"exit({exc.code})"
            except Exception as exc:
                buf.write(f"\nerror: {exc}\n")
            finally:
                self._state.renderer = old_renderer
            return outcome, buf.getvalue()

        def _after_setup(self, returned_cfg) -> None:
            # SetupScreen dismissed — refresh our state from disk in case
            # the user changed routing/models/etc. in the wizard.
            try:
                self._state.config = load_config()
                self._state.renderer = get_renderer(self._state.config)
                self._refresh_status()
                self._log("[dim]   ↳ /setup closed[/]")
            except Exception:
                pass

        def _process(self, line: str) -> None:
            now = time.time()
            if _is_duplicate_inline_state_change(
                line,
                self._last_inline_state_change,
                self._last_inline_state_change_at,
                now,
            ):
                return
            self._log(f"[bold cyan]aimux ❯[/] {line}")
            if line in {"/exit", "/quit"}:
                self.exit()
                return
            if readline is not None:
                readline.add_history(line)
            # /setup is special: push the wizard as a Screen instead of
            # suspending or spawning a subprocess. Stays inside this same
            # AimuxApp event loop — no flicker, no nested Textual App.
            if line == "/setup":
                try:
                    SetupScreenCls = setup_wizard(return_classes=True)
                    if SetupScreenCls is not None:
                        self.push_screen(SetupScreenCls(self._state.config), self._after_setup)
                        return
                except Exception as exc:
                    self._log(f"[red]/setup failed to mount: {exc}[/]")
                    return
            start = time.time()
            outcome: str = "continue"

            if self._is_inline_safe(line):
                # Keep the user inside the Textual chrome. ANSI from the
                # renderer is parsed back into Rich Text and dropped into the
                # transcript widget — no terminal flicker, no Enter-to-return.
                outcome, captured = self._run_inline(line)
                # Mode/routing/refine/model changes are reflected in the status
                # bar. Avoid also printing a second confirmation block.
                quiet_state_change = line.startswith(("/mode ", "/routing ", "/refine ", "/model ", "/yes", "/no"))
                if quiet_state_change:
                    self._last_inline_state_change = line
                    self._last_inline_state_change_at = now
                if captured.strip() and not quiet_state_change:
                    self._last_output = captured.strip()
                    try:
                        self._write_rich_output(captured.rstrip("\n") + "\n")
                    except Exception:
                        self._log(captured.rstrip())
                elif quiet_state_change:
                    self._log("[dim]   ↳ updated[/]")
            elif not line.startswith("/") or line.startswith("/continue ") or line.startswith("/c "):
                self._run_native_task(line, start)
                return
            else:
                # Heavy path: real model calls, OAuth flows, nested Textual
                # apps (/setup), /init --analyze. Suspend the chrome, hand
                # the terminal to the child, prompt for Enter to come back.
                with self.suspend():
                    old_focus = os.environ.get("AIMUX_UI_FOCUS")
                    os.environ["AIMUX_UI_FOCUS"] = "1"
                    try:
                        print("\naimux handoff")
                        print("  preparing route, model and prompt in focused mode")
                        print("  you will see only the decision + tool output here\n")
                        outcome = _dispatch_line(line, self._state)
                    except KeyboardInterrupt:
                        print("\nInterrupted.")
                    except Exception as exc:
                        print(f"\naimux: command failed: {exc}")
                    finally:
                        if old_focus is None:
                            os.environ.pop("AIMUX_UI_FOCUS", None)
                        else:
                            os.environ["AIMUX_UI_FOCUS"] = old_focus
                    print()
                    try:
                        input("Press Enter to return to AIMUX ")
                    except (EOFError, KeyboardInterrupt):
                        pass

            elapsed = time.time() - start
            self._log(f"[dim]   ↳ done in {elapsed:.1f}s[/]")
            self._refresh_status()
            if outcome == "exit" or (isinstance(outcome, str) and outcome.startswith("exit")):
                self.exit()

        def _write_from_thread(self, text: str) -> None:
            if not text:
                return
            self._native_output_tail = (self._native_output_tail + text)[-4000:]
            self._last_output_at = time.time()
            self._hide_waiting_line()
            lowered = text.lower()
            if "prompt" in lowered and "refined" in lowered:
                self._set_activity("refining prompt")
            elif "model" in lowered or "launch" in lowered:
                self._set_activity("launching tool" if "launch" in lowered else "selecting model")
            elif "external output" in lowered or "opencode" in lowered or "claude" in lowered:
                self._set_activity("streaming output")
            try:
                if self._native_running:
                    self._write_native_chunk(text)
                else:
                    self._write_rich_output(text)
            except Exception:
                self._log(text.rstrip("\n"))

        def _write_native_chunk(self, text: str) -> None:
            """Write tool PTY output immediately; do not wait for Markdown lines."""
            from rich.text import Text

            log = self.query_one("#transcript", RichLog)
            normalized = text.replace("\r", "\n")
            if normalized.strip():
                stripped = normalized.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    log.write(Text(stripped, style="bold cyan"))
                elif "asks" in stripped.lower() or stripped.endswith("?"):
                    rendered = Text.from_ansi(normalized)
                    rendered.stylize("bold yellow")
                    log.write(rendered)
                elif stripped.startswith(("  1.", "  2.", "  3.", "  4.", "  5.")):
                    rendered = Text.from_ansi(normalized)
                    rendered.stylize("bright_blue")
                    log.write(rendered)
                else:
                    log.write(Text.from_ansi(normalized))

        def _native_done(self, started: float, outcome: str) -> None:
            self._native_running = False
            self._cancel_requested = False
            if self._activity_timer is not None:
                try:
                    self._activity_timer.stop()
                except Exception:
                    pass
                self._activity_timer = None
            self._activity_label = "idle"
            self._activity_progress = 0.0
            self._update_progress_bar(0, visible=False)
            self._hide_waiting_line()
            if self._rich_line_buffer:
                line = self._rich_line_buffer
                self._rich_line_buffer = ""
                self._write_output_line(line)
            if self._code_lang is not None:
                self._write_output_line("```")
            try:
                self.query_one(Input).focus()
            except Exception:
                pass
            elapsed = time.time() - started
            self._log(f"[dim]   ↳ done in {elapsed:.1f}s[/]")
            self._refresh_status()
            if outcome == "exit" or (isinstance(outcome, str) and outcome.startswith("exit")):
                self.exit()
                return
            tail = self._native_output_tail.lower()
            confirm_markers = (
                "when you confirm",
                "ready to implement",
                "please confirm",
                "confirm and i",
                "proceed?",
                "should i proceed",
                "approve",
            )
            if any(marker in tail for marker in confirm_markers):
                self._awaiting_tool_confirmation = True
                self._log("[bold yellow]Tool is waiting for confirmation.[/]")
                self._log("[dim]Type your answer in the box. AIMUX will continue the same session.[/]")

        def _run_native_task(self, line: str, started: float) -> None:
            if self._native_running:
                self._log("[yellow]Still running. Ignoring duplicate submit.[/]")
                return
            self._native_running = True
            self._cancel_requested = False
            self._native_output_tail = ""
            self._tool_input_queue = queue.Queue()
            self._activity_frame = 0
            self._waiting_frame = 0
            self._activity_message_index = 0
            self._last_output_at = time.time()
            self._hide_waiting_line()
            self._activity_progress = 0.0
            self._activity_label = self._ACTIVITY_MESSAGES[self._activity_message_index]
            self._activity_timer = self.set_interval(0.12, self._tick_activity)
            self._update_progress_bar(0, visible=False)
            self._refresh_status()
            self._log("[dim]   ↳ running inside AIMUX (native streaming); no terminal handoff[/]")

            app = self

            def ask_user(prompt: str = "") -> str:
                event = threading.Event()
                app.call_from_thread(app._begin_bridge_prompt, prompt, event)
                event.wait()
                answer = app._bridge_answer or ""
                app.call_from_thread(app._end_bridge_prompt)
                return answer

            def read_tool_input(timeout: float = 0.0) -> str | None:
                try:
                    assert app._tool_input_queue is not None
                    return app._tool_input_queue.get(timeout=timeout)
                except queue.Empty:
                    return None

            def cancel_requested() -> bool:
                return app._cancel_requested

            def write_tool_output(text: str) -> None:
                app.call_from_thread(app._write_from_thread, text)

            def ask_tool_question(question: str, options: list[str]) -> str | None:
                event = threading.Event()
                app.call_from_thread(app._begin_bridge_prompt, question, event, options)
                event.wait()
                answer = app._bridge_answer
                app.call_from_thread(app._end_bridge_prompt)
                return answer

            class StreamToLog:
                def write(self, value: str) -> int:
                    if value:
                        app.call_from_thread(app._write_from_thread, value)
                    return len(value)

                def flush(self) -> None:
                    return None

            def worker() -> None:
                import builtins
                import contextlib
                from aimux.launchers.native import set_native_cancel_provider, set_native_input_provider, set_native_output_provider, set_native_question_provider, set_native_terminal_provider

                old_native = os.environ.get("AIMUX_EMBEDDED_NATIVE")
                old_confirm = os.environ.get("AIMUX_NATIVE_AUTO_CONFIRM")
                old_focus = os.environ.get("AIMUX_UI_FOCUS")
                old_bridge = os.environ.get("AIMUX_TUI_INPUT_BRIDGE")
                os.environ["AIMUX_EMBEDDED_NATIVE"] = "1"
                os.environ.pop("AIMUX_NATIVE_AUTO_CONFIRM", None)
                os.environ["AIMUX_UI_FOCUS"] = "1"
                os.environ["AIMUX_TUI_INPUT_BRIDGE"] = "1"
                outcome = "continue"
                stream = StreamToLog()
                old_input = builtins.input
                try:
                    builtins.input = ask_user
                    set_native_cancel_provider(cancel_requested)
                    set_native_input_provider(read_tool_input)
                    set_native_output_provider(write_tool_output)
                    set_native_question_provider(ask_tool_question)
                    set_native_terminal_provider(None)
                    with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                        outcome = _dispatch_line(line, self._state)
                except KeyboardInterrupt:
                    app.call_from_thread(app._write_from_thread, "\nInterrupted.\n")
                except Exception as exc:
                    app.call_from_thread(app._write_from_thread, f"\naimux: command failed: {exc}\n")
                finally:
                    for key, old in (
                        ("AIMUX_EMBEDDED_NATIVE", old_native),
                        ("AIMUX_NATIVE_AUTO_CONFIRM", old_confirm),
                        ("AIMUX_UI_FOCUS", old_focus),
                        ("AIMUX_TUI_INPUT_BRIDGE", old_bridge),
                    ):
                        if old is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = old
                    set_native_cancel_provider(None)
                    set_native_input_provider(None)
                    set_native_output_provider(None)
                    set_native_question_provider(None)
                    set_native_terminal_provider(None)
                    builtins.input = old_input
                    app.call_from_thread(app._native_done, started, outcome)

            threading.Thread(target=worker, daemon=True).start()

        def _begin_bridge_prompt(self, prompt: str, event, options: list[str] | None = None) -> None:
            self._bridge_event = event
            self._bridge_answer = None
            self._bridge_options = options or []
            self._bridge_selected = 0
            self._set_activity("waiting for your confirmation")
            label = prompt or "Confirm"
            lowered = label.lower()
            help_text = "Enter/Y = accept · n = reject"
            if "[y/n/e/r]" in lowered or "[y/n/e/r]" in lowered or "refined prompt" in lowered:
                help_text = "Enter/Y = use refined · n = use original · e = edit · r = regenerate"
            elif "decision" in lowered:
                help_text = "Enter/Y = run recommendation · n = cancel · type a mode to override"
            self._log(f"[bold yellow]{label}[/]")
            if self._bridge_options:
                self._render_bridge_options()
                help_text = "↑↓ choose · Enter sends selected option · type number to choose"
            self._log(f"[dim]{help_text}[/]")
            try:
                inp = self.query_one(Input)
                inp.placeholder = help_text
                inp.focus()
            except Exception:
                pass

        def _end_bridge_prompt(self) -> None:
            self._bridge_event = None
            self._bridge_options = []
            self._bridge_selected = 0
            try:
                self.query_one(Input).placeholder = "type a task in natural language, or /command…"
                self.query_one("#suggestions", Static).update("")
            except Exception:
                pass

        def _render_bridge_options(self) -> None:
            if not self._bridge_options:
                return
            rows: list[str] = []
            for index, option in enumerate(self._bridge_options):
                marker = "›" if index == self._bridge_selected else " "
                style = "bold reverse cyan" if index == self._bridge_selected else "bright_blue"
                rows.append(f"[{style}] {marker} {index + 1}. {option}[/]")
            try:
                self.query_one("#suggestions", Static).update("\n".join(rows))
            except Exception:
                for row in rows:
                    self._log(row)

        async def _on_key(self, event) -> None:
            if event.key == "escape" and self._native_running:
                self._cancel_requested = True
                self._set_activity("cancelling")
                self._log("[yellow]Cancel requested. Stopping active tool...[/]")
                event.stop()
                event.prevent_default()
                return
            if self._bridge_event is not None and self._bridge_options and event.key in ("up", "down"):
                if event.key == "up":
                    self._bridge_selected = (self._bridge_selected - 1) % len(self._bridge_options)
                else:
                    self._bridge_selected = (self._bridge_selected + 1) % len(self._bridge_options)
                self._render_bridge_options()
                event.stop()
                event.prevent_default()
                return
            await super()._on_key(event)

        def action_noop(self) -> None:
            pass

        def action_quit(self) -> None:
            self.exit()

        def action_terminal_mode(self) -> None:
            with self.suspend():
                print(
                    "\nTerminal mode — you can now select text with your"
                    "\nmouse and copy it with Ctrl+Shift+C / Cmd+C.\n"
                )
                try:
                    input("\nPress Enter to return to aimux ❯ ")
                except (EOFError, KeyboardInterrupt):
                    pass

        def _scroll_transcript(self, *method_names: str) -> None:
            try:
                log = self.query_one("#transcript", RichLog)
            except Exception:
                return
            for name in method_names:
                method = getattr(log, name, None)
                if callable(method):
                    try:
                        method()
                        return
                    except TypeError:
                        try:
                            method(1)
                            return
                        except Exception:
                            continue
                    except Exception:
                        continue

        def action_scroll_transcript_page_up(self) -> None:
            self._scroll_transcript("scroll_page_up", "action_scroll_page_up", "page_up")

        def action_scroll_transcript_page_down(self) -> None:
            self._scroll_transcript("scroll_page_down", "action_scroll_page_down", "page_down")

        def action_scroll_transcript_home(self) -> None:
            self._scroll_transcript("scroll_home", "action_scroll_home", "home")

        def action_scroll_transcript_end(self) -> None:
            self._scroll_transcript("scroll_end", "action_scroll_end", "end")

        def action_yank_output(self) -> None:
            if self._last_output:
                ok = _copy_to_clipboard(self._last_output)
                if ok:
                    self._log("[dim]   ↳ last output copied to clipboard[/]")
                else:
                    self._log("[red]   ↳ no clipboard tool found (install xclip, wl-clipboard, or pbcopy)[/]")
            else:
                self._log("[dim]   ↳ nothing to copy yet[/]")

    try:
        # Keep Textual mouse handling enabled for wheel/trackpad scrolling.
        # In mouse-aware terminal apps, native terminal selection is typically
        # still available with Shift+drag (or Alt+drag in some terminals).
        AimuxApp(state, initial_input).run(mouse=True)
        return True
    except Exception as exc:
        print(f"aimux: Textual chrome failed ({exc}); falling back to legacy terminal loop.")
        return False


def interactive_loop(
    mode: str | None = None,
    preferred_provider: str | None = None,
    refinement_mode: str | None = None,
    model_override: str | None = None,
    orchestration: str = ORCHESTRATION_DEFAULT,
    auto_approve: bool = False,
    no_tui: bool = False,
) -> None:
    ensure_project_layout()
    config = load_config()
    renderer = get_renderer(config)
    _install_input_history()
    _load_last_run_state()
    state = _SessionState(
        config=config,
        renderer=renderer,
        mode=mode,
        model_override=model_override,
        refinement_mode=refinement_mode,
        preferred_provider=preferred_provider,
        orchestration=orchestration,
        auto_approve=auto_approve,
    )
    initial_input = show_splash() if not no_tui else None
    # Prefer the Textual chrome; fall back to the raw-terminal loop only when
    # Textual is missing, the App fails to start, or --no-tui is set.
    if not no_tui and _aimux_textual_app(state, initial_input):
        return
    _interactive_loop_legacy(state, initial_input)




__all__ = [
    "_SessionState",
    "_aimux_textual_app",
    "_dispatch_line",
    "_interactive_loop_legacy",
    "interactive_loop",
]
