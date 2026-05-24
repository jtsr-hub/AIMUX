"""Headless native launchers that keep execution inside AIMUX."""

from __future__ import annotations

import json
import os
import pty
import select
import shlex
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from aimux.config.tools import _extra_args_insertion_index, _merged_tool_extra_args, tool_runtime_config
from aimux.models.cli_name import append_model_arg
from aimux.types import ToolLaunchSpec


_INPUT_PROVIDER: Callable[[float], str | None] | None = None
_CANCEL_PROVIDER: Callable[[], bool] | None = None
_TERMINAL_PROVIDER: Callable[[list[str], dict[str, str], ToolLaunchSpec, Path], int] | None = None
_OUTPUT_PROVIDER: Callable[[str], None] | None = None
_QUESTION_PROVIDER: Callable[[str, list[str]], str | None] | None = None


def set_native_input_provider(provider: Callable[[float], str | None] | None) -> None:
    """Register a process-wide input provider for embedded native tools.

    The TUI uses this to forward text box submissions to a running headless
    tool's stdin. Keeping this in the launcher makes the behavior available to
    Claude Code, OpenCode, and future tools that support stdin prompts.
    """
    global _INPUT_PROVIDER
    _INPUT_PROVIDER = provider


def set_native_cancel_provider(provider: Callable[[], bool] | None) -> None:
    global _CANCEL_PROVIDER
    _CANCEL_PROVIDER = provider


def set_native_terminal_provider(provider: Callable[[list[str], dict[str, str], ToolLaunchSpec, Path], int] | None) -> None:
    global _TERMINAL_PROVIDER
    _TERMINAL_PROVIDER = provider


def set_native_output_provider(provider: Callable[[str], None] | None) -> None:
    global _OUTPUT_PROVIDER
    _OUTPUT_PROVIDER = provider


def set_native_question_provider(provider: Callable[[str, list[str]], str | None] | None) -> None:
    global _QUESTION_PROVIDER
    _QUESTION_PROVIDER = provider


def _write_output(text: str) -> None:
    if _OUTPUT_PROVIDER is not None:
        _OUTPUT_PROVIDER(text)
        return
    sys.stdout.write(text)
    sys.stdout.flush()


def _extract_question(payload: dict[str, Any]) -> tuple[str, list[str]] | None:
    event = payload.get("event")
    if isinstance(event, dict):
        found = _extract_question(event)
        if found:
            return found

    candidates: list[dict[str, Any]] = []
    content_block = payload.get("content_block")
    if isinstance(content_block, dict):
        candidates.append(content_block)
    message = payload.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), list):
        candidates.extend(item for item in message["content"] if isinstance(item, dict))

    for item in candidates:
        if item.get("type") != "tool_use":
            continue
        name = str(item.get("name") or item.get("tool_name") or "")
        if name not in {"AskUserQuestion", "ask_user_question", "AskUser", "ask_user"}:
            continue
        tool_input = item.get("input") if isinstance(item.get("input"), dict) else {}
        question = str(
            tool_input.get("question")
            or tool_input.get("prompt")
            or tool_input.get("message")
            or "Claude Code needs a decision"
        )
        raw_options = tool_input.get("options") or tool_input.get("choices") or []
        options: list[str] = []
        if isinstance(raw_options, list):
            for option in raw_options:
                if isinstance(option, dict):
                    label = option.get("label") or option.get("value") or option.get("text")
                    desc = option.get("description")
                    options.append(f"{label}: {desc}" if label and desc else str(label or desc or option))
                else:
                    options.append(str(option))
        return question, [option for option in options if option]
    return None


def native_supported(tool_id: str) -> bool:
    return tool_id in {"claude", "claude_code", "opencode"}


def _insert_extra_args(config: dict[str, Any], tool_id: str, argv: list[str]) -> list[str]:
    extra = _merged_tool_extra_args(config, tool_id, argv)
    if not extra:
        return argv
    pos = _extra_args_insertion_index(argv)
    return [*argv[:pos], *extra, *argv[pos:]]


def _append_model_arg(argv: list[str], tool_cfg: dict[str, Any], spec: ToolLaunchSpec) -> None:
    model_arg = str(tool_cfg.get("model_arg") or "").strip()
    if model_arg and spec.cli_model_arg_value:
        argv.extend([model_arg, spec.cli_model_arg_value])
    else:
        append_model_arg(argv, tool_cfg, spec.model_id)


