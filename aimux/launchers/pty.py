"""Interactive PTY launcher: spawn a CLI and forward stdin/stdout."""

from __future__ import annotations

import fcntl
import os
import pty
import select
import signal
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Any, TYPE_CHECKING

from aimux import _monolith as _mono

if TYPE_CHECKING:  # pragma: no cover
    from aimux.types import ToolLaunchSpec


def sync_pty_size(master_fd: int) -> None:
    if not sys.stdin.isatty():
        return
    try:
        size = fcntl.ioctl(sys.stdin.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
        fcntl.ioctl(master_fd, termios.TIOCSWINSZ, size)
    except OSError:
        pass


def launch_pty(
    command: list[str],
    run_dir: Path,
    output_log_name: str = "output.log",
    launch_spec: ToolLaunchSpec | None = None,
) -> int:
    output_log_path = run_dir / output_log_name
    old_tty = None
    child_pid: int | None = None
    master_fd: int | None = None
    old_winch_handler = None
    prompt_to_inject = ""
    if launch_spec and launch_spec.prompt_handoff_mode in {"paste_after_launch", "stdin"}:
        prompt_to_inject = launch_spec.prompt_text
    inject_at = time.monotonic() + ((launch_spec.paste_delay_ms if launch_spec else 0) / 1000)
    injected = not bool(prompt_to_inject)

    try:
        if sys.stdin.isatty():
            old_tty = termios.tcgetattr(sys.stdin.fileno())
        child_pid, master_fd = pty.fork()
        if child_pid == 0:
            try:
                os.chdir(launch_spec.cwd if launch_spec else _mono.PROJECT_ROOT)
                if launch_spec and launch_spec.env:
                    os.execvpe(command[0], command, os.environ | launch_spec.env)
                os.execvp(command[0], command)
            except FileNotFoundError:
                os.write(2, f"Command not found: {command[0]}\n".encode("utf-8"))
                os._exit(127)
            except OSError as exc:
                os.write(2, f"Could not launch {command[0]}: {exc}\n".encode("utf-8", errors="replace"))
                os._exit(126)

        assert master_fd is not None
        sync_pty_size(master_fd)
        old_winch_handler = signal.getsignal(signal.SIGWINCH)

        def handle_winch(_signum: int, _frame: Any) -> None:
            if master_fd is not None:
                sync_pty_size(master_fd)

        signal.signal(signal.SIGWINCH, handle_winch)
        if old_tty is not None:
            tty.setraw(sys.stdin.fileno())

        with output_log_path.open("ab") as output_log:
            while True:
                if not injected and master_fd is not None and time.monotonic() >= inject_at:
                    payload = prompt_to_inject
                    if launch_spec and launch_spec.submit_after_paste:
                        payload += "\n"
                        launch_spec.submit_newline_sent = True
                    os.write(master_fd, payload.encode("utf-8", errors="replace"))
                    injected = True
                    if launch_spec:
                        launch_spec.prompt_injected = True
                rfds = [master_fd]
                if sys.stdin.isatty():
                    rfds.append(sys.stdin.fileno())
                timeout = None
                if not injected:
                    timeout = max(0.0, inject_at - time.monotonic())
                readable, _, _ = select.select(rfds, [], [], timeout)
                if not readable:
                    continue
                if master_fd in readable:
                    try:
                        data = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    os.write(sys.stdout.fileno(), data)
                    output_log.write(data)
                    output_log.flush()
                if sys.stdin.isatty() and sys.stdin.fileno() in readable:
                    data = os.read(sys.stdin.fileno(), 4096)
                    if not data:
                        break
                    os.write(master_fd, data)

        _, status = os.waitpid(child_pid, 0)
        if os.WIFEXITED(status):
            return os.WEXITSTATUS(status)
        if os.WIFSIGNALED(status):
            return 128 + os.WTERMSIG(status)
        return status
    finally:
        if old_winch_handler is not None:
            signal.signal(signal.SIGWINCH, old_winch_handler)
        if old_tty is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_tty)
        if master_fd is not None:
            try:
                os.close(master_fd)
            except OSError:
                pass


# Failure classification helpers moved to ``aimux.cooldowns.failures``.
from aimux.cooldowns import (  # noqa: E402
    _seconds_for_unit,
    classify_failure,
    failure_allows_retry,
    normalize_tool_output_for_failure,
    parse_reset_time,
    read_output_excerpt,
)




__all__ = ["launch_pty", "sync_pty_size"]
