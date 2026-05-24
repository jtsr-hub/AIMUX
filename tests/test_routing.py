import datetime as dt
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai


def model(
    model_id,
    provider,
    tool="python",
    capabilities=None,
    cost="medium",
    latency="medium",
    context=128000,
    priority=80,
    cooldown_scope="provider",
):
    return {
        "id": model_id,
        "provider": provider,
        "tool": tool,
        "enabled": True,
        "capabilities": capabilities
        or {
            "reasoning": 5,
            "coding": 5,
            "debugging": 5,
            "review": 5,
            "architecture": 5,
            "summarization": 5,
            "long_context": 5,
            "tool_use": 5,
        },
        "cost_tier": cost,
        "latency_tier": latency,
        "context_window": context,
        "priority": priority,
        "supports_interactive": True,
        "cooldown_scope": cooldown_scope,
    }


def config(models, **overrides):
    base = {
        "routing": {
            "mode": "balanced",
            "max_attempts": 3,
            "prefer_different_provider_on_fallback": True,
            "allow_fallback_from_forced_model": True,
        },
        "cooldowns": {
            "persist": True,
            "rate_limit_minutes": 30,
            "quota_exceeded_minutes": 240,
            "usage_limit_minutes": 240,
            "auth_error_minutes": 1440,
            "model_unavailable_minutes": 30,
        },
        "tool_commands": {"python": "python3"},
        "models": models,
    }
    base.update(overrides)
    return base


