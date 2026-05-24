from aimux.launchers.native import (
    _DisplayStream,
    _delta_text_from_claude_event,
    _delta_text_from_opencode_event,
    _native_argv,
    _snapshot_text_from_claude_event,
    _snapshot_text_from_opencode_event,
)
from aimux.types import ToolLaunchSpec


def test_claude_thinking_delta_is_displayed() -> None:
    assert _delta_text_from_claude_event({"delta": {"thinking": "checking files"}}) == "checking files"


def test_claude_content_block_thinking_is_displayed() -> None:
    assert _delta_text_from_claude_event({"content_block": {"thinking": "checking files"}}) == "checking files"


def test_claude_tool_use_snapshot_is_displayed() -> None:
    text = _snapshot_text_from_claude_event({"message": {"content": [{"type": "tool_use", "name": "Read"}]}})
    assert "Claude Code is using Read" in text


def test_claude_stream_status_for_assistant_event() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(b'{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Read"}]}}\n')
    assert b"Claude Code is using Read" in rendered


def test_claude_stream_unknown_events_show_progress() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(b'{"type":"ping"}\n')
    assert b"Claude Code event: ping" in rendered


def test_claude_stream_accepts_carriage_return_events() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(b'{"type":"message_delta"}\r')
    assert b"Claude Code is streaming" in rendered


def test_claude_nested_stream_event_text_delta_is_displayed() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(
        b'{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"h"}}}\n'
    )
    assert rendered == b"h"


def test_claude_nested_stream_event_tool_use_is_displayed() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(
        b'{"type":"stream_event","event":{"type":"content_block_start","content_block":{"type":"tool_use","name":"Edit"}}}\n'
    )
    assert b"Claude Code is using Edit" in rendered


def test_claude_ask_user_question_is_queued() -> None:
    stream = _DisplayStream("claude")
    rendered = stream.feed(
        b'{"type":"assistant","message":{"content":[{"type":"tool_use","name":"AskUserQuestion","input":{"question":"Pick one?","options":[{"label":"A","description":"alpha"},"B"]}}]}}\n'
    )
    assert stream.pending_questions == [("Pick one?", ["A: alpha", "B"])]
    assert b"Claude Code asks" in rendered


def test_opencode_delta_text_is_displayed() -> None:
    assert _delta_text_from_opencode_event({"properties": {"delta": {"text": "hello"}}}) == "hello"


def test_opencode_part_snapshot_is_displayed() -> None:
    text = _snapshot_text_from_opencode_event({"properties": {"part": {"type": "text", "text": "hello"}}})
    assert text == "hello"


def test_opencode_stream_renders_json_text() -> None:
    stream = _DisplayStream("opencode")
    rendered = stream.feed(b'{"type":"message.part.updated","properties":{"part":{"type":"text","text":"hello"}}}\n')
    assert rendered == b"hello"


def test_opencode_stream_deduplicates_snapshots() -> None:
    stream = _DisplayStream("opencode")
    first = stream.feed(b'{"type":"message.part.updated","properties":{"part":{"type":"text","text":"hello"}}}\n')
    second = stream.feed(b'{"type":"message.part.updated","properties":{"part":{"type":"text","text":"hello world"}}}\n')
    assert first == b"hello"
    assert second == b" world"


def test_opencode_tool_part_renders_status() -> None:
    stream = _DisplayStream("opencode")
    rendered = stream.feed(
        b'{"type":"message.part.updated","properties":{"part":{"type":"tool","tool":"read","state":"running"}}}\n'
    )
    assert b"OpenCode is using read" in rendered


def test_opencode_native_argv_uses_json_format() -> None:
    spec = ToolLaunchSpec(
        tool_id="opencode",
        command="opencode run",
        argv=["opencode", "run"],
        env={},
        cwd=".",
        prompt_handoff_mode="arg",
        prompt_text="hi",
        prompt_file_path=None,
        model_id="m1",
        provider="p1",
        run_id="r1",
        cli_model_arg_value="provider/model",
    )
    argv = _native_argv({"tools": {"opencode": {"command": "opencode"}}}, spec)
    assert argv[:4] == ["opencode", "run", "--dangerously-skip-permissions", "--format"]
    assert "json" in argv
