"""Smart input with slash-command autocomplete + Textual prompt fallback."""

from __future__ import annotations

import atexit
import os
import re
import select
import sys
import termios
import tty
from typing import Any

try:
    import readline
except ImportError:
    readline = None  # type: ignore[assignment]

from aimux import _monolith as _mono
from aimux.paths import INPUT_HISTORY_PATH, SESSIONS_DIR


def _install_input_history() -> None:
    if readline is None:
        return
    try:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        readline.set_history_length(1000)
        if INPUT_HISTORY_PATH.exists():
            readline.read_history_file(str(INPUT_HISTORY_PATH))
    except OSError:
        return

    def _save() -> None:
        try:
            readline.write_history_file(str(INPUT_HISTORY_PATH))
        except OSError:
            pass

    atexit.register(_save)


_SLASH_COMMANDS: list[tuple[str, str]] = [
    ("/setup", "Open the interactive wizard (auth, models, tools, routing, diagnostics)"),
    ("/init", "Scaffold per-project context file (add --analyze to also scan the repo)"),
    ("/auth", "Show auth status; /auth login <provider>; /auth logout <provider>"),
    ("/models", "List configured models"),
    ("/models refresh", "Discover models from available tools"),
    ("/models import-discovered", "Import discovered models into config"),
    ("/models picker", "Enable, disable, and prioritize models"),
    ("/models doctor", "Inspect model/tool configuration"),
    ("/mode", "Orchestration: single|plan-then-execute|critic|consensus|auto"),
    ("/routing", "Routing strategy: cheap|balanced|strong|auto"),
    ("/model", "Force a model for this session (or /model auto to clear)"),
    ("/refine", "Set prompt refinement: on|off|preview|auto|strict"),
    ("/dry-run", "Classify and prepare prompt without launching"),
    ("/c", "Continue the last run (alias: /continue)"),
    ("/copy", "Copy last output to clipboard (TUI: Ctrl+Y)"),
    ("/no-tui", "Info on switching to raw terminal mode for better streaming"),
    ("/help", "Show available commands"),
    ("/history", "Recent runs · /history last · /history transcript · /history context [wf]"),
    ("/exit", "Exit (alias: /quit)"),
]


def _slash_filter(buffer: str) -> list[tuple[str, str]]:
    if not buffer.startswith("/"):
        return []
    query = buffer.lower()
    query_body = query[1:]
    exact: list[tuple[str, str]] = []
    starts: list[tuple[str, str]] = []
    contains: list[tuple[str, str]] = []
    for entry in _SLASH_COMMANDS:
        name = entry[0].lower()
        if name == query:
            exact.append(entry)
        elif name.startswith(query):
            starts.append(entry)
        elif query_body and query_body in name:
            contains.append(entry)
    # Preserve curated command order so common command groups (/models) appear
    # before similarly-prefixed singular commands (/mode, /model).
    return exact + starts + contains


def _smart_input_read_key() -> str:
    ch = sys.stdin.read(1)
    if not ch:
        return "eof"
    code = ord(ch)
    if code == 1:
        return "home"
    if code == 3:
        return "ctrl_c"
    if code == 4:
        return "ctrl_d"
    if code == 5:
        return "end"
    if code == 9:
        return "tab"
    if code in (10, 13):
        return "enter"
    if code in (8, 127):
        return "backspace"
    if ch == "\x1b":
        # Only the first byte after ESC needs select (to distinguish bare ESC from a sequence).
        r, _, _ = select.select([sys.stdin], [], [], 0.1)
        if not r:
            return "esc"
        nxt = sys.stdin.read(1)
        if nxt not in ("[", "O"):
            return "esc"
        # We have CSI (`[`) or SS3 (`O`). Read remaining bytes blockingly — they are already
        # in the terminal's input buffer for any well-formed sequence.
        seq = sys.stdin.read(1)
        while seq and not (seq[-1].isalpha() or seq[-1] == "~"):
            if len(seq) > 10:
                return "other"
            seq += sys.stdin.read(1)
        mapping = {
            "A": "up", "B": "down", "C": "right", "D": "left",
            "H": "home", "F": "end",
            "1~": "home", "4~": "end", "7~": "home", "8~": "end",
            "3~": "delete",
        }
        return mapping.get(seq, "other")
    if code >= 0x20:
        return ch
    return "other"