def _native_argv(config: dict[str, Any], spec: ToolLaunchSpec) -> list[str]:
    tool_cfg = tool_runtime_config(config, spec.tool_id)
    if spec.tool_id in {"claude", "claude_code"}:
        command = shlex.split(str(tool_cfg.get("command") or "claude"))[:1] or ["claude"]
        argv = [command[0], "-p", "--verbose", "--output-format", "stream-json", "--include-partial-messages"]
        if spec.prompt_handoff_mode == "continue":
            argv.append(str(tool_cfg.get("continue_arg") or "-c"))
        argv = _insert_extra_args(config, spec.tool_id, argv)
        _append_model_arg(argv, tool_cfg, spec)
        argv.append(spec.prompt_text)
        return argv
    if spec.tool_id == "opencode":
        command = shlex.split(str(tool_cfg.get("command") or "opencode"))[:1] or ["opencode"]
        argv = [command[0], "run", "--format", "json"]
        if spec.prompt_handoff_mode == "continue":
            argv.append(str(tool_cfg.get("continue_arg") or "--continue"))
        argv = _insert_extra_args(config, spec.tool_id, argv)
        _append_model_arg(argv, tool_cfg, spec)
        argv.append(spec.prompt_text)
        return argv
    return spec.argv


def _snapshot_text_from_claude_event(payload: dict[str, Any]) -> str:
    def item_text(item: dict[str, Any]) -> str:
        if isinstance(item.get("text"), str):
            return item["text"]
        if isinstance(item.get("thinking"), str):
            return item["thinking"]
        if item.get("type") == "tool_use":
            name = item.get("name") or "tool"
            return f"\n[Claude Code is using {name}]\n"
        if item.get("type") == "tool_result":
            return "\n[Claude Code received tool output]\n"
        return ""

    content = payload.get("content")
    if isinstance(content, list):
        return "".join(item_text(item) for item in content if isinstance(item, dict))
    message = payload.get("message")
    if isinstance(message, dict):
        msg_content = message.get("content")
        if isinstance(msg_content, list):
            return "".join(item_text(item) for item in msg_content if isinstance(item, dict))
    if isinstance(payload.get("result"), str):
        return payload["result"]
    return ""


def _delta_text_from_claude_event(payload: dict[str, Any]) -> str:
    event = payload.get("event")
    if isinstance(event, dict):
        nested = _delta_text_from_claude_event(event)
        if nested:
            return nested
    delta = payload.get("delta")
    if isinstance(delta, dict):
        if isinstance(delta.get("text"), str):
            return delta["text"]
        if isinstance(delta.get("thinking"), str):
            return delta["thinking"]
        if isinstance(delta.get("partial_json"), str):
            return delta["partial_json"]
        if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
            return delta["text"]
        if delta.get("type") == "thinking_delta" and isinstance(delta.get("thinking"), str):
            return delta["thinking"]
    content_block = payload.get("content_block")
    if isinstance(content_block, dict):
        if isinstance(content_block.get("thinking"), str):
            return content_block["thinking"]
        if isinstance(content_block.get("text"), str):
            return content_block["text"]
    return ""


def _text_from_opencode_part(part: dict[str, Any]) -> str:
    if isinstance(part.get("text"), str):
        return part["text"]
    if isinstance(part.get("content"), str):
        return part["content"]
    if isinstance(part.get("message"), str):
        return part["message"]
    return ""


def _snapshot_text_from_opencode_event(payload: dict[str, Any]) -> str:
    properties = payload.get("properties")
    if isinstance(properties, dict):
        nested = _snapshot_text_from_opencode_event(properties)
        if nested:
            return nested

    part = payload.get("part")
    if isinstance(part, dict):
        text = _text_from_opencode_part(part)
        if text:
            return text

    parts = payload.get("parts")
    if isinstance(parts, list):
        return "".join(_text_from_opencode_part(item) for item in parts if isinstance(item, dict))

    message = payload.get("message")
    if isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, str):
            return content
        parts = message.get("parts") or message.get("content")
        if isinstance(parts, list):
            return "".join(_text_from_opencode_part(item) for item in parts if isinstance(item, dict))

    for key in ("text", "content", "result"):
        if isinstance(payload.get(key), str):
            return payload[key]
    return ""


