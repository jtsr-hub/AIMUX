"""Welcome splash on entry — Textual banner with fallback to ASCII."""

from __future__ import annotations

import os
import shutil
import sys
from typing import Any

from aimux import _monolith as _mono
from aimux.tui.smart_input import _slash_filter, smart_input


def _rectangle(text: str) -> str:
    """Right-pad every line so the block is a clean rectangle.

    Without this, centering via content-align staggers shorter lines and the
    banner looks visually off-axis.
    """
    lines = text.split("\n")
    width = max((len(line) for line in lines), default=0)
    return "\n".join(line.ljust(width) for line in lines)


SPLASH_BANNER = _rectangle(
    "\n".join(
        [
            " █████╗ ██╗███╗   ███╗██╗   ██╗██╗  ██╗",
            "██╔══██╗██║████╗ ████║██║   ██║╚██╗██╔╝",
            "███████║██║██╔████╔██║██║   ██║ ╚███╔╝",
            "██╔══██║██║██║╚██╔╝██║██║   ██║ ██╔██╗",
            "██║  ██║██║██║ ╚═╝ ██║╚██████╔╝██╔╝ ██╗",
            "╚═╝  ╚═╝╚═╝╚═╝     ╚═╝ ╚═════╝ ╚═╝  ╚═╝",
        ]
    )
)

SPLASH_HINTS = "/setup · /init · /mode auto · /dry-run · /help · /exit"


