"""Setup wizard — 6-tab Textual TUI for auth/models/discover/tools/routing/diag.

Single-file extraction of the original 1173-line ``setup_wizard`` from
``_monolith``. A future pass will split the nested classes (SetupApp,
SetupScreen, ConfirmModal, _FormBase) and per-tab logic into dedicated
files under ``tui/setup/tabs/``. For now this keeps behaviour identical
and reduces the monolith line count.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono
from aimux.auth.wrappers import _get_claude_auth, _get_opencode_providers
from aimux.commands.help import print_cooldowns, print_routes
from aimux.config import load_config, save_config, tool_runtime_config
from aimux.config.tools import (
    _BUILTIN_TOOL_ENV,
    _BUILTIN_TOOL_EXTRA_ARGS,
    _extra_args_insertion_index,
    _merged_tool_env,
    _merged_tool_extra_args,
    handoff_config,
)
from aimux.constants import MODES, REFINEMENT_MODES, WORKFLOWS
from aimux.models.discovery import models_refresh, models_validate
from aimux.models.doctor import models_doctor
from aimux.models.judge import models_judge
from aimux.models.normalization import (
    _capabilities_to_text,
    _normalize_model_entry,
    _normalize_tool_entry,
)
from aimux.models.registry import as_list, humanize_model_id, load_models
from aimux.paths import AIMUX_HOME, CACHE_DIR, CONFIG_PATH, COOLDOWNS_PATH, MODELS_CACHE
from aimux.telemetry.stats import print_why
from aimux.util.text import truncate

if TYPE_CHECKING:  # pragma: no cover
    from aimux.rendering.renderer import TerminalRenderer

# Setup-wizard local constants (form field options).
_COST_TIERS = ["low", "medium", "high"]
_LATENCY_TIERS = ["fast", "medium", "slow"]
_COOLDOWN_SCOPES = ["model", "provider"]
_PROMPT_MODES = ["auto", "arg", "stdin", "temp_file", "paste_after_launch"]


def setup_wizard(renderer: TerminalRenderer | None = None, *, return_classes: bool = False):
    """Open the interactive Textual wizard (auth/models/discover/tools/routing).

    Keyboard-only by design — no buttons. Tab/Shift+Tab navigate form fields,
    bracket keys switch tabs, action letters (a/e/d/t/r/i/l/o) trigger pane
    actions. The Footer always shows the active bindings.

    When ``return_classes`` is True, the function defines the wizard's classes
    and returns ``SetupScreen`` instead of running anything. AimuxApp uses this
    to push the wizard as a Screen onto its existing event loop (avoids nesting
    two Textual Apps which asyncio can't do).
    """
    if not return_classes and not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("/setup requires an interactive terminal.")
        return

    # Defensive: if called from inside a Textual app *other than* AimuxApp
    # (which intercepts /setup before us), we'd deadlock on a nested
    # asyncio.run(). Delegate to a subprocess.
    if not return_classes:
        import asyncio as _asyncio
        try:
            _asyncio.get_running_loop()
            in_running_loop = True
        except RuntimeError:
            in_running_loop = False
        if in_running_loop:
            try:
                subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), "setup"],
                    check=False,
                )
            except Exception as exc:
                print(f"/setup: failed to spawn subprocess: {exc}")
            return

    try:
        from textual.app import App, ComposeResult
        from textual.binding import Binding
        from textual.containers import Container, Horizontal, Vertical, VerticalScroll
        from textual.screen import ModalScreen
        from textual.widgets import (
            ContentSwitcher, DataTable, Footer, Input, Label,
            Select, Static, Switch,
        )
    except ImportError:
        print("/setup requires the textual package. Run: pip install textual")
        return

    initial_config = load_config()

    SECTIONS: list[tuple[str, str]] = [
        ("auth", "Auth"),
        ("models", "Models"),
        ("discover", "Discover"),
        ("tools", "Tools"),
        ("routing", "Routing"),
        ("diag", "Diag"),
    ]

    def _load_discoverable(cfg: dict) -> list[dict]:
        """Return models in cache/models.json not already in config['models']."""
        if not MODELS_CACHE.exists():
            return []
        try:
            cache = json.loads(MODELS_CACHE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        existing = {
            (m.get("tool"), m.get("tool_model_id") or m.get("cli_model_arg_value"))
            for m in (cfg.get("models") or [])
        }
        out: list[dict] = []
        for tool_id, info in (cache.get("sources") or {}).items():
            for entry in (info.get("models") or []):
                key = (tool_id, entry.get("tool_model_id") or entry.get("cli_model_arg_value"))
                if key in existing:
                    continue
                out.append({
                    "tool": tool_id,
                    "provider": entry.get("provider") or tool_id,
                    "display_name": entry.get("display_name") or "",
                    "tool_model_id": entry.get("tool_model_id") or "",
                    "cli_model_arg_value": entry.get("cli_model_arg_value") or "",
                    "cost_tier": entry.get("cost_tier"),
                    "latency_tier": entry.get("latency_tier"),
                    "capabilities": entry.get("capabilities"),
                    "context_window": entry.get("context_window"),
                    "priority": entry.get("priority"),
                })
        return out

    # Keyword → score table. Positive = stronger/more expensive, negative = smaller/cheaper.
    _MODEL_NAME_SCORE_KEYWORDS: list[tuple[str, int]] = [
        # Flagship / reasoning
        ("opus", 40), ("claude-3-opus", 40), ("o3", 40), ("gpt-5", 40),
        ("o1-pro", 38), ("o1", 32), ("-r1", 32), ("deepseek-r", 32),
        ("ultra", 28), ("405b", 28), ("gemini-2.5-pro", 28), ("70b", 22),
        # Workhorse
        ("sonnet", 12), ("4o-2024", 12), ("4o", 10), ("gpt-4-turbo", 12),
        ("claude-3-5", 12), ("claude-3.5", 12), ("gpt-4-", 10),
        ("32b", 8), ("13b", 4), ("medium", 3),
        # Small / cheap
        ("haiku", -22), ("flash", -22), ("mini", -22), ("nano", -28),
        ("lite", -18), ("small", -18), ("tiny", -28),
        ("8b", -18), ("3b", -22), ("1b", -28), ("phi", -14),
        ("gpt-3.5", -10),
    ]

    def _score_model_name(token: str) -> int:
        """Heuristic 0-100 score derived from any name fragment.

        Picks the strongest matching keyword (largest absolute weight) so
        'claude-3-haiku' scores low even though 'claude' could imply mid.
        """
        n = (token or "").lower()
        score = 50
        best_kw: str | None = None
        best_pts = 0
        for kw, pts in _MODEL_NAME_SCORE_KEYWORDS:
            if kw in n and abs(pts) > abs(best_pts):
                best_pts = pts
                best_kw = kw
        if best_kw is not None:
            score += best_pts
        return max(0, min(100, score))

    def _model_name_token(m: dict) -> str:
        return " ".join(
            str(x or "")
            for x in (
                m.get("display_name"),
                m.get("tool_model_id"),
                m.get("cli_model_arg_value"),
                m.get("id"),
            )
        )

    def _rebalance_discovered_tiers(cfg: dict) -> None:
        """Re-rank every model with source='discovered' against the others.

        Splits them into thirds by name score for cost/latency/priority.
        Capabilities are left untouched — they come from the source metadata
        (opencode API or built-in aliases) or from /models judge.
        """
        models = cfg.get("models") or []
        discovered = [m for m in models if m.get("source") == "discovered"]
        if not discovered:
            return
        scored = sorted(
            ((_score_model_name(_model_name_token(m)), m) for m in discovered),
            key=lambda pair: pair[0],
            reverse=True,
        )
        n = len(scored)
        top_cut = max(1, round(n / 3))
        bot_cut = n - max(1, round(n / 3))
        if n <= 2:
            top_cut, bot_cut = 0, n
        for rank, (score, m) in enumerate(scored):
            if rank < top_cut:
                cost, lat, base = "high", "slow", 90
            elif rank >= bot_cut:
                cost, lat, base = "low", "fast", 50
            else:
                cost, lat, base = "medium", "medium", 70
            # Only overwrite tier if the model doesn't already have real metadata
            # from the source (opencode API provides actual cost tiers).
            if not m.get("cost_tier") or m.get("cost_tier") == "medium":
                m["cost_tier"] = cost
            if not m.get("latency_tier") or m.get("latency_tier") == "medium":
                m["latency_tier"] = lat
            m["priority"] = max(1, min(99, int(base + (score - 50) * 0.2)))

    def _import_one_discovered(cfg: dict, entry: dict) -> str:
        display = entry.get("display_name") or entry.get("tool_model_id") or entry.get("tool", "model")
        slug = "-".join(re.split(r"\W+", display.lower())).strip("-") or entry.get("tool", "model")
        candidate_id = f"discovered-{slug}"
        existing_ids = {m.get("id") for m in (cfg.get("models") or [])}
        final_id = candidate_id
        n = 2
        while final_id in existing_ids:
            final_id = f"{candidate_id}-{n}"
            n += 1
        # Carry over metadata from the cache entry when available; fall back to
        # sensible defaults so the router can differentiate models immediately.
        caps = entry.get("capabilities") or {
            "reasoning": 7, "coding": 7, "debugging": 7, "review": 7,
            "architecture": 7, "summarization": 7, "long_context": 7, "tool_use": 7,
        }
        caps_source = "discovered" if entry.get("capabilities") else "estimated"
        cfg.setdefault("models", []).append({
            "id": final_id,
            "display_name": display,
            "provider": entry.get("provider") or entry.get("tool"),
            "tool": entry.get("tool"),
            "cli_model_arg_value": entry.get("cli_model_arg_value") or None,
            "tool_model_id": entry.get("tool_model_id") or None,
            "enabled": False,
            "source": "discovered",
            "cost_tier": entry.get("cost_tier") or "medium",
            "latency_tier": entry.get("latency_tier") or "medium",
            "priority": entry.get("priority") or 60,
            "supports_interactive": True,
            "cooldown_scope": "provider",
            "capabilities": caps,
            "capabilities_source": caps_source,
            "context_window": entry.get("context_window"),
        })
        return final_id

    def _auth_snapshot() -> list[dict]:
        rows: list[dict] = []
        claude = _get_claude_auth()
        if claude is None:
            rows.append({"id": "anthropic", "display": "anthropic (claude)", "method": "claude CLI", "status": "missing", "detail": "claude CLI not found on PATH"})
        elif not claude.get("loggedIn"):
            rows.append({"id": "anthropic", "display": "anthropic (claude)", "method": "claude CLI", "status": "logged out", "detail": "press l to login"})
        else:
            rows.append({
                "id": "anthropic",
                "display": "anthropic (claude)",
                "method": claude.get("authMethod", "?"),
                "status": "logged in",
                "detail": f"{claude.get('subscriptionType', '?')} · {claude.get('email', '?')}",
            })
        oc = _get_opencode_providers()
        if oc is None:
            rows.append({"id": "opencode", "display": "opencode (all providers)", "method": "opencode CLI", "status": "missing", "detail": "opencode CLI not found on PATH"})
        elif not oc:
            rows.append({"id": "opencode", "display": "opencode (all providers)", "method": "opencode CLI", "status": "no providers", "detail": "press l to authenticate one"})
        else:
            for entry in oc:
                rows.append({
                    "id": entry["name"].lower().replace(" ", ""),
                    "display": f"{entry['name']} (opencode)",
                    "method": entry.get("method", "?"),
                    "status": "logged in",
                    "detail": "",
                })
        return rows

    class ConfirmModal(ModalScreen[bool]):
        BINDINGS = [
            Binding("escape", "cancel_confirm", "cancel"),
            Binding("n", "cancel_confirm", "no", show=False),
            Binding("enter", "ok_confirm", "confirm"),
            Binding("y", "ok_confirm", "yes", show=False),
        ]
        DEFAULT_CSS = """
        ConfirmModal { align: center middle; }
        #box {
            background: $surface;
            border: round cyan;
            padding: 1 2;
            width: 72;
            height: auto;
        }
        #box > Label { width: 100%; }
        #hint { color: $text-disabled; padding-top: 1; text-align: center; }
        """

        def __init__(self, message: str) -> None:
            super().__init__()
            self._message = message

        def compose(self) -> ComposeResult:
            with Vertical(id="box"):
                yield Label(self._message)
                yield Label("[bold cyan]Enter[/]/[bold cyan]y[/] confirm   [bold cyan]Esc[/]/[bold cyan]n[/] cancel", id="hint")

        def action_ok_confirm(self) -> None:
            self.dismiss(True)

        def action_cancel_confirm(self) -> None:
            self.dismiss(False)

    class _FormBase(ModalScreen):
        BINDINGS = [
            Binding("escape", "cancel_form", "cancel"),
            Binding("ctrl+s", "save_form", "save"),
        ]

        def action_cancel_form(self) -> None:
            self.dismiss(None)

        def action_save_form(self) -> None:
            data = self._collect_data()
            if data is None:
                return
            self.dismiss(data)

        def _collect_data(self) -> dict | None:
            raise NotImplementedError

    class ModelEditModal(_FormBase):
        DEFAULT_CSS = """
        ModelEditModal { align: center middle; }
        #form {
            background: $surface;
            border: round cyan;
            padding: 1 2;
            width: 84;
            max-height: 90%;
        }
        #form Label { margin-top: 1; color: $text-muted; }
        #form Input, #form Select { width: 100%; }
        #title { color: cyan; text-style: bold; padding-bottom: 1; }
        #hint { color: $text-disabled; padding-top: 1; text-align: center; }
        """

        def __init__(self, model: dict[str, Any] | None, tool_choices: list[str]) -> None:
            super().__init__()
            self._model = model or {}
            self._is_new = model is None
            self._tool_choices = tool_choices or ["claude_code", "opencode"]

        def compose(self) -> ComposeResult:
            m = self._model
            title = "▶ Add model" if self._is_new else f"▶ Edit model — {m.get('id', '')}"
            with VerticalScroll(id="form"):
                yield Label(title, id="title")
                yield Label("id (unique key)")
                yield Input(value=m.get("id", ""), id="f_id", disabled=not self._is_new)
                yield Label("display name")
                yield Input(value=m.get("display_name", ""), id="f_name")
                yield Label("provider (anthropic, openai, ...)")
                yield Input(value=m.get("provider", ""), id="f_provider")
                yield Label("tool (which configured tool drives it)")
                yield Select(options=[(t, t) for t in self._tool_choices], value=m.get("tool") or self._tool_choices[0], allow_blank=False, id="f_tool")
                yield Label("cli model arg value (passed after --model)")
                yield Input(value=m.get("cli_model_arg_value", ""), id="f_cli_arg")
                yield Label("tool_model_id (the tool's internal id; often same as above)")
                yield Input(value=m.get("tool_model_id", ""), id="f_tool_mid")
                yield Label("priority (0-100, higher = preferred)")
                yield Input(value=str(m.get("priority", 50)), id="f_priority")
                yield Label("cost tier")
                yield Select(options=[(t, t) for t in _COST_TIERS], value=m.get("cost_tier", "medium"), allow_blank=False, id="f_cost")
                yield Label("latency tier")
                yield Select(options=[(t, t) for t in _LATENCY_TIERS], value=m.get("latency_tier", "medium"), allow_blank=False, id="f_lat")
                yield Label("cooldown scope")
                yield Select(options=[(t, t) for t in _COOLDOWN_SCOPES], value=m.get("cooldown_scope", "provider"), allow_blank=False, id="f_scope")
                yield Label("context window (optional, integer)")
                yield Input(value=str(m.get("context_window", "")), id="f_cw")
                yield Label("capabilities (name:score, e.g. coding:8, reasoning:7)")
                yield Input(value=_capabilities_to_text(m.get("capabilities")), id="f_caps")
                yield Label("enabled")
                yield Switch(value=bool(m.get("enabled", True)), id="f_enabled")
                yield Label("supports interactive")
                yield Switch(value=bool(m.get("supports_interactive", True)), id="f_interactive")
                yield Label("[bold cyan]Ctrl+S[/] save · [bold cyan]Esc[/] cancel · [bold cyan]Tab[/] next field", id="hint")

        def _collect_data(self) -> dict | None:
            data = {
                "id": self.query_one("#f_id", Input).value,
                "display_name": self.query_one("#f_name", Input).value,
                "provider": self.query_one("#f_provider", Input).value,
                "tool": self.query_one("#f_tool", Select).value,
                "cli_model_arg_value": self.query_one("#f_cli_arg", Input).value,
                "tool_model_id": self.query_one("#f_tool_mid", Input).value,
                "priority": self.query_one("#f_priority", Input).value,
                "cost_tier": self.query_one("#f_cost", Select).value,
                "latency_tier": self.query_one("#f_lat", Select).value,
                "cooldown_scope": self.query_one("#f_scope", Select).value,
                "context_window": self.query_one("#f_cw", Input).value,
                "capabilities_raw": self.query_one("#f_caps", Input).value,
                "enabled": self.query_one("#f_enabled", Switch).value,
                "supports_interactive": self.query_one("#f_interactive", Switch).value,
            }
            if not (data["id"] or "").strip():
                self.notify("id is required", severity="error")
                return None
            return data

    class ModelsPane(Container):
        BINDINGS = [
            Binding("a", "add", "add"),
            Binding("e", "edit", "edit"),
            Binding("enter", "edit", "edit", show=False),
            Binding("d", "remove", "delete"),
            Binding("delete", "remove", "delete", show=False),
            Binding("t", "toggle", "toggle"),
            Binding("space", "toggle", "toggle", show=False),
            Binding("b", "rebalance", "rebalance tiers"),
        ]

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="models")
            self._app = app_ref

        def compose(self) -> ComposeResult:
            yield Static(
                "[bold cyan]Configured models[/]   "
                "[dim]Models the router can choose from. Discover more in the Discover tab.[/]",
                classes="pane_hint",
            )
            yield DataTable(id="models_table", cursor_type="row", zebra_stripes=True)

        def on_mount(self) -> None:
            table = self.query_one("#models_table", DataTable)
            table.add_columns("id", "name", "provider", "tool", "on", "cost", "lat", "pri")
            self._refresh()

        def _refresh(self) -> None:
            table = self.query_one("#models_table", DataTable)
            cursor = table.cursor_row if table.row_count else 0
            table.clear()
            for entry in (self._app.cfg.get("models") or []):
                table.add_row(
                    str(entry.get("id", "")),
                    str(entry.get("display_name", "")),
                    str(entry.get("provider", "")),
                    str(entry.get("tool", "")),
                    "✓" if entry.get("enabled", True) else "·",
                    str(entry.get("cost_tier", "")),
                    str(entry.get("latency_tier", "")),
                    str(entry.get("priority", "")),
                )
            if table.row_count:
                table.move_cursor(row=min(cursor, table.row_count - 1))

        def _selected_index(self) -> int | None:
            table = self.query_one("#models_table", DataTable)
            return table.cursor_row if table.row_count > 0 else None

        def _tool_choices(self) -> list[str]:
            tools = list((self._app.cfg.get("tools") or {}).keys())
            if not tools:
                tools = ["claude_code", "opencode"]
            return tools

        def action_add(self) -> None:
            models = self._app.cfg.setdefault("models", [])
            def after_add(data: dict | None) -> None:
                if not data:
                    return
                entry = _normalize_model_entry(data)
                if any(m.get("id") == entry["id"] for m in models):
                    self.notify(f"id '{entry['id']}' already exists", severity="error")
                    return
                models.append(entry)
                self._app.persist()
                self._refresh()
                self.notify(f"Added {entry['id']}")
            self.app.push_screen(ModelEditModal(None, self._tool_choices()), after_add)

        def action_edit(self) -> None:
            idx = self._selected_index()
            if idx is None:
                return
            models = self._app.cfg.setdefault("models", [])
            current = models[idx]
            def after_edit(data: dict | None, idx=idx) -> None:
                if not data:
                    return
                models[idx] = _normalize_model_entry(data, existing=current)
                self._app.persist()
                self._refresh()
                self.notify(f"Saved {models[idx].get('id')}")
            self.app.push_screen(ModelEditModal(current, self._tool_choices()), after_edit)

        def action_toggle(self) -> None:
            idx = self._selected_index()
            if idx is None:
                return
            models = self._app.cfg.setdefault("models", [])
            models[idx]["enabled"] = not bool(models[idx].get("enabled", True))
            self._app.persist()
            self._refresh()

        def action_remove(self) -> None:
            idx = self._selected_index()
            if idx is None:
                return
            models = self._app.cfg.setdefault("models", [])
            mid = models[idx].get("id", "?")
            def after_confirm(ok: bool, idx=idx, mid=mid) -> None:
                if not ok:
                    return
                del models[idx]
                self._app.persist()
                self._refresh()
                self.notify(f"Removed {mid}")
            self.app.push_screen(ConfirmModal(f"Delete model '{mid}'?"), after_confirm)

        def action_rebalance(self) -> None:
            discovered_n = sum(
                1 for m in (self._app.cfg.get("models") or [])
                if m.get("source") == "discovered"
            )
            if discovered_n == 0:
                self.notify("Nothing to rebalance — no discovered models", severity="warning")
                return
            _rebalance_discovered_tiers(self._app.cfg)
            self._app.persist()
            self._refresh()
            self.notify(f"Rebalanced cost/lat/priority across {discovered_n} discovered model(s)")

    class ToolEditModal(_FormBase):
        DEFAULT_CSS = """
        ToolEditModal { align: center middle; }
        #form {
            background: $surface;
            border: round cyan;
            padding: 1 2;
            width: 84;
            max-height: 90%;
        }
        #form Label { margin-top: 1; color: $text-muted; }
        #form Input, #form Select { width: 100%; }
        #title { color: cyan; text-style: bold; padding-bottom: 1; }
        #hint { color: $text-disabled; padding-top: 1; text-align: center; }
        """

        def __init__(self, tool_id: str | None, tool: dict[str, Any] | None) -> None:
            super().__init__()
            self._tool_id = tool_id
            self._tool = tool or {}
            self._is_new = tool is None

        def compose(self) -> ComposeResult:
            t = self._tool
            title = "▶ Add tool" if self._is_new else f"▶ Edit tool — {self._tool_id}"
            with VerticalScroll(id="form"):
                yield Label(title, id="title")
                yield Label("id (unique key, used by models' `tool:` field)")
                yield Input(value=self._tool_id or "", id="t_id", disabled=not self._is_new)
                yield Label("command (e.g. 'claude' for interactive TUI, or 'claude -p' for one-shot)")
                yield Input(value=t.get("command", ""), id="t_cmd")
                yield Label("oneshot_command  (used by refiner/judge/init — typical: 'claude -p' or 'opencode run')")
                yield Input(value=t.get("oneshot_command", ""), id="t_oneshot")
                yield Label("prompt mode  (paste_after_launch = TUI + auto-paste; arg = pass on CLI)")
                yield Select(options=[(m, m) for m in _PROMPT_MODES], value=t.get("prompt_mode", "auto"), allow_blank=False, id="t_mode")
                yield Label("paste delay ms  (ms to wait after launch before pasting; only used when prompt_mode = paste_after_launch)")
                yield Input(value=str(t.get("paste_delay_ms", 1500)), id="t_paste_ms")
                yield Label("submit after paste  (send a newline after the paste — auto-submits in most TUIs)")
                yield Switch(value=bool(t.get("submit_after_paste", True)), id="t_submit_after")
                yield Label("model arg (e.g. --model)")
                yield Input(value=t.get("model_arg", "--model"), id="t_model_arg")
                yield Label("continue arg (e.g. -c)")
                yield Input(value=t.get("continue_arg", "-c"), id="t_cont_arg")
                yield Label("enabled")
                yield Switch(value=bool(t.get("enabled", True)), id="t_enabled")
                yield Label("supports prompt arg  (set false when prompt_mode is paste_after_launch)")
                yield Switch(value=bool(t.get("supports_prompt_arg", True)), id="t_sup_prompt")
                yield Label("supports continue")
                yield Switch(value=bool(t.get("supports_continue", True)), id="t_sup_cont")
                yield Label("[bold cyan]Ctrl+S[/] save · [bold cyan]Esc[/] cancel · [bold cyan]Tab[/] next field", id="hint")

        def _collect_data(self) -> dict | None:
            data = {
                "id": self.query_one("#t_id", Input).value,
                "command": self.query_one("#t_cmd", Input).value,
                "oneshot_command": self.query_one("#t_oneshot", Input).value,
                "prompt_mode": self.query_one("#t_mode", Select).value,
                "paste_delay_ms": self.query_one("#t_paste_ms", Input).value,
                "submit_after_paste": self.query_one("#t_submit_after", Switch).value,
                "model_arg": self.query_one("#t_model_arg", Input).value,
                "continue_arg": self.query_one("#t_cont_arg", Input).value,
                "enabled": self.query_one("#t_enabled", Switch).value,
                "supports_prompt_arg": self.query_one("#t_sup_prompt", Switch).value,
                "supports_continue": self.query_one("#t_sup_cont", Switch).value,
            }
            if not (data["id"] or "").strip():
                self.notify("id is required", severity="error")
                return None
            if not (data["command"] or "").strip():
                self.notify("command is required", severity="error")
                return None
            return data

    class AuthPane(Container):
        BINDINGS = [
            Binding("l", "login", "login"),
            Binding("o", "logout", "logout"),
            Binding("r", "refresh_auth", "refresh status"),
        ]

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="auth")
            self._app = app_ref
            self._rows: list[dict] = []

        def compose(self) -> ComposeResult:
            yield Static(
                "[bold cyan]Authentication[/]   "
                "[dim]Login delegates to claude/opencode CLIs — they store the credentials.[/]",
                classes="pane_hint",
            )
            yield DataTable(id="auth_table", cursor_type="row", zebra_stripes=True)

        def on_mount(self) -> None:
            table = self.query_one("#auth_table", DataTable)
            table.add_columns("provider", "method", "status", "detail")
            self._refresh()

        def _refresh(self) -> None:
            table = self.query_one("#auth_table", DataTable)
            cursor = table.cursor_row if table.row_count else 0
            table.clear()
            self._rows = _auth_snapshot()
            for row in self._rows:
                table.add_row(row["display"], row["method"], row["status"], row["detail"])
            if table.row_count:
                table.move_cursor(row=min(cursor, table.row_count - 1))

        def _selected_row(self) -> dict | None:
            table = self.query_one("#auth_table", DataTable)
            if table.row_count == 0:
                return None
            idx = table.cursor_row
            if 0 <= idx < len(self._rows):
                return self._rows[idx]
            return None

        def _run_external(self, argv: list[str]) -> int:
            with self.app.suspend():
                print(f"\n$ {' '.join(shlex.quote(a) for a in argv)}\n")
                rc = _run_inherit(argv)
                input("\nPress Enter to return to /setup...")
                return rc

        def action_login(self) -> None:
            row = self._selected_row()
            if not row:
                return
            argv = ["claude", "auth", "login"] if row["id"] in {"anthropic", "claude"} else ["opencode", "providers", "login"]
            rc = self._run_external(argv)
            self._refresh()
            if rc == 0:
                self.notify(f"Login flow complete for {row['display']}")
            else:
                self.notify(f"Login exited with {rc}", severity="error")

        def action_logout(self) -> None:
            row = self._selected_row()
            if not row:
                return
            argv = ["claude", "auth", "logout"] if row["id"] in {"anthropic", "claude"} else ["opencode", "providers", "logout"]
            rc = self._run_external(argv)
            self._refresh()
            if rc == 0:
                self.notify(f"Logged out from {row['display']}")
            else:
                self.notify(f"Logout exited with {rc}", severity="error")

        def action_refresh_auth(self) -> None:
            self._refresh()
            self.notify("Auth status refreshed")

    class DiscoverPane(Container):
        BINDINGS = [
            Binding("r", "refresh_discover", "refresh from tools"),
            Binding("enter", "import_one", "import", show=False),
            Binding("shift+i", "import_all", "import all", priority=True),
            Binding("i", "import_one", "import"),
            Binding("j", "judge", "judge new"),
        ]

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="discover")
            self._app = app_ref
            self._rows: list[dict] = []

        def compose(self) -> ComposeResult:
            yield Static(
                "[bold cyan]Discoverable models[/]   "
                "[dim]r refreshes the cache by asking authenticated tools. i imports the selected, Shift+I all.[/]",
                classes="pane_hint",
            )
            yield DataTable(id="discover_table", cursor_type="row", zebra_stripes=True)

        def on_mount(self) -> None:
            table = self.query_one("#discover_table", DataTable)
            table.add_columns("tool", "provider", "display name", "tool_model_id", "cli arg")
            self._refresh()

        def _refresh(self) -> None:
            table = self.query_one("#discover_table", DataTable)
            cursor = table.cursor_row if table.row_count else 0
            table.clear()
            self._rows = _load_discoverable(self._app.cfg)
            for row in self._rows:
                table.add_row(row["tool"], row["provider"], row["display_name"], row["tool_model_id"], row["cli_model_arg_value"])
            if table.row_count:
                table.move_cursor(row=min(cursor, table.row_count - 1))

        def _selected_row(self) -> dict | None:
            table = self.query_one("#discover_table", DataTable)
            if table.row_count == 0:
                return None
            idx = table.cursor_row
            if 0 <= idx < len(self._rows):
                return self._rows[idx]
            return None

        def action_refresh_discover(self) -> None:
            with self.app.suspend():
                print("\nRefreshing models from configured tools...\n")
                try:
                    models_refresh()
                except Exception as exc:
                    print(f"refresh failed: {exc}")
                input("\nPress Enter to return to /setup...")
            self._refresh()
            self.notify(f"Cache refreshed ({len(self._rows)} new models)")

        def action_import_one(self) -> None:
            row = self._selected_row()
            if not row:
                self.notify("Nothing to import — press r to refresh first", severity="warning")
                return
            mid = _import_one_discovered(self._app.cfg, row)
            _rebalance_discovered_tiers(self._app.cfg)
            self._app.persist()
            self._refresh()
            self.notify(f"Imported as {mid} · tiers rebalanced across all discovered models")

        def action_import_all(self) -> None:
            count = 0
            for row in list(self._rows):
                _import_one_discovered(self._app.cfg, row)
                count += 1
            if count:
                _rebalance_discovered_tiers(self._app.cfg)
                self._app.persist()
                self._refresh()
                self.notify(f"Imported {count} model(s) · tiers ranked relative to each other")
            else:
                self.notify("Nothing to import", severity="warning")

        def action_judge(self) -> None:
            with self.app.suspend():
                print("\nJudging discovered models (may take a while)...\n")
                try:
                    models_judge(force=False)
                except Exception as exc:
                    print(f"judge failed: {exc}")
                input("\nPress Enter to return to /setup...")
            # config['models'] may have updated capabilities — reload from disk
            self._app.cfg = load_config()
            self.notify("Judging done — capabilities updated")

    class ToolsPane(Container):
        BINDINGS = [
            Binding("a", "add", "add"),
            Binding("e", "edit", "edit"),
            Binding("enter", "edit", "edit", show=False),
            Binding("d", "remove", "delete"),
            Binding("delete", "remove", "delete", show=False),
            Binding("t", "toggle", "toggle"),
            Binding("space", "toggle", "toggle", show=False),
        ]

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="tools")
            self._app = app_ref
            self._row_keys: list[str] = []

        def compose(self) -> ComposeResult:
            yield Static(
                "[bold cyan]External tools[/]   "
                "[dim]The CLI tools the router can launch — claude, opencode, or your own.[/]",
                classes="pane_hint",
            )
            yield DataTable(id="tools_table", cursor_type="row", zebra_stripes=True)

        def on_mount(self) -> None:
            table = self.query_one("#tools_table", DataTable)
            table.add_columns("id", "command", "on", "prompt_mode", "model_arg", "continue_arg")
            self._refresh()

        def _refresh(self) -> None:
            table = self.query_one("#tools_table", DataTable)
            cursor = table.cursor_row if table.row_count else 0
            table.clear()
            self._row_keys = []
            tools = self._app.cfg.get("tools") or {}
            for tid, entry in tools.items():
                self._row_keys.append(tid)
                table.add_row(
                    str(tid),
                    str(entry.get("command", "")),
                    "✓" if entry.get("enabled", True) else "·",
                    str(entry.get("prompt_mode", "auto")),
                    str(entry.get("model_arg", "")),
                    str(entry.get("continue_arg", "")),
                )
            if table.row_count:
                table.move_cursor(row=min(cursor, table.row_count - 1))

        def _selected_id(self) -> str | None:
            table = self.query_one("#tools_table", DataTable)
            if table.row_count == 0:
                return None
            idx = table.cursor_row
            if 0 <= idx < len(self._row_keys):
                return self._row_keys[idx]
            return None

        def action_add(self) -> None:
            tools = self._app.cfg.setdefault("tools", {})
            def after_add(data: dict | None) -> None:
                if not data:
                    return
                tid, entry = _normalize_tool_entry(data)
                if tid in tools:
                    self.notify(f"tool '{tid}' already exists", severity="error")
                    return
                tools[tid] = entry
                self._app.cfg.setdefault("tool_commands", {})[tid] = entry.get("command", "")
                self._app.persist()
                self._refresh()
                self.notify(f"Added tool {tid}")
            self.app.push_screen(ToolEditModal(None, None), after_add)

        def action_edit(self) -> None:
            tid = self._selected_id()
            if tid is None:
                return
            tools = self._app.cfg.setdefault("tools", {})
            current = tools.get(tid) or {}
            def after_edit(data: dict | None, tid=tid) -> None:
                if not data:
                    return
                _, entry = _normalize_tool_entry(data, existing=current)
                tools[tid] = entry
                self._app.cfg.setdefault("tool_commands", {})[tid] = entry.get("command", "")
                self._app.persist()
                self._refresh()
                self.notify(f"Saved {tid}")
            self.app.push_screen(ToolEditModal(tid, current), after_edit)

        def action_toggle(self) -> None:
            tid = self._selected_id()
            if tid is None:
                return
            tools = self._app.cfg.setdefault("tools", {})
            entry = tools.get(tid) or {}
            entry["enabled"] = not bool(entry.get("enabled", True))
            tools[tid] = entry
            self._app.persist()
            self._refresh()

        def action_remove(self) -> None:
            tid = self._selected_id()
            if tid is None:
                return
            in_use = [m.get("id") for m in (self._app.cfg.get("models") or []) if m.get("tool") == tid]
            msg = f"Delete tool '{tid}'?"
            if in_use:
                msg += f"\n\n[bold yellow]Warning:[/] {len(in_use)} model(s) reference this tool:\n  " + ", ".join(filter(None, in_use))
            def after_confirm(ok: bool, tid=tid) -> None:
                if not ok:
                    return
                tools = self._app.cfg.setdefault("tools", {})
                tools.pop(tid, None)
                (self._app.cfg.get("tool_commands") or {}).pop(tid, None)
                self._app.persist()
                self._refresh()
                self.notify(f"Removed {tid}")
            self.app.push_screen(ConfirmModal(msg), after_confirm)

    class RoutingPane(Container):
        BINDINGS = [
            Binding("ctrl+s", "save_routing", "save"),
            Binding("shift+r", "reset_routing", "reset"),
        ]
        DEFAULT_CSS = """
        RoutingPane #routing_form {
            padding: 1 2;
            width: 100%;
            max-width: 90;
            height: 1fr;
        }
        RoutingPane #routing_form Label { margin-top: 1; color: $text-muted; }
        RoutingPane #routing_form Input,
        RoutingPane #routing_form Select { width: 100%; }
        """

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="routing")
            self._app = app_ref

        def compose(self) -> ComposeResult:
            cfg = self._app.cfg
            routing = cfg.get("routing") or {}
            yield Static(
                "[bold cyan]Routing[/]   "
                "[dim]How aimux chooses which model to run for a given task. Ctrl+S to save · Shift+R to reset.[/]",
                classes="pane_hint",
            )
            with VerticalScroll(id="routing_form"):
                yield Label("default_mode (used when no /mode override is active)")
                yield Select(options=[(m, m) for m in MODES], value=cfg.get("default_mode", "balanced"), allow_blank=False, id="r_default_mode")
                yield Label("routing.mode (the active mode for this session by default)")
                yield Select(options=[(m, m) for m in MODES], value=routing.get("mode", "balanced"), allow_blank=False, id="r_mode")
                yield Label("routing.max_attempts (how many models to try before giving up)")
                yield Input(value=str(routing.get("max_attempts", 3)), id="r_max_attempts")
                yield Label("prefer_different_provider_on_fallback")
                yield Switch(value=bool(routing.get("prefer_different_provider_on_fallback", True)), id="r_prefer_diff")
                yield Label("allow_fallback_from_forced_model")
                yield Switch(value=bool(routing.get("allow_fallback_from_forced_model", True)), id="r_allow_fallback")

        def action_save_routing(self) -> None:
            try:
                max_attempts = int(self.query_one("#r_max_attempts", Input).value or 3)
            except ValueError:
                self.notify("max_attempts must be an integer", severity="error")
                return
            if max_attempts < 1:
                self.notify("max_attempts must be >= 1", severity="error")
                return
            cfg = self._app.cfg
            cfg["default_mode"] = self.query_one("#r_default_mode", Select).value
            routing = cfg.setdefault("routing", {})
            routing["mode"] = self.query_one("#r_mode", Select).value
            routing["max_attempts"] = max_attempts
            routing["prefer_different_provider_on_fallback"] = self.query_one("#r_prefer_diff", Switch).value
            routing["allow_fallback_from_forced_model"] = self.query_one("#r_allow_fallback", Switch).value
            self._app.persist()
            self.notify("Routing saved")

        def action_reset_routing(self) -> None:
            cfg = self._app.cfg
            cfg["default_mode"] = "balanced"
            cfg["routing"] = {
                "mode": "balanced",
                "max_attempts": 3,
                "prefer_different_provider_on_fallback": True,
                "allow_fallback_from_forced_model": True,
            }
            self._app.persist()
            self.query_one("#r_default_mode", Select).value = "balanced"
            self.query_one("#r_mode", Select).value = "balanced"
            self.query_one("#r_max_attempts", Input).value = "3"
            self.query_one("#r_prefer_diff", Switch).value = True
            self.query_one("#r_allow_fallback", Switch).value = True
            self.notify("Reset routing to defaults")

    class DiagPane(Container):
        BINDINGS = [
            Binding("d", "doctor", "doctor (resolve model CLI args)"),
            Binding("v", "validate", "validate (sanity-check)"),
            Binding("w", "why", "why (explain last selection)"),
            Binding("p", "routes", "print routing config"),
            Binding("c", "cooldowns", "cooldowns"),
        ]
        DEFAULT_CSS = """
        DiagPane #diag_body {
            padding: 1 2;
            color: $text-muted;
        }
        DiagPane #diag_body .row { padding: 0 0 1 0; }
        DiagPane #diag_body .key { color: cyan; text-style: bold; }
        """

        def __init__(self, app_ref: "SetupApp") -> None:
            super().__init__(id="diag")
            self._app = app_ref

        def compose(self) -> ComposeResult:
            yield Static(
                "[bold cyan]Diagnostics[/]   "
                "[dim]Power-user helpers. Each runs the existing command in a suspended view.[/]",
                classes="pane_hint",
            )
            with VerticalScroll(id="diag_body"):
                yield Static("[bold cyan]d[/]  doctor — show internal id, display name, and resolved CLI arg per model")
                yield Static("[bold cyan]v[/]  validate — sanity-check configured models (no paid calls)")
                yield Static("[bold cyan]w[/]  why — explain the most recent model selection")
                yield Static("[bold cyan]p[/]  routes — print workflow weights + routing config")
                yield Static("[bold cyan]c[/]  cooldowns — list active model/provider cooldowns")

        def _run_dump(self, label: str, fn) -> None:
            with self.app.suspend():
                print(f"\n=== {label} ===\n")
                try:
                    fn()
                except Exception as exc:
                    print(f"failed: {exc}")
                input("\nPress Enter to return to /setup...")

        def action_doctor(self) -> None:
            self._run_dump("models doctor", lambda: models_doctor())

        def action_validate(self) -> None:
            self._run_dump("models validate", lambda: models_validate())

        def action_why(self) -> None:
            self._run_dump("why", lambda: print_why())

        def action_routes(self) -> None:
            self._run_dump("routes", lambda: print_routes())

        def action_cooldowns(self) -> None:
            self._run_dump("cooldowns", lambda: print_cooldowns())

    class TabStrip(Static):
        def __init__(self, current: str) -> None:
            super().__init__(id="tabs")
            self._current = current
            self._refresh_label()

        def set_current(self, key: str) -> None:
            self._current = key
            self._refresh_label()

        def _refresh_label(self) -> None:
            parts: list[str] = []
            for i, (key, label) in enumerate(SECTIONS):
                num = i + 1
                if key == self._current:
                    parts.append(f"[reverse bold cyan] {num} {label} [/]")
                else:
                    parts.append(f"[dim] {num} {label} [/]")
            self.update("  ".join(parts))

    # The wizard lives in a `Screen` so it can be pushed onto the running
    # AimuxApp (no second `App.run()` ⇒ no nested asyncio loop). For standalone
    # CLI use (`aimux setup` subprocess), a thin `SetupApp` wraps it.
    from textual.screen import Screen as _Screen

    _SETUP_CSS = """
    Screen { background: $surface; }
    #title_bar {
        color: cyan;
        text-style: bold;
        content-align: center middle;
        padding: 1 0 0 0;
        height: 2;
    }
    #tabs {
        content-align: center middle;
        padding: 0 0 1 0;
        height: 2;
    }
    ContentSwitcher { height: 1fr; padding: 0 2; }
    .pane_hint { padding: 0 0 1 0; color: $text-muted; height: auto; }
    DataTable { height: 1fr; }
    Switch { padding: 0; }
    """
    _SETUP_BINDINGS = [
        Binding("q", "dismiss_setup", "quit"),
        Binding("escape", "dismiss_setup", "quit", show=False),
        Binding("right", "next_tab", "→ tab", priority=True),
        Binding("left", "prev_tab", "← tab", priority=True),
        Binding("]", "next_tab", "next tab", show=False),
        Binding("[", "prev_tab", "prev tab", show=False),
        Binding("ctrl+right", "next_tab", "next tab", show=False),
        Binding("ctrl+left", "prev_tab", "prev tab", show=False),
        Binding("1", "goto('auth')", "auth", show=False),
        Binding("2", "goto('models')", "models", show=False),
        Binding("3", "goto('discover')", "discover", show=False),
        Binding("4", "goto('tools')", "tools", show=False),
        Binding("5", "goto('routing')", "routing", show=False),
        Binding("6", "goto('diag')", "diag", show=False),
    ]

    class SetupScreen(_Screen):
        CSS = _SETUP_CSS
        BINDINGS = _SETUP_BINDINGS

        def __init__(self, cfg: dict[str, Any]) -> None:
            super().__init__()
            self.cfg = cfg
            self._current = "auth"

        def compose(self) -> ComposeResult:
            yield Static("▶ AIMUX  SETUP", id="title_bar")
            yield TabStrip(self._current)
            with ContentSwitcher(initial=self._current, id="content"):
                yield AuthPane(self)
                yield ModelsPane(self)
                yield DiscoverPane(self)
                yield ToolsPane(self)
                yield RoutingPane(self)
                yield DiagPane(self)
            yield Footer()

        def on_mount(self) -> None:
            self._focus_current_pane()

        def _focus_current_pane(self) -> None:
            """Focus a sensible first widget in the destination pane.

            Order: DataTable → Select → Switch → Input. We deliberately put
            Input LAST because Input captures ←/→ for cursor movement, which
            would defeat the App-level priority bindings for tab switching.
            Selects and Switches don't capture ←/→ when their overlay is
            closed, so tab navigation keeps working until the user explicitly
            Tabs into a text field to edit.
            """
            try:
                pane = self.query_one(f"#{self._current}", Container)
            except Exception:
                return
            for widget_cls in (DataTable, Select, Switch, Input):
                try:
                    pane.query_one(widget_cls).focus()
                    return
                except Exception:
                    continue
            try:
                pane.focus()
            except Exception:
                pass

        def _switch_to(self, key: str) -> None:
            if key == self._current:
                return
            self._current = key
            try:
                self.query_one("#content", ContentSwitcher).current = key
                self.query_one(TabStrip).set_current(key)
                try:
                    pane = self.query_one(f"#{key}", Container)
                    refresh = getattr(pane, "_refresh", None)
                    if callable(refresh):
                        refresh()
                except Exception:
                    pass
                self._focus_current_pane()
            except Exception:
                pass

        def _focused_is_editable(self) -> bool:
            f = self.app.focused
            return isinstance(f, Input)

        def action_next_tab(self) -> None:
            if self._focused_is_editable():
                self.app.focused.action_cursor_right()
                return
            keys = [k for k, _ in SECTIONS]
            i = keys.index(self._current)
            self._switch_to(keys[(i + 1) % len(keys)])

        def action_prev_tab(self) -> None:
            if self._focused_is_editable():
                self.app.focused.action_cursor_left()
                return
            keys = [k for k, _ in SECTIONS]
            i = keys.index(self._current)
            self._switch_to(keys[(i - 1) % len(keys)])

        def action_goto(self, key: str) -> None:
            if key in [k for k, _ in SECTIONS]:
                self._switch_to(key)

        def action_dismiss_setup(self) -> None:
            # Dismissing returns the (possibly-edited) config to the caller
            # who pushed us — typically AimuxApp, which will refresh state.
            self.dismiss(self.cfg)

        def persist(self) -> None:
            save_config(self.cfg)

    class SetupApp(App):
        """Standalone wrapper. AimuxApp pushes SetupScreen directly."""
        TITLE = f"AIMUX {_mono.__version__} — setup"

        def __init__(self, cfg: dict[str, Any]) -> None:
            super().__init__()
            self._cfg = cfg

        def on_mount(self) -> None:
            def _on_done(_cfg) -> None:
                self.exit()
            self.push_screen(SetupScreen(self._cfg), _on_done)

    # Return classes when caller just wants the screen (e.g. AimuxApp pushing
    # the wizard inline). Otherwise actually run the standalone App.
    if return_classes:
        return SetupScreen

    try:
        SetupApp(initial_config).run()
    except Exception as exc:
        print(f"/setup failed: {exc}")


# Splash moved to ``aimux.tui.splash``.
from aimux.tui import _ascii_splash, _rectangle, show_splash  # noqa: E402




# Smart input + textual prompt moved to ``aimux.tui.smart_input``.
from aimux.tui.smart_input import (  # noqa: E402
    _ANSI_STRIP_RE,
    _SLASH_COMMANDS,
    _highlight_match,
    _history_lines,
    _install_input_history,
    _render_smart_input,
    _slash_filter,
    _smart_input_read_key,
    smart_input,
    textual_prompt,
)




__all__ = ["setup_wizard"]