def _delta_text_from_opencode_event(payload: dict[str, Any]) -> str:
    properties = payload.get("properties")
    if isinstance(properties, dict):
        nested = _delta_text_from_opencode_event(properties)
        if nested:
            return nested
    delta = payload.get("delta")
    if isinstance(delta, dict):
        text = _text_from_opencode_part(delta)
        if text:
            return text
    return ""


class _DisplayStream:
    def __init__(self, tool_id: str) -> None:
        self.tool_id = tool_id
        self._line_buffer = ""
        self._claude_seen_text = ""
        self._opencode_seen_text = ""
        self._last_status = ""
        self._event_count = 0
        self.pending_questions: list[tuple[str, list[str]]] = []

    def _claude_text(self, payload: dict[str, Any]) -> str:
        delta = _delta_text_from_claude_event(payload)
        if delta:
            self._claude_seen_text += delta
            return delta
        snapshot = _snapshot_text_from_claude_event(payload)
        if not snapshot:
            return ""
        if snapshot.startswith(self._claude_seen_text):
            suffix = snapshot[len(self._claude_seen_text):]
            self._claude_seen_text = snapshot
            return suffix
        if snapshot == self._claude_seen_text:
            return ""
        self._claude_seen_text = snapshot
        return snapshot

    def _opencode_text(self, payload: dict[str, Any]) -> str:
        delta = _delta_text_from_opencode_event(payload)
        if delta:
            self._opencode_seen_text += delta
            return delta
        snapshot = _snapshot_text_from_opencode_event(payload)
        if not snapshot:
            return ""
        if snapshot.startswith(self._opencode_seen_text):
            suffix = snapshot[len(self._opencode_seen_text):]
            self._opencode_seen_text = snapshot
            return suffix
        if snapshot == self._opencode_seen_text:
            return ""
        self._opencode_seen_text = snapshot
        return snapshot

    def _claude_status(self, payload: dict[str, Any]) -> str:
        event = payload.get("event")
        event_payload = event if isinstance(event, dict) else payload
        event_type = str(event_payload.get("type") or payload.get("type") or "")
        content_block = event_payload.get("content_block")
        if isinstance(content_block, dict):
            block_type = str(content_block.get("type") or "")
            if block_type == "tool_use":
                name = content_block.get("name") or "tool"
                return self._status_once(f"Claude Code is using {name}")
            if block_type in {"thinking", "redacted_thinking"}:
                return self._status_once("Claude Code is thinking")
        message = payload.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    if item.get("type") == "tool_use":
                        name = item.get("name") or "tool"
                        return self._status_once(f"Claude Code is using {name}")
                    if item.get("type") == "tool_result":
                        return self._status_once("Claude Code received tool output")
        if payload.get("type") == "system" and payload.get("subtype") == "status":
            status_value = payload.get("status") or "working"
            status = f"Claude Code is {status_value}"
        elif event_type in {"system", "init"}:
            status = "Claude Code is preparing the session"
        elif event_type in {"assistant", "message_start", "content_block_start"}:
            status = "Claude Code is thinking"
        elif event_type in {"tool_use", "tool_start"}:
            name = payload.get("name") or payload.get("tool_name") or "tool"
            status = f"Claude Code is using {name}"
        elif event_type in {"tool_result", "tool_end"}:
            status = "Claude Code received tool output"
        elif event_type in {"message_delta", "content_block_delta"}:
            return self._progress_status("Claude Code is streaming")
        else:
            return self._progress_status(f"Claude Code event: {event_type or 'update'}")
        return self._status_once(status)

    def _opencode_status(self, payload: dict[str, Any]) -> str:
        properties = payload.get("properties")
        event_payload = properties if isinstance(properties, dict) else payload
        event_type = str(event_payload.get("type") or payload.get("type") or "")
        part = event_payload.get("part")
        if isinstance(part, dict):
            part_type = str(part.get("type") or "")
            if "tool" in part_type:
                name = part.get("tool") or part.get("name") or part.get("tool_name") or "tool"
                state = part.get("state") or part.get("status")
                if state:
                    return self._status_once(f"OpenCode is using {name} ({state})")
                return self._status_once(f"OpenCode is using {name}")
            if part_type in {"step-start", "step_start", "reasoning", "thinking"}:
                return self._status_once("OpenCode is thinking")
        if "tool" in event_type:
            name = event_payload.get("tool") or event_payload.get("name") or event_payload.get("tool_name") or "tool"
            return self._status_once(f"OpenCode is using {name}")
        if any(marker in event_type for marker in ("message", "assistant", "part")):
            return self._progress_status("OpenCode is streaming")
        if event_type in {"session.start", "session", "init", "start"}:
            return self._status_once("OpenCode is preparing the session")
        return self._progress_status(f"OpenCode event: {event_type or 'update'}")

    def _status_once(self, status: str) -> str:
        if status == self._last_status:
            return ""
        self._last_status = status
        return f"\n[{status}]\n"

    def _progress_status(self, status: str) -> str:
        self._event_count += 1
        if status == self._last_status and self._event_count % 8 != 0:
            return ""
        self._last_status = status
        return f"\n[{status}]\n"

    def feed(self, data: bytes) -> bytes:
        if self.tool_id not in {"claude", "claude_code", "opencode"}:
            return data
        self._line_buffer += data.decode("utf-8", errors="replace")
        self._line_buffer = self._line_buffer.replace("\r", "\n")
        lines = self._line_buffer.split("\n")
        self._line_buffer = lines.pop() if lines else ""
        rendered: list[str] = []
        for raw_line in lines:
            if not raw_line.strip():
                continue
            try:
                payload = json.loads(raw_line)
            except json.JSONDecodeError:
                rendered.append(raw_line + "\n")
                continue
            if self.tool_id == "opencode":
                text = self._opencode_text(payload)
                if text:
                    rendered.append(text)
                    continue
                status = self._opencode_status(payload)
                if status:
                    rendered.append(status)
                continue
            question = _extract_question(payload)
            if question:
                self.pending_questions.append(question)
                q, options = question
                rendered.append("\n[Claude Code asks]\n")
                rendered.append(q + "\n")
                for index, option in enumerate(options, start=1):
                    rendered.append(f"  {index}. {option}\n")
                continue
            text = self._claude_text(payload)
            if text:
                rendered.append(text)
                continue
            status = self._claude_status(payload)
            if status:
                rendered.append(status)
        return "".join(rendered).encode("utf-8", errors="replace")

    def flush(self) -> bytes:
        if not self._line_buffer:
            return b""
        rest = self._line_buffer
        self._line_buffer = ""
        if self.tool_id not in {"claude", "claude_code", "opencode"}:
            return rest.encode("utf-8", errors="replace")
        try:
            payload = json.loads(rest)
        except json.JSONDecodeError:
            return rest.encode("utf-8", errors="replace")
        if self.tool_id == "opencode":
            return self._opencode_text(payload).encode("utf-8", errors="replace")
        return self._claude_text(payload).encode("utf-8", errors="replace")