def _ascii_splash() -> str | None:
    """Lightweight splash used when textual is unavailable.

    Always prints the banner so the user actually sees a welcome screen, then
    hands off to smart_input so the very first prompt already has slash
    autocomplete and history navigation.
    """
    try:
        cols = shutil.get_terminal_size((80, 24)).columns
        banner_lines = SPLASH_BANNER.split("\n")
        banner_w = max((len(line) for line in banner_lines), default=0)
        banner_pad = " " * max(0, (cols - banner_w) // 2)

        def _pad(text: str) -> str:
            return " " * max(0, (cols - len(text)) // 2)

        subtitle = "A terminal-native AI multiplexer for developer workflows"
        footer = "Type / for commands · Tab/→ to complete · ↑↓ to navigate · empty Enter to skip"

        sys.stdout.write("\n")
        for line in banner_lines:
            sys.stdout.write(f"{banner_pad}\x1b[1;36m{line}\x1b[0m\n")
        sys.stdout.write("\n")
        sys.stdout.write(f"{_pad(subtitle)}\x1b[2m{subtitle}\x1b[0m\n")
        sys.stdout.write(f"{_pad(SPLASH_HINTS)}\x1b[2m{SPLASH_HINTS}\x1b[0m\n")
        sys.stdout.write(f"{_pad(footer)}\x1b[2m{footer}\x1b[0m\n\n")
        sys.stdout.flush()
        try:
            value = smart_input("\x1b[1;36m›\x1b[0m ").strip()
        except (EOFError, KeyboardInterrupt):
            sys.stdout.write("\n")
            return None
        return value or None
    except Exception:
        return None


def show_splash() -> str | None:
    """Render the welcome splash and return the first prompt the user typed, or None."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    if os.environ.get("AIMUX_NO_SPLASH") == "1":
        return None
    try:
        from textual.app import App, ComposeResult
        from textual.binding import Binding
        from textual.containers import Vertical
        from textual.widgets import Input, Static
    except ImportError:
        return _ascii_splash()

    banner_w = max((len(line) for line in SPLASH_BANNER.split("\n")), default=40)
    # Pick a content column wide enough for the banner and the hint line, with
    # a small safety margin so the box never crowds the banner.
    content_w = max(banner_w, len(SPLASH_HINTS)) + 4

    class SlashInput(Input):
        """Input subclass that intercepts dropdown-navigation keys before the
        default Input handler runs. left/right/home/end/printable all fall
        through to Input so cursor movement and typing behave normally."""

        def __init__(self, splash: "SplashApp", **kwargs) -> None:
            super().__init__(**kwargs)
            self._splash = splash

        async def _on_key(self, event) -> None:
            sp = self._splash
            if sp._matches and event.key in ("up", "down", "tab", "enter"):
                if event.key == "up":
                    sp._selected = (sp._selected - 1) % len(sp._matches)
                    sp._render_matches()
                    event.stop()
                    event.prevent_default()
                    return
                if event.key == "down":
                    sp._selected = (sp._selected + 1) % len(sp._matches)
                    sp._render_matches()
                    event.stop()
                    event.prevent_default()
                    return
                if event.key == "tab":
                    sp._apply_pick()
                    event.stop()
                    event.prevent_default()
                    return
                # enter with matches but value is a partial — accept first,
                # let user press enter again to actually submit
                if event.key == "enter":
                    value = self.value or ""
                    picked = sp._matches[sp._selected][0]
                    if value.strip() != picked:
                        sp._apply_pick()
                        event.stop()
                        event.prevent_default()
                        return
            await super()._on_key(event)

    class SplashApp(App):
        TITLE = f"AIMUX {_mono.__version__}"
        CSS = f"""
        Screen {{
            align: center middle;
            background: $surface;
        }}
        #content {{
            width: {content_w};
            max-width: 95%;
            height: auto;
            align: center middle;
        }}
        #banner {{
            color: cyan;
            text-style: bold;
            text-align: center;
            width: 100%;
            height: auto;
        }}
        #subtitle {{
            color: $text-muted;
            text-align: center;
            padding: 1 0 0 0;
            width: 100%;
        }}
        #hints {{
            color: $text-disabled;
            text-align: center;
            padding: 0 0 2 0;
            width: 100%;
            text-style: dim;
        }}
        Input {{
            width: 100%;
            border: none;
        }}
        #suggestions {{
            width: 100%;
            height: auto;
            padding: 1 1 0 1;
            color: $text-muted;
        }}
        #footer-hint {{
            color: $text-disabled;
            text-align: center;
            padding: 1 0 0 0;
            width: 100%;
            text-style: dim;
        }}
        """
        BINDINGS = [
            Binding("escape", "skip", "skip"),
            Binding("ctrl+c", "skip", "cancel"),
        ]

        result: str | None = None

        def __init__(self) -> None:
            super().__init__()
            self._matches: list[tuple[str, str]] = []
            self._selected: int = 0

        def compose(self) -> ComposeResult:
            with Vertical(id="content"):
                yield Static(SPLASH_BANNER, id="banner")
                yield Static("A terminal-native AI multiplexer for developer workflows", id="subtitle")
                yield Static(SPLASH_HINTS, id="hints")
                yield SlashInput(self, placeholder="What do you want to do?  (type / for commands)")
                yield Static("", id="suggestions")
                yield Static("Enter submits · ↑↓ navigate · Tab completes · Esc skips", id="footer-hint")

        def on_mount(self) -> None:
            self.query_one(Input).focus()

        def _render_matches(self) -> None:
            panel = self.query_one("#suggestions", Static)
            if not self._matches:
                inp_value = self.query_one(Input).value or ""
                if inp_value.startswith("/") and len(inp_value) > 1:
                    panel.update("[dim]no matching commands[/dim]")
                else:
                    panel.update("")
                return
            name_w = max(len(m[0]) for m in self._matches)
            rows = []
            for i, (name, desc) in enumerate(self._matches):
                if i == self._selected:
                    rows.append(f"[reverse cyan] › {name.ljust(name_w)} [/reverse cyan]  [dim]{desc}[/dim]")
                else:
                    rows.append(f"   [cyan]{name.ljust(name_w)}[/cyan]  [dim]{desc}[/dim]")
            panel.update("\n".join(rows))

        def on_input_changed(self, event) -> None:
            value = event.value or ""
            self._matches = _slash_filter(value)[:8] if value.startswith("/") else []
            self._selected = 0
            self._render_matches()

        def _apply_pick(self) -> None:
            pick = self._matches[self._selected][0]
            inp = self.query_one(Input)
            inp.value = pick + " "
            try:
                inp.cursor_position = len(inp.value)
            except Exception:
                pass

        def on_input_submitted(self, event) -> None:  # textual fires Input.Submitted
            value = (event.value or "").strip()
            self.result = value or None
            self.exit()

        def action_skip(self) -> None:
            self.result = None
            self.exit()

    try:
        app = SplashApp()
        app.run()
        return app.result
    except Exception:
        return _ascii_splash()




__all__ = ["_rectangle", "_ascii_splash", "show_splash"]