def _highlight_match(name: str, query_body: str) -> str:
    if not query_body:
        return f"\x1b[1;36m{name}\x1b[0m"
    low = name.lower()
    idx = low.find(query_body)
    if idx < 0:
        return f"\x1b[1;36m{name}\x1b[0m"
    pre = name[:idx]
    mid = name[idx:idx + len(query_body)]
    post = name[idx + len(query_body):]
    return f"\x1b[1;36m{pre}\x1b[0m\x1b[1;33m{mid}\x1b[0m\x1b[1;36m{post}\x1b[0m"


def _render_smart_input(
    prompt: str,
    buffer: str,
    cursor_offset: int,
    matches: list[tuple[str, str]],
    dropdown_cursor: int,
    prev_lines: int,
) -> int:
    sys.stdout.write("\r\x1b[K")
    sys.stdout.write(prompt + buffer[:cursor_offset])
    sys.stdout.write("\x1b[s")  # save cursor at the logical input position
    sys.stdout.write(buffer[cursor_offset:])
    query_body = buffer[1:].lower() if buffer.startswith("/") else ""
    drawn = 0
    if matches:
        max_show = min(8, len(matches))
        name_w = max(len(m[0]) for m in matches[:max_show])
        for idx, (name, desc) in enumerate(matches[:max_show]):
            mark = "▶" if idx == dropdown_cursor else " "
            highlighted = _highlight_match(name, query_body)
            pad = " " * max(0, name_w - len(name))
            desc_styled = f"\x1b[2m{desc}\x1b[0m"
            row = f"{mark} {highlighted}{pad}  {desc_styled}"
            prefix = "\n\x1b[K"
            if idx == dropdown_cursor:
                sys.stdout.write(f"{prefix}\x1b[7m{row}\x1b[0m")
            else:
                sys.stdout.write(f"{prefix}{row}")
            drawn += 1
        if len(matches) > max_show:
            sys.stdout.write(f"\n\x1b[K\x1b[2m  ... and {len(matches) - max_show} more\x1b[0m")
            drawn += 1
    for _ in range(prev_lines - drawn):
        sys.stdout.write("\n\x1b[K")
    sys.stdout.write("\x1b[u")  # restore to logical cursor
    sys.stdout.flush()
    return drawn


def _history_lines() -> list[str]:
    if readline is None:
        return []
    n = readline.get_current_history_length()
    return [readline.get_history_item(i) for i in range(1, n + 1) if readline.get_history_item(i)]


