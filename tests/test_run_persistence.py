import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai
# The Fase A refactor moved telemetry to ``aimux.telemetry``; tests patch
# attributes on the module that actually owns each constant/function.
import aimux._monolith as ai_mono
import aimux.models.doctor as ai_doctor
import aimux.telemetry.runs as ai_telemetry_runs


def route():
    return ai.Route(
        workflow="review",
        mode="balanced",
        model_id="anthropic-sonnet",
        provider="anthropic",
        tool="claude_code",
        model_hint="anthropic-sonnet",
        command="claude",
        required_capabilities=["review"],
        reason=["test"],
        tradeoff={"speed": "medium", "cost": "medium", "reasoning_quality": "high", "context": "200000"},
        fallbacks=[],
        score=9.0,
        display_name="Claude Sonnet",
        cli_model_arg_value="sonnet",
        family="claude",
        validated=False,
    )


def make_spec(prompt_file: Path | None = None) -> ai.ToolLaunchSpec:
    return ai.ToolLaunchSpec(
        tool_id="claude_code",
        command="claude",
        argv=["claude", "--model", "sonnet"],
        env={},
        cwd=Path.cwd(),
        prompt_handoff_mode="paste_after_launch",
        prompt_text="final prompt",
        prompt_file_path=prompt_file,
        model_id="anthropic-sonnet",
        provider="anthropic",
        run_id="testrun",
        cli_model_arg_value="sonnet",
        display_model_name="Claude Sonnet",
        prompt_injected=True,
        submit_newline_sent=True,
    )


class RunPersistenceTests(unittest.TestCase):
    def temp_run(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_write_run_files_emits_run_json_with_full_schema(self):
        run_dir = self.temp_run()
        refinement = ai.RefinementResult(
            raw_input="review my latest changes",
            workflow_guess="review",
            effective_task="review my latest changes",
            refined_prompt="review",
            used_refined=False,
            mode="off",
            refiner_model_id=None,
            refiner_provider=None,
            method="local",
        )
        ctx = ai.ContextBundle(labels=["git_status"], text="status text", diagnostics="")
        spec = make_spec(prompt_file=run_dir / "prompt.md")
        ai.write_run_files(run_dir, "task", route(), ctx, "final prompt body", spec.argv, refinement, launch_spec=spec)
        data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(data["selected_model"], "anthropic-sonnet")
        self.assertEqual(data["selected_display_model_name"], "Claude Sonnet")
        self.assertEqual(data["cli_model_arg_value"], "sonnet")
        self.assertEqual(data["handoff_mode"], "paste_after_launch")
        self.assertIn("transcript.log", data["transcript_path"])
        self.assertIn("prompt.md", data["prompt_file_path"])
        # prompt.md and context.json should be on disk.
        self.assertTrue((run_dir / "prompt.md").exists())
        self.assertTrue((run_dir / "context.json").exists())
        ctx_data = json.loads((run_dir / "context.json").read_text(encoding="utf-8"))
        self.assertEqual(ctx_data["labels"], ["git_status"])

    def test_append_session_writes_to_history_jsonl(self):
        run_dir = self.temp_run()
        history_dir = self.temp_run()
        history_path = history_dir / "history.jsonl"
        session_log = history_dir / "session.jsonl"
        with mock.patch.object(ai_telemetry_runs, "HISTORY_LOG", history_path), \
             mock.patch.object(ai_telemetry_runs, "SESSIONS_DIR", history_dir), \
             mock.patch.object(ai_telemetry_runs, "SESSION_LOG", session_log), \
             mock.patch.object(ai_mono, "AIMUX_HOME", run_dir.parent):
            ai.append_session(
                run_dir,
                "task",
                route(),
                launched=True,
                exit_code=0,
                command=["claude"],
                attempts=1,
                command_log="claude --model sonnet [prompt redacted]",
                launch_spec=make_spec(prompt_file=run_dir / "prompt.md"),
            )
        self.assertTrue(history_path.exists())
        lines = history_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(record["selected_model"], "anthropic-sonnet")
        self.assertEqual(record["display_model_name"], "Claude Sonnet")
        self.assertEqual(record["cli_model_arg_value"], "sonnet")
        self.assertEqual(record["handoff_mode"], "paste_after_launch")
        self.assertIn("transcript.log", record["transcript_path"])

    def test_record_launch_spec_persists_cli_value(self):
        run_dir = self.temp_run()
        spec = make_spec()
        ai.record_launch_spec(run_dir, spec, exit_code=0)
        handoff = json.loads((run_dir / f"handoff-{spec.run_id}.json").read_text(encoding="utf-8"))
        self.assertEqual(handoff["cli_model_arg_value"], "sonnet")
        self.assertEqual(handoff["display_model_name"], "Claude Sonnet")


class DoctorAndDiscoveryTests(unittest.TestCase):
    def test_models_doctor_renders_resolved_cli_values(self):
        cfg = {
            "routing": {"mode": "balanced"},
            "cooldowns": {"persist": False},
            "tool_commands": {"claude_code": "true"},  # `true` always exists; treated as the tool command
            "tools": {"claude_code": {"command": "true", "enabled": True, "model_arg": "--model"}},
            "ui": {"use_rich": False, "use_color": False, "show_section_borders": True, "terminal_width": 120},
            "models": [
                {
                    "id": "anthropic-sonnet",
                    "display_name": "Claude Sonnet",
                    "provider": "anthropic",
                    "tool": "claude_code",
                    "cli_model_arg_value": "sonnet",
                    "tool_model_id": "sonnet",
                    "capabilities": {"review": 9},
                },
            ],
        }
        output = io.StringIO()
        renderer = ai.TerminalRenderer(cfg, file=output, width=120)
        with mock.patch.object(ai_doctor, "load_config", return_value=cfg):
            ai.models_doctor(renderer)
        text = output.getvalue()
        self.assertIn("Model Doctor", text)
        self.assertIn("anthropic-sonnet", text)
        self.assertIn("Claude Sonnet", text)
        self.assertIn("CLI value: sonnet", text)

    def test_models_doctor_marks_unconfigured_cli_value_as_unvalidated(self):
        cfg = {
            "routing": {"mode": "balanced"},
            "cooldowns": {"persist": False},
            "tool_commands": {"opencode": "true"},
            "tools": {"opencode": {"command": "true", "enabled": True, "model_arg": "--model"}},
            "ui": {"use_rich": False, "use_color": False, "show_section_borders": True, "terminal_width": 120},
            "models": [
                {
                    "id": "opencode-default",
                    "display_name": "OpenCode Default",
                    "provider": "opencode",
                    "tool": "opencode",
                    "cli_model_arg_value": None,
                    "tool_model_id": None,
                    "capabilities": {"coding": 8},
                    "validated": True,
                },
            ],
        }
        output = io.StringIO()
        renderer = ai.TerminalRenderer(cfg, file=output, width=120)
        with mock.patch.object(ai_doctor, "load_config", return_value=cfg):
            ai.models_doctor(renderer)
        text = output.getvalue()
        self.assertIn("CLI value: (omitted", text)
        self.assertIn("validated", text)


if __name__ == "__main__":
    unittest.main()