def _emit_display(display_stream: _DisplayStream, data: bytes, output_log: Any) -> None:
    output_log.write(data)
    output_log.flush()
    display = display_stream.feed(data)
    if display:
        _write_output(display.decode("utf-8", errors="replace"))


def _flush_display(display_stream: _DisplayStream) -> None:
    display = display_stream.flush()
    if display:
        _write_output(display.decode("utf-8", errors="replace"))


def _emit_raw(data: bytes, output_log: Any) -> None:
    output_log.write(data)
    output_log.flush()
    _write_output(data.decode("utf-8", errors="replace"))


def _launch_native_pipe(argv: list[str], env: dict[str, str], spec: ToolLaunchSpec, output_log_path: Path) -> int:
    proc = subprocess.Popen(
        argv,
        cwd=str(spec.cwd),
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    )
    assert proc.stdout is not None
    stdout_fd = proc.stdout.fileno()
    display_stream = _DisplayStream(spec.tool_id)
    with output_log_path.open("ab") as output_log:
        while True:
            if _CANCEL_PROVIDER is not None and _CANCEL_PROVIDER() and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                break
            readable, _, _ = select.select([stdout_fd], [], [], 0.05)
            if readable:
                data = os.read(stdout_fd, 4096)
                if not data:
                    break
                _emit_display(display_stream, data, output_log)
                while display_stream.pending_questions and _QUESTION_PROVIDER is not None and proc.stdin is not None:
                    question, options = display_stream.pending_questions.pop(0)
                    answer = _QUESTION_PROVIDER(question, options)
                    if answer is not None:
                        try:
                            proc.stdin.write((answer + "\n").encode("utf-8", errors="replace"))
                            proc.stdin.flush()
                        except (BrokenPipeError, OSError, ValueError):
                            pass
            if _INPUT_PROVIDER is not None and proc.stdin is not None and proc.poll() is None:
                answer = _INPUT_PROVIDER(0.0)
                if answer is not None:
                    try:
                        proc.stdin.write((answer + "\n").encode("utf-8", errors="replace"))
                        proc.stdin.flush()
                    except (BrokenPipeError, OSError, ValueError):
                        pass
            elif proc.poll() is not None:
                break
        _flush_display(display_stream)
    return proc.wait()