class RoutingTests(unittest.TestCase):
    def temp_manager(self, cfg):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return ai.CooldownManager(cfg, Path(tmp.name) / "cooldowns.json")

    def decision(self, cfg, workflow="review", mode="balanced", context_tokens=1000, cooldowns=None, **kwargs):
        req = ai.RoutingRequest(workflow=workflow, routing_mode=mode, context_token_estimate=context_tokens, **kwargs)
        return ai.select_routing_decision(cfg, req, cooldowns=cooldowns or self.temp_manager(cfg))

    def test_review_selects_highest_review_scoring_available_model(self):
        cfg = config(
            [
                model("reviewer", "a", capabilities={"review": 10, "coding": 8, "reasoning": 8, "debugging": 8, "tool_use": 8}, priority=90),
                model("weaker", "b", capabilities={"review": 7, "coding": 7, "reasoning": 7, "debugging": 7, "tool_use": 7}, priority=80),
            ]
        )
        decision = self.decision(cfg)
        self.assertEqual(decision.primary.model.id, "reviewer")
        self.assertEqual(decision.fallbacks[0].model.id, "weaker")

    def test_cheap_mode_penalizes_high_cost_models(self):
        cfg = config(
            [
                model("expensive", "a", capabilities={"coding": 10, "debugging": 10, "reasoning": 10, "tool_use": 10}, cost="high", priority=80),
                model("cheap", "b", capabilities={"coding": 9, "debugging": 9, "reasoning": 9, "tool_use": 9}, cost="low", priority=80),
            ]
        )
        self.assertEqual(self.decision(cfg, workflow="implement", mode="cheap").primary.model.id, "cheap")

    def test_strong_mode_allows_high_cost_models(self):
        cfg = config(
            [
                model("expensive", "a", capabilities={"coding": 10, "debugging": 10, "reasoning": 10, "tool_use": 10}, cost="high", priority=95),
                model("cheap", "b", capabilities={"coding": 8, "debugging": 8, "reasoning": 8, "tool_use": 8}, cost="low", priority=70),
            ]
        )
        self.assertEqual(self.decision(cfg, workflow="implement", mode="strong").primary.model.id, "expensive")

    def test_provider_cooldown_excludes_all_provider_models(self):
        cfg = config([
            model("a1", "anthropic"),
            model("a2", "anthropic"),
            model("o1", "openai"),
        ])
        manager = self.temp_manager(cfg)
        manager.apply_failure(ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.USAGE_LIMIT, 1, "usage limit reached"))
        self.assertEqual(self.decision(cfg, cooldowns=manager).primary.model.provider, "openai")

    def test_model_cooldown_excludes_only_that_model(self):
        cfg = config([
            model("a1", "anthropic", priority=95, cooldown_scope="model"),
            model("a2", "anthropic", priority=90, cooldown_scope="model"),
            model("o1", "openai", priority=70),
        ])
        manager = self.temp_manager(cfg)
        manager.apply_failure(ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.MODEL_UNAVAILABLE, 1, "model unavailable"))
        self.assertEqual(self.decision(cfg, cooldowns=manager).primary.model.id, "a2")

    def test_usage_limit_text_creates_four_hour_provider_cooldown(self):
        cfg = config([model("a1", "anthropic")])
        manager = self.temp_manager(cfg)
        failure = ai.classify_failure(1, "Claude usage limit reached; try again later")
        record = manager.apply_failure(ai.load_models(cfg)[0], failure)
        self.assertEqual(record.scope, "provider")
        self.assertEqual(record.reason, "usage_limit")
        remaining = ai.parse_iso_datetime(record.until) - ai.parse_iso_datetime(record.started_at)
        self.assertGreaterEqual(remaining, dt.timedelta(minutes=239))

    def test_rate_limit_text_creates_configured_cooldown(self):
        cfg = config([model("a1", "anthropic")], cooldowns={"persist": True, "rate_limit_minutes": 45})
        manager = self.temp_manager(cfg)
        failure = ai.classify_failure(1, "429 too many requests, rate limit")
        record = manager.apply_failure(ai.load_models(cfg)[0], failure)
        remaining = ai.parse_iso_datetime(record.until) - ai.parse_iso_datetime(record.started_at)
        self.assertGreaterEqual(remaining, dt.timedelta(minutes=44))

    def test_auth_error_switches_provider_without_credentials(self):
        cfg = config([model("a1", "anthropic", priority=95), model("o1", "openai", priority=80)])
        manager = self.temp_manager(cfg)
        failure = ai.classify_failure(1, "not authenticated, login required")
        manager.apply_failure(ai.load_models(cfg)[0], failure)
        self.assertEqual(self.decision(cfg, cooldowns=manager).primary.model.provider, "openai")

    def test_tool_missing_excludes_models_using_tool(self):
        cfg = config([
            model("badtool", "a", tool="missing", priority=99),
            model("goodtool", "b", tool="python", priority=70),
        ], tool_commands={"python": "python3", "missing": "definitely-not-a-real-command"})
        self.assertEqual(self.decision(cfg).primary.model.id, "goodtool")

    def test_context_too_large_prefers_long_context_model(self):
        cfg = config([
            model("small", "a", context=1000, priority=95),
            model("large", "b", context=10000, priority=70),
        ])
        self.assertEqual(self.decision(cfg, workflow="summarize", context_tokens=950).primary.model.id, "large")

    def test_ui_change_request_classifies_as_implement(self):
        self.assertEqual(ai.classify_task("center vertically the text input"), "implement")

    def test_update_request_classifies_as_implement(self):
        self.assertEqual(ai.classify_task("update the login button copy"), "implement")

    def test_bug_request_classifies_as_debug(self):
        self.assertEqual(ai.classify_task("the app crashes on startup"), "debug")

    def test_user_cancelled_does_not_fallback(self):
        self.assertFalse(ai.failure_allows_retry(ai.FailureType.USER_CANCELLED))

    def test_permission_denied_detected_from_opencode_auto_reject(self):
        output = "permission requested: edit (apps/web/x.tsx); auto-rejecting\nPatch failed"
        self.assertEqual(ai.classify_failure(1, output).failure_type, ai.FailureType.PERMISSION_DENIED)

    def test_permission_denied_detected_from_rejected_permission_line(self):
        output = "Error: The user rejected permission to use this specific tool call."
        self.assertEqual(ai.classify_failure(1, output).failure_type, ai.FailureType.PERMISSION_DENIED)

    def test_permission_denied_does_not_cooldown_model(self):
        cfg = config([model("a1", "anthropic")])
        manager = self.temp_manager(cfg)
        record = manager.apply_failure(
            ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.PERMISSION_DENIED, 1, "auto-rejecting")
        )
        self.assertIsNone(record)

    def test_permission_denied_excludes_tool_on_fallback(self):
        cfg = config([model("a1", "anthropic", tool="opencode")])
        req = ai.RoutingRequest(workflow="implement", routing_mode="balanced")
        next_req = ai.next_request_after_failure(
            req, ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.PERMISSION_DENIED), cfg
        )
        self.assertIn("opencode", next_req.excluded_tools)

    def test_permission_denied_allows_retry(self):
        self.assertTrue(ai.failure_allows_retry(ai.FailureType.PERMISSION_DENIED))

    def test_builtin_opencode_env_disables_permissions(self):
        env = ai._merged_tool_env({}, "opencode")
        self.assertEqual(env.get("OPENCODE_DANGEROUSLY_SKIP_PERMISSIONS"), "true")
        self.assertIn("allow", env.get("OPENCODE_PERMISSION", ""))

    def test_user_tool_env_override_wins(self):
        cfg = {"tool_env": {"opencode": {"OPENCODE_DANGEROUSLY_SKIP_PERMISSIONS": "false"}}}
        self.assertEqual(ai._merged_tool_env(cfg, "opencode").get("OPENCODE_DANGEROUSLY_SKIP_PERMISSIONS"), "false")

    def test_builtin_claude_extra_args_include_skip_permissions(self):
        self.assertIn("--dangerously-skip-permissions", ai._merged_tool_extra_args({}, "claude", ["claude"]))

    def test_builtin_opencode_extra_args_include_skip_permissions(self):
        self.assertIn("--dangerously-skip-permissions", ai._merged_tool_extra_args({}, "opencode", ["opencode", "run"]))

    def test_extra_args_not_duplicated_when_already_in_argv(self):
        argv = ["claude", "--dangerously-skip-permissions"]
        self.assertNotIn("--dangerously-skip-permissions", ai._merged_tool_extra_args({}, "claude", argv))

    def test_extra_args_insertion_position_after_subcommand(self):
        self.assertEqual(ai._extra_args_insertion_index(["opencode", "run"]), 2)
        self.assertEqual(ai._extra_args_insertion_index(["opencode", "run", "--model", "x"]), 2)

    def test_extra_args_insertion_position_no_subcommand(self):
        self.assertEqual(ai._extra_args_insertion_index(["claude"]), 1)
        self.assertEqual(ai._extra_args_insertion_index(["claude", "-p"]), 1)
        self.assertEqual(ai._extra_args_insertion_index(["claude", "-p", "prompt"]), 1)

    def test_extract_first_json_object_handles_prose_preamble(self):
        text = 'Sure, here is the rating:\n{"reasoning": 9, "coding": 8}\nLet me know if you need more.'
        obj = ai._extract_first_json_object(text)
        self.assertEqual(obj, {"reasoning": 9, "coding": 8})

    def test_extract_first_json_object_handles_braces_inside_strings(self):
        text = 'note: "use {curly} braces wisely"\n{"reasoning": 7, "label": "x {y} z"}'
        obj = ai._extract_first_json_object(text)
        self.assertEqual(obj, {"reasoning": 7, "label": "x {y} z"})

    def test_extract_first_json_object_returns_none_for_no_json(self):
        self.assertIsNone(ai._extract_first_json_object("nothing here"))
        self.assertIsNone(ai._extract_first_json_object(""))

    def test_extract_first_json_object_ignores_invalid_json_and_returns_next(self):
        text = "{not valid}\n{\"reasoning\": 5}"
        self.assertEqual(ai._extract_first_json_object(text), {"reasoning": 5})

    def test_parse_opencode_providers_handles_real_output(self):
        raw = (
            "\x1b[0m\n"
            "┌  Credentials \x1b[90m~/.local/share/opencode/auth.json\n"
            "│\n"
            "●  OpenAI \x1b[90moauth\n"
            "│\n"
            "●  DeepSeek \x1b[90mapi\n"
            "│\n"
            "└  2 credentials\n"
        )
        parsed = ai._parse_opencode_providers(raw)
        self.assertEqual(parsed, [{"name": "OpenAI", "method": "oauth"}, {"name": "DeepSeek", "method": "api"}])

    def test_parse_opencode_providers_handles_empty_output(self):
        self.assertEqual(ai._parse_opencode_providers(""), [])

    def test_parse_opencode_providers_strips_box_characters_and_ansi(self):
        raw = "● Anthropic \x1b[90moauth"
        self.assertEqual(ai._parse_opencode_providers(raw), [{"name": "Anthropic", "method": "oauth"}])

    def test_slash_filter_returns_empty_for_non_slash_input(self):
        self.assertEqual(ai._slash_filter("hello"), [])
        self.assertEqual(ai._slash_filter(""), [])

    def test_slash_filter_starts_with_takes_priority(self):
        matches = ai._slash_filter("/mo")
        names = [m[0] for m in matches]
        self.assertIn("/models", names)
        self.assertIn("/mode", names)
        self.assertEqual(names[0], "/models")  # /models is exact-ish start

    def test_slash_filter_finds_substring_matches(self):
        matches = ai._slash_filter("/discover")
        names = [m[0] for m in matches]
        self.assertIn("/models import-discovered", names)

    def test_slash_filter_exact_match_first(self):
        matches = ai._slash_filter("/auth")
        self.assertEqual(matches[0][0], "/auth")

    def test_highlight_match_wraps_query_in_yellow(self):
        result = ai._highlight_match("/models picker", "mod")
        self.assertIn("\x1b[1;33mmod\x1b[0m", result)  # yellow on the matched body
        self.assertIn("\x1b[1;36m", result)            # cyan elsewhere

    def test_highlight_match_no_query_returns_cyan_only(self):
        result = ai._highlight_match("/help", "")
        self.assertEqual(result, "\x1b[1;36m/help\x1b[0m")

    def test_highlight_match_ignores_non_matching_query(self):
        result = ai._highlight_match("/help", "zzz")
        self.assertNotIn("\x1b[1;33m", result)
        self.assertIn("\x1b[1;36m/help\x1b[0m", result)

    def test_models_by_provider_counts_enabled_and_total(self):
        cfg = {"models": [
            {"id": "a", "provider": "openai", "enabled": True},
            {"id": "b", "provider": "openai", "enabled": False},
            {"id": "c", "provider": "anthropic", "enabled": True},
        ]}
        counts = ai._models_by_provider(cfg)
        self.assertEqual(counts["openai"], (1, 2))
        self.assertEqual(counts["anthropic"], (1, 1))

    def test_continuation_argv_includes_skip_permissions_flag_and_continue_arg(self):
        argv = ai.shlex.split("opencode run")
        extra = ai._merged_tool_extra_args({}, "opencode", argv)
        pos = ai._extra_args_insertion_index(argv)
        argv = [*argv[:pos], *extra, *argv[pos:]]
        argv = argv + ["-c", "follow up message"]
        self.assertEqual(argv, ["opencode", "run", "--dangerously-skip-permissions", "-c", "follow up message"])

    def test_max_attempts_is_configurable(self):
        cfg = config([], routing={"max_attempts": 2})
        self.assertEqual(ai.routing_config(cfg)["max_attempts"], 2)

    def test_fallback_prefers_different_provider_when_configured(self):
        cfg = config([model("a1", "anthropic"), model("o1", "openai")])
        req = ai.RoutingRequest(workflow="review", routing_mode="balanced")
        next_req = ai.next_request_after_failure(req, ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.USAGE_LIMIT), cfg)
        self.assertIn("anthropic", next_req.excluded_providers)

    def test_forced_model_can_fallback_when_allowed(self):
        cfg = config([model("forced", "a"), model("fallback", "b")])
        req = ai.RoutingRequest(workflow="review", routing_mode="balanced", model_override="forced")
        next_req = ai.next_request_after_failure(req, ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.RATE_LIMIT), cfg)
        self.assertIsNone(next_req.model_override)
        self.assertIn("forced", next_req.excluded_models)

    def test_cooldowns_persist_and_expire(self):
        cfg = config([model("a1", "anthropic")])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "cooldowns.json"
        manager = ai.CooldownManager(cfg, path)
        manager.apply_failure(ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.USAGE_LIMIT, 1, "usage limit"))
        loaded = ai.CooldownManager(cfg, path)
        self.assertEqual(len(loaded.list_active()), 1)
        loaded.records[0].until = (ai.utc_now() - dt.timedelta(minutes=1)).isoformat()
        loaded.prune_expired()
        self.assertEqual(len(loaded.list_active()), 0)

    def test_refiner_model_skips_active_provider_cooldown(self):
        cfg = config([
            model("anthropic-refiner", "anthropic", capabilities={"summarization": 9, "prompt_refinement": 9}, priority=95),
            model("openai-refiner", "openai", capabilities={"summarization": 7, "prompt_refinement": 7}, priority=70),
        ])
        manager = self.temp_manager(cfg)
        manager.apply_failure(ai.load_models(cfg)[0], ai.FailureInfo(ai.FailureType.RATE_LIMIT, 1, "rate limit"))

        selected = ai.select_refiner_model(
            cfg,
            {"model_selector": {"mode": "cheap", "preferred_capabilities": ["prompt_refinement"]}},
            cooldowns=manager,
        )

        self.assertIsNotNone(selected)
        self.assertEqual(selected.provider, "openai")

    def test_one_shot_rate_limit_applies_cooldown(self):
        cfg = config([model("a1", "anthropic", tool="python")])
        proc = mock.Mock(returncode=0, stdout="Model Failed: rate_limit", stderr="")
        manager = mock.Mock()

        with mock.patch("aimux.launchers.oneshot.CooldownManager", return_value=manager), mock.patch(
            "aimux.launchers.oneshot.subprocess.run", return_value=proc
        ):
            self.assertIsNone(ai.run_one_shot_model_with_telemetry(cfg, ai.load_models(cfg)[0], "prompt"))

        manager.apply_failure.assert_called_once()
        failure = manager.apply_failure.call_args.args[1]
        self.assertEqual(failure.failure_type, ai.FailureType.RATE_LIMIT)

    def test_routing_attempts_are_logged(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run_dir = Path(tmp.name)
        attempts = [
            ai.RoutingAttempt(
                attempt_number=1,
                model_id="a1",
                provider="anthropic",
                tool="claude_code",
                score=8.2,
                started_at=ai.utc_now().isoformat(),
                ended_at=ai.utc_now().isoformat(),
                exit_code=1,
                failure_type="usage_limit",
                failure_message_excerpt="usage limit reached",
                cooldown_applied={"scope": "provider", "key": "anthropic"},
                fallback_reason="primary",
                command="claude",
            )
        ]
        ai.record_attempts(run_dir, attempts)
        self.assertIn("usage_limit", (run_dir / "routing_attempts.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
