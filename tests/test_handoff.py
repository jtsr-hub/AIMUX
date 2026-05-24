import json
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai


def cfg(prompt_mode="auto", supports_arg=True, supports_file=False, threshold=24000):
    return {
        "routing": {"mode": "balanced", "max_attempts": 3},
        "cooldowns": {"persist": False},
        "handoff": {
            "default_mode": "auto",
            "large_prompt_char_threshold": threshold,
            "write_prompt_file": True,
            "log_full_prompt": False,
        },
        "tools": {
            "python_tool": {
                "command": "python3 -c 'import sys; line=sys.stdin.readline(); print(\"got:\" + line.strip()); print(\"interactive\")'",
                "enabled": True,
                "prompt_mode": prompt_mode,
                "model_arg": "",
                "paste_delay_ms": 10,
                "submit_after_paste": True,
                "supports_prompt_arg": supports_arg,
                "supports_prompt_file": supports_file,
            }
        },
        "models": [],
    }


def route():
    return ai.Route(
        workflow="review",
        mode="balanced",
        model_id="test-model",
        provider="test-provider",
        tool="python_tool",
        model_hint="test-model",
        command="python3",
        required_capabilities=["review"],
        reason=["test reason"],
        tradeoff={"speed": "fast", "cost": "low", "reasoning_quality": "medium", "context": "1000"},
        fallbacks=["fallback-model"],
        score=1.0,
    )


class HandoffTests(unittest.TestCase):
    def temp_run(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_router_selected_tool_creates_launch_spec_with_prompt(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="paste_after_launch"), route(), "final prompt", self.temp_run())
        self.assertEqual(spec.tool_id, "python_tool")
        self.assertEqual(spec.model_id, "test-model")
        self.assertEqual(spec.prompt_text, "final prompt")

    def test_arg_handoff_builds_argv_and_redacts_prompt(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="arg"), route(), "secret final prompt", self.temp_run())
        self.assertIn("secret final prompt", spec.argv)
        self.assertIn("[prompt redacted]", spec.redact_for_logs())
        self.assertNotIn("secret final prompt", spec.redact_for_logs())

    def test_temp_file_handoff_writes_prompt_md(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="temp_file", supports_file=True), route(), "file prompt", self.temp_run())
        self.assertIsNotNone(spec.prompt_file_path)
        self.assertEqual(spec.prompt_file_path.name, "prompt.md")
        self.assertEqual(spec.prompt_file_path.read_text(encoding="utf-8"), "file prompt")

    def test_paste_after_launch_writes_prompt_once_and_submits_newline(self):
        run_dir = self.temp_run()
        spec = ai.build_launch_spec(cfg(prompt_mode="paste_after_launch"), route(), "hello once", run_dir)
        code = ai.launch_pty(spec.argv, run_dir, output_log_name="output.log", launch_spec=spec)
        output = (run_dir / "output.log").read_text(encoding="utf-8", errors="replace")
        self.assertEqual(code, 0)
        self.assertTrue(spec.prompt_injected)
        self.assertTrue(spec.submit_newline_sent)
        self.assertEqual(output.count("got:hello once"), 1)

    def test_large_prompt_uses_file_reference_when_prompt_file_not_supported(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="auto", supports_arg=True, supports_file=False, threshold=10), route(), "x" * 100, self.temp_run())
        self.assertEqual(spec.prompt_handoff_mode, "paste_after_launch")
        self.assertIsNotNone(spec.prompt_file_path)
        self.assertIn("prompt.md", spec.prompt_text)

    def test_known_interactive_tools_default_to_paste_handoff(self):
        config = {
            "tool_commands": {"opencode": "opencode"},
            "handoff": {"default_mode": "auto"},
            "tools": {},
        }
        self.assertEqual(ai.tool_runtime_config(config, "opencode")["prompt_mode"], "paste_after_launch")
        self.assertFalse(ai.tool_runtime_config(config, "opencode")["supports_prompt_arg"])

    def test_claude_model_ids_are_mapped_to_cli_aliases(self):
        config = {
            "tool_commands": {"claude_code": "claude"},
            "handoff": {"default_mode": "auto"},
            "tools": {},
        }
        tool_cfg = ai.tool_runtime_config(config, "claude_code")
        self.assertEqual(ai.model_cli_name(tool_cfg, "claude-opus"), "opus")
        self.assertEqual(ai.model_cli_name(tool_cfg, "claude-sonnet"), "sonnet")

    def test_command_logs_do_not_include_full_prompt_or_credentials(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="arg"), route(), "token=abc123 full prompt", self.temp_run())
        log = spec.redact_for_logs()
        self.assertNotIn("token=abc123 full prompt", log)
        self.assertIn("[prompt redacted]", log)

    def test_record_launch_spec_logs_handoff_metadata(self):
        run_dir = self.temp_run()
        spec = ai.build_launch_spec(cfg(prompt_mode="paste_after_launch"), route(), "hello", run_dir)
        ai.record_launch_spec(run_dir, spec, exit_code=0)
        data = json.loads((run_dir / f"handoff-{run_dir.name}.json").read_text(encoding="utf-8"))
        self.assertEqual(data["handoff_mode"], "paste_after_launch")
        self.assertNotIn("hello", data["argv_redacted"])

    def test_routing_attempt_command_uses_redacted_launch_spec(self):
        spec = ai.build_launch_spec(cfg(prompt_mode="arg"), route(), "do not log this prompt", self.temp_run())
        attempt = ai.RoutingAttempt(
            attempt_number=1,
            model_id="test-model",
            provider="test-provider",
            tool="python_tool",
            score=1.0,
            started_at=ai.utc_now().isoformat(),
            command=spec.redact_for_logs(),
        )
        self.assertNotIn("do not log this prompt", attempt.command)
        self.assertIn("[prompt redacted]", attempt.command)

    def test_external_tool_remains_interactive_after_prompt_injection(self):
        config = cfg(prompt_mode="paste_after_launch")
        config["tools"]["python_tool"]["command"] = "python3 -c 'import select, sys, time; print(sys.stdin.readline().strip()); r,_,_=select.select([sys.stdin], [], [], 0.2); print(\"still-open\" if not r else \"ready\")'"
        run_dir = self.temp_run()
        spec = ai.build_launch_spec(config, route(), "first", run_dir)
        self.assertEqual(ai.launch_pty(spec.argv, run_dir, output_log_name="output.log", launch_spec=spec), 0)
        output = (run_dir / "output.log").read_text(encoding="utf-8", errors="replace")
        self.assertIn("first", output)
        self.assertIn("still-open", output)

    def test_model_unavailable_text_is_classified_even_with_ansi(self):
        output = "\x1b[38;5;231mThere's an issue\x1b[1Cwith\x1b[1Cthe\x1b[1Cselected\x1b[1Cmodel (claude-opus). It may not exist or you may not have access to it."
        failure = ai.classify_failure(0, output)
        self.assertEqual(failure.failure_type, ai.FailureType.MODEL_UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