def _launch_native_pty(argv: list[str], env: dict[str, str], spec: ToolLaunchSpec, output_log_path: Path) -> int:
    master_fd, slave_fd = pty.openpty()
    proc: subprocess.Popen[bytes] | None = None
    prompt_to_inject = ""
    if spec.prompt_handoff_mode in {"paste_after_launch", "stdin"}:
        prompt_to_inject = spec.prompt_text
    inject_at = time.monotonic() + (spec.paste_delay_ms / 1000)
    injected = not bool(prompt_to_inject)
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(spec.cwd),
            env=env,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
        )
        os.close(slave_fd)
        slave_fd = -1
        with output_log_path.open("ab") as output_log:
            while True:
                if not injected and time.monotonic() >= inject_at:
                    payload = prompt_to_inject
                    if spec.submit_after_paste:
                        payload += "\n"
                        spec.submit_newline_sent = True
                    os.write(master_fd, payload.encode("utf-8", errors="replace"))
                    spec.prompt_injected = True
                    injected = True
                if _CANCEL_PROVIDER is not None and _CANCEL_PROVIDER() and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break
                timeout = 0.05 if injected else max(0.0, min(0.05, inject_at - time.monotonic()))
                readable, _, _ = select.select([master_fd], [], [], timeout)
                if readable:
                    try:
                        data = os.read(master_fd, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    _emit_raw(data, output_log)
                if _INPUT_PROVIDER is not None and proc.poll() is None:
                    answer = _INPUT_PROVIDER(0.0)
                    if answer is not None:
                        try:
                            os.write(master_fd, (answer + "\n").encode("utf-8", errors="replace"))
                        except OSError:
                            pass
                elif proc.poll() is not None:
                    break
        return proc.wait()
    finally:
        if slave_fd >= 0:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        try:
            os.close(master_fd)
        except OSError:
            pass


def launch_native(config: dict[str, Any], spec: ToolLaunchSpec, run_dir: Path, output_log_name: str = "output.log") -> int:
    output_log_path = run_dir / output_log_name
    env = os.environ | spec.env
    if os.environ.get("AIMUX_NATIVE_PIPE") == "1":
        argv = _native_argv(config, spec)
        return _launch_native_pipe(argv, env, spec, output_log_path)
    if spec.tool_id in {"claude", "claude_code"} and os.environ.get("AIMUX_NATIVE_PTY") != "1":
        # Claude Code's interactive TUI mostly paints with cursor movement and
        # alternate-screen updates. RichLog is not a terminal emulator, so that
        # output appears blank until the process exits. Use Claude's line-based
        # stream-json mode for embedded AIMUX runs so progress can be rendered
        # incrementally inside the transcript.
        return _launch_native_pipe(_native_argv(config, spec), env, spec, output_log_path)
    if spec.tool_id == "opencode" and os.environ.get("AIMUX_NATIVE_PTY") != "1":
        # OpenCode's run command supports raw JSON events. Use them for embedded
        # AIMUX output so the transcript shows assistant text and tool status
        # instead of terminal control sequences.
        return _launch_native_pipe(_native_argv(config, spec), env, spec, output_log_path)
    if _TERMINAL_PROVIDER is not None:
        return _TERMINAL_PROVIDER(spec.argv, env, spec, output_log_path)
    try:
        return _launch_native_pty(spec.argv, env, spec, output_log_path)
    except OSError:
        argv = _native_argv(config, spec)
        return _launch_native_pipe(argv, env, spec, output_log_path)


__all__ = [
    "launch_native",
    "native_supported",
    "set_native_cancel_provider",
    "set_native_input_provider",
    "set_native_output_provider",
    "set_native_question_provider",
    "set_native_terminal_provider",
]
