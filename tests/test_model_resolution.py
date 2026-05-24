import json
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai


def model_entry(**overrides):
    base = {
        "id": "anthropic-sonnet",
        "display_name": "Claude Sonnet",
        "provider": "anthropic",
        "tool": "claude_code",
        "family": "claude",
        "internal_aliases": ["claude-sonnet", "sonnet"],
        "cli_model_arg_value": "sonnet",
        "tool_model_id": "sonnet",
        "enabled": True,
        "validated": False,
        "source": "built_in_alias",
        "capabilities": {
            "reasoning": 8,
            "coding": 8,
            "debugging": 8,
            "review": 9,
            "architecture": 8,
            "summarization": 8,
            "long_context": 8,
            "tool_use": 9,
        },
        "cost_tier": "medium",
        "latency_tier": "medium",
        "context_window": 200000,
        "priority": 90,
        "supports_interactive": True,
        "cooldown_scope": "provider",
    }
    base.update(overrides)
    return base


def base_config(models, **overrides):
    cfg = {
        "routing": {"mode": "balanced", "max_attempts": 3},
        "cooldowns": {"persist": False},
        "handoff": {"default_mode": "auto"},
        "tool_commands": {"claude_code": "claude", "opencode": "opencode"},
        "tools": {
            "claude_code": {
                "command": "claude",
                "enabled": True,
                "prompt_mode": "paste_after_launch",
                "model_arg": "--model",
            },
            "opencode": {
                "command": "opencode",
                "enabled": True,
                "prompt_mode": "paste_after_launch",
                "model_arg": "--model",
            },
        },
        "models": models,
    }
    cfg.update(overrides)
    return cfg


class ModelResolutionTests(unittest.TestCase):
    def temp_run(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_anthropic_sonnet_resolves_to_sonnet_cli_value(self):
        cfg = base_config([model_entry()])
        model = ai.load_models(cfg)[0]
        tool_cfg = ai.tool_runtime_config(cfg, "claude_code")
        self.assertEqual(ai.model_cli_name(tool_cfg, model.id, model), "sonnet")

    def test_anthropic_opus_resolves_to_opus_cli_value(self):
        cfg = base_config([model_entry(id="anthropic-opus", cli_model_arg_value="opus", tool_model_id="opus", display_name="Claude Opus")])
        model = ai.load_models(cfg)[0]
        tool_cfg = ai.tool_runtime_config(cfg, "claude_code")
        self.assertEqual(ai.model_cli_name(tool_cfg, model.id, model), "opus")

    def test_opencode_default_omits_model_arg(self):
        entry = model_entry(
            id="opencode-default",
            display_name="OpenCode Default",
            provider="opencode",
            tool="opencode",
            cli_model_arg_value=None,
            tool_model_id=None,
            internal_aliases=[],
        )
        cfg = base_config([entry])
        model = ai.load_models(cfg)[0]
        tool_cfg = ai.tool_runtime_config(cfg, "opencode")
        argv: list[str] = ["opencode"]
        ai.append_model_arg(argv, tool_cfg, model.id, model)
        self.assertEqual(argv, ["opencode"])

    def test_null_cli_value_omits_model_arg(self):
        entry = model_entry(cli_model_arg_value=None, tool_model_id=None, internal_aliases=[])
        cfg = base_config([entry])
        model = ai.load_models(cfg)[0]
        tool_cfg = ai.tool_runtime_config(cfg, "claude_code")
        argv: list[str] = ["claude"]
        ai.append_model_arg(argv, tool_cfg, model.id, model)
        self.assertEqual(argv, ["claude"])

    def test_cli_value_set_passes_configured_value_not_internal_id(self):
        entry = model_entry(id="anthropic-sonnet", cli_model_arg_value="sonnet")
        cfg = base_config([entry])
        model = ai.load_models(cfg)[0]
        tool_cfg = ai.tool_runtime_config(cfg, "claude_code")
        argv: list[str] = ["claude"]
        ai.append_model_arg(argv, tool_cfg, model.id, model)
        self.assertEqual(argv, ["claude", "--model", "sonnet"])
        self.assertNotIn("anthropic-sonnet", argv)

    def test_invalid_model_name_classified(self):
        info = ai.classify_failure(1, "Error: invalid model 'foo'")
        self.assertEqual(info.failure_type, ai.FailureType.INVALID_MODEL_NAME)

    def test_invalid_model_name_excludes_model_on_fallback(self):
        cfg = base_config([
            model_entry(id="m1", priority=95),
            model_entry(id="m2", display_name="M2", priority=80, internal_aliases=[]),
        ])
        request = ai.RoutingRequest(workflow="review", routing_mode="balanced")
        model = ai.load_models(cfg)[0]
        next_req = ai.next_request_after_failure(request, model, ai.FailureInfo(ai.FailureType.INVALID_MODEL_NAME, 1, "invalid model"), cfg)
        self.assertIn("m1", next_req.excluded_models)

    def test_normalize_user_model_input_matches_internal_alias(self):
        cfg = base_config([model_entry()])
        models = ai.load_models(cfg)
        self.assertEqual(ai.normalize_user_model_input("claude-sonnet", models), "anthropic-sonnet")
        self.assertEqual(ai.normalize_user_model_input("Claude Sonnet", models), "anthropic-sonnet")
        self.assertEqual(ai.normalize_user_model_input("anthropic-sonnet", models), "anthropic-sonnet")
        self.assertIsNone(ai.normalize_user_model_input("nope", models))

    def test_route_includes_display_name_and_cli_value(self):
        cfg = base_config([model_entry()])
        request = ai.RoutingRequest(workflow="review", routing_mode="balanced")
        decision = ai.select_routing_decision(cfg, request)
        route = ai.attempt_to_route(cfg, "review", "balanced", decision.primary, decision.fallbacks, decision.reasons)
        self.assertEqual(route.display_name, "Claude Sonnet")
        self.assertEqual(route.cli_model_arg_value, "sonnet")

    def test_build_launch_spec_carries_display_name_and_cli_value(self):
        cfg = base_config([model_entry()])
        request = ai.RoutingRequest(workflow="review", routing_mode="balanced")
        decision = ai.select_routing_decision(cfg, request)
        route = ai.attempt_to_route(cfg, "review", "balanced", decision.primary, decision.fallbacks, decision.reasons)
        spec = ai.build_launch_spec(cfg, route, "final prompt body", self.temp_run(), model=decision.primary.model)
        self.assertEqual(spec.cli_model_arg_value, "sonnet")
        self.assertEqual(spec.display_model_name, "Claude Sonnet")
        self.assertIn("--model", spec.argv)
        self.assertIn("sonnet", spec.argv)
        self.assertNotIn("anthropic-sonnet", spec.argv)


if __name__ == "__main__":
    unittest.main()