_ANSI_STRIP_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def textual_prompt(prompt_text: str) -> str:
    """Main-loop input as a Textual app.

    Matches the splash's UX:
      - borderless input, ghost-text autocomplete for slash commands
      - ↑↓ navigate the dropdown OR history (history when no slash match)
      - Tab / Right at end accept the highlighted match
      - Enter on a partial slash first accepts, second submits

    Raises EOFError on Ctrl+D with empty input, KeyboardInterrupt on Ctrl+C.
    Falls back to the legacy cbreak-mode smart_input if textual is missing.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return input(prompt_text)
    try:
        from textual.app import App, ComposeResult
        from textual.binding import Binding
        from textual.containers import Vertical
        from textual.widgets import Input, Static
    except ImportError:
        return smart_input(prompt_text)

    plain_prompt = _ANSI_STRIP_RE.sub("", prompt_text).rstrip()
    history = _history_lines()

    class _PromptInput(Input):
        def __init__(self, owner: "_PromptApp") -> None:
            super().__init__(placeholder="type a task or /command…")
            self._owner = owner

        async def _on_key(self, event) -> None:
            owner = self._owner
            key = event.key
            # Dropdown navigation (only when a slash match panel is open)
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
                # History navigation when no slash dropdown is up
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

    class _PromptApp(App):
        CSS = """
        Screen { background: $surface; height: auto; }
        #prompt_line {
            color: cyan;
            text-style: bold;
            padding: 0 0 0 1;
            height: 1;
            width: 100%;
        }
        Input {
            border: none;
            width: 100%;
        }
        #suggestions {
            width: 100%;
            height: auto;
            padding: 0 1;
            color: $text-muted;
        }
        #hint {
            color: $text-disabled;
            padding: 0 1;
            text-style: dim;
            height: 1;
        }
        """
        BINDINGS = [
            Binding("escape", "noop", "noop", show=False),
        ]

        result: str | None = None
        eof: bool = False
        cancelled: bool = False
        _matches: list[tuple[str, str]] = []
        _selected: int = 0
        _history_pos: int = 0

        def __init__(self) -> None:
            super().__init__()
            self._history_pos = len(history)

        def compose(self) -> ComposeResult:
            yield Static(plain_prompt, id="prompt_line")
            yield _PromptInput(self)
            yield Static("", id="suggestions")
            yield Static(
                "[bold cyan]↑↓[/] history/dropdown · [bold cyan]Tab/→[/] complete · [bold cyan]Enter[/] submit · [bold cyan]Ctrl+C[/] cancel",
                id="hint",
            )

        def on_mount(self) -> None:
            self.query_one(Input).focus()

        def _render_matches(self) -> None:
            panel = self.query_one("#suggestions", Static)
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
            self.result = (event.value or "").strip()
            self.exit()

        def action_noop(self) -> None:
            pass

    try:
        app = _PromptApp()
        app.run()
        line = app.result or ""
        if line and readline is not None:
            readline.add_history(line)
        return line
    except KeyboardInterrupt:
        raise
    except Exception:
        # Fall back to the raw-mode prompt on any Textual failure.
        return smart_input(prompt_text)


def smart_input(prompt: str) -> str:
    if not sys.stdin.isatty():
        return input(prompt)
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    buffer = ""
    cursor_offset = 0
    dropdown_cursor = 0
    prev_lines = 0
    history = _history_lines()
    history_pos = len(history)
    try:
        tty.setcbreak(fd)
        sys.stdout.write(prompt)
        sys.stdout.flush()
        while True:
            matches = _slash_filter(buffer)
            if dropdown_cursor >= len(matches):
                dropdown_cursor = max(0, len(matches) - 1)
            prev_lines = _render_smart_input(prompt, buffer, cursor_offset, matches, dropdown_cursor, prev_lines)
            key = _smart_input_read_key()
            if key == "enter":
                break
            if key == "ctrl_c":
                buffer = ""
                cursor_offset = 0
                raise KeyboardInterrupt
            if key == "ctrl_d":
                if not buffer:
                    raise EOFError
                continue
            if key == "esc":
                buffer = ""
                cursor_offset = 0
                dropdown_cursor = 0
                continue
            if key == "backspace":
                if cursor_offset > 0:
                    buffer = buffer[:cursor_offset - 1] + buffer[cursor_offset:]
                    cursor_offset -= 1
                    dropdown_cursor = 0
                continue
            if key == "delete":
                if cursor_offset < len(buffer):
                    buffer = buffer[:cursor_offset] + buffer[cursor_offset + 1:]
                    dropdown_cursor = 0
                continue
            if key == "left":
                cursor_offset = max(0, cursor_offset - 1)
                continue
            if key == "right":
                if cursor_offset >= len(buffer) and matches:
                    pick = matches[dropdown_cursor][0]
                    buffer = pick + " "
                    cursor_offset = len(buffer)
                    dropdown_cursor = 0
                else:
                    cursor_offset = min(len(buffer), cursor_offset + 1)
                continue
            if key == "home":
                cursor_offset = 0
                continue
            if key == "end":
                cursor_offset = len(buffer)
                continue
            if key == "up":
                if matches:
                    dropdown_cursor = (dropdown_cursor - 1) % len(matches)
                elif history:
                    history_pos = max(0, history_pos - 1)
                    buffer = history[history_pos] if history_pos < len(history) else ""
                    cursor_offset = len(buffer)
                continue
            if key == "down":
                if matches:
                    dropdown_cursor = (dropdown_cursor + 1) % len(matches)
                elif history:
                    history_pos = min(len(history), history_pos + 1)
                    buffer = history[history_pos] if history_pos < len(history) else ""
                    cursor_offset = len(buffer)
                continue
            if key == "tab":
                if matches:
                    pick = matches[dropdown_cursor][0]
                    buffer = pick + " "
                    cursor_offset = len(buffer)
                    dropdown_cursor = 0
                continue
            if len(key) == 1 and key.isprintable():
                buffer = buffer[:cursor_offset] + key + buffer[cursor_offset:]
                cursor_offset += 1
                dropdown_cursor = 0
                continue
    finally:
        sys.stdout.write("\x1b[s\n")
        for _ in range(prev_lines):
            sys.stdout.write("\x1b[K\n")
        sys.stdout.write("\x1b[u")
        sys.stdout.write("\n")
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.flush()
    if buffer and readline is not None:
        readline.add_history(buffer)
    return buffer



__all__ = [
    "_ANSI_STRIP_RE",
    "_SLASH_COMMANDS",
    "_highlight_match",
    "_history_lines",
    "_install_input_history",
    "_render_smart_input",
    "_slash_filter",
    "_smart_input_read_key",
    "smart_input",
    "textual_prompt",
]
