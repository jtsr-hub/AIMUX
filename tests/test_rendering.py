import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai


def render_config(style="normal", width=100, icons=True):
    return {
        "routing": {"mode": "balanced", "max_attempts": 3},
        "cooldowns": {"persist": True, "usage_limit_minutes": 240, "rate_limit_minutes": 30},
        "tool_commands": {"python": "python3"},
        "ui": {
            "style": style,
            "use_rich": False,
            "use_color": False,
            "show_icons": icons,
            "show_section_borders": True,
            "show_model_reason": True,
            "show_fallbacks": True,
            "max_reason_items_normal": 2,
            "terminal_width": width,
        },
        "models": [],
    }


def profile(model_id="claude-sonnet", provider="anthropic", priority=90):
    return ai.ModelProfile(
        id=model_id,
        provider=provider,
        tool="python",
        capabilities={"review": 9, "coding": 8, "reasoning": 8, "debugging": 8, "tool_use": 8},
        priority=priority,
        strengths=["review", "reasoning", "coding"],
    )


def scored(model, score):
    return ai.ScoredModel(model, score, score - 1, score - 1, ["review"], ["strong review capability", "tool available"])


def decision():
    primary = scored(profile("claude-sonnet", "anthropic", 90), 9.42)
    fallback = scored(profile("gpt-5.5", "openai", 85), 8.81)
    return ai.RoutingDecision(
        primary=primary,
        fallbacks=[fallback],
        ranked_candidates=[primary, fallback],
        reasons=["strong review capability", "good reasoning/cost balance", "tool available"],
    )


class RenderingTests(unittest.TestCase):
    def renderer(self, style="normal", width=100, icons=True):
        output = io.StringIO()
        return ai.TerminalRenderer(render_config(style, width, icons), file=output, width=width), output

    def test_renderer_produces_separate_lifecycle_sections(self):
        renderer, output = self.renderer()
        renderer.workflow_detected("review")
        renderer.context_loaded(ai.ContextBundle(["git status", "git diff"], "diff"))
        renderer.model_selected(decision(), ai.RoutingRequest("review"))
        renderer.launch_started("claude_code", "claude-sonnet", "anthropic")
        text = output.getvalue()
        self.assertIn("Workflow", text)
        self.assertIn("Context", text)
        self.assertIn("Model Selection", text)
        self.assertIn("Launch", text)

    def test_compact_mode_suppresses_detailed_reasons(self):
        renderer, output = self.renderer("compact")
        renderer.model_selected(decision(), ai.RoutingRequest("review"))
        text = output.getvalue()
        self.assertIn("Model: claude-sonnet via python", text)
        self.assertNotIn("Reason:", text)
        self.assertNotIn("strong review capability", text)

    def test_normal_mode_shows_selected_model_and_fallback_count(self):
        renderer, output = self.renderer()
        renderer.model_selected(decision(), ai.RoutingRequest("review"))
        text = output.getvalue()
        self.assertIn("Selected: claude-sonnet", text)
        self.assertIn("Fallbacks: 1 available", text)

    def test_verbose_mode_shows_candidate_scores(self):
        renderer, output = self.renderer("verbose")
        renderer.model_selected(decision(), ai.RoutingRequest("review", context_token_estimate=18420))
        text = output.getvalue()
        self.assertIn("Top candidates", text)
        self.assertIn("score 9.42", text)

    def test_debug_mode_shows_raw_details(self):
        renderer, output = self.renderer("debug")
        renderer.model_selected(decision(), ai.RoutingRequest("review"))
        self.assertIn("raw: capability", output.getvalue())

    def test_fallback_event_renders_failure_cooldown_and_next_model_separately(self):
        renderer, output = self.renderer()
        failure = ai.FailureInfo(ai.FailureType.USAGE_LIMIT, 1, "usage limit reached")
        renderer.model_failed("claude-sonnet", failure)
        record = ai.CooldownRecord("provider", "anthropic", "usage_limit", ai.utc_now().isoformat(), (ai.utc_now() + dt.timedelta(minutes=240)).isoformat(), "claude-sonnet", "")
        renderer.cooldown_applied(record)
        renderer.fallback_started("claude-sonnet", failure, decision())
        text = output.getvalue()
        self.assertIn("Model Failed", text)
        self.assertIn("Cooldown", text)
        self.assertIn("Fallback", text)
        self.assertIn("Switching to: claude-sonnet", text)

    def test_external_output_boundaries_are_rendered(self):
        renderer, output = self.renderer()
        renderer.external_output_start("claude_code")
        renderer.external_output_end(0, "claude_code")
        text = output.getvalue()
        self.assertIn("Claude Code", text)
        self.assertIn("End Claude Code: exit 0", text)

    def test_narrow_terminal_uses_simple_separators(self):
        renderer, output = self.renderer(width=60)
        renderer.workflow_detected("review")
        text = output.getvalue()
        self.assertIn("-- Workflow --", text)
        self.assertNotIn("┌", text)

    def test_models_show_availability_and_cooldown_status(self):
        cfg = render_config()
        cfg["models"] = [
            {"id": "claude-sonnet", "provider": "anthropic", "tool": "python", "capabilities": {"review": 9}, "strengths": ["review"]},
            {"id": "gpt-5.5", "provider": "openai", "tool": "python", "capabilities": {"review": 8}, "strengths": ["coding"]},
        ]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        manager = ai.CooldownManager(cfg, Path(tmp.name) / "cooldowns.json")
        manager.apply_failure(ai.load_models(cfg)[1], ai.FailureInfo(ai.FailureType.RATE_LIMIT, 1, "rate limit"))
        renderer, output = self.renderer()
        renderer.models(cfg, ai.load_models(cfg), manager)
        text = output.getvalue()
        self.assertIn("status: available", text)
        self.assertIn("status: cooldown until", text)

    def test_why_explains_last_model_selection(self):
        renderer, output = self.renderer()
        renderer.why(
            {
                "selected_model": "claude-sonnet",
                "reason": ["best available review score", "balanced cost/speed"],
                "ranked_candidates": [
                    {"id": "claude-sonnet", "score": 9.42},
                    {"id": "gpt-5.5", "score": 8.81, "reasons": ["slightly lower review score"]},
                ],
            }
        )
        text = output.getvalue()
        self.assertIn("Why This Model", text)
        self.assertIn("Selected: claude-sonnet", text)
        self.assertIn("gpt-5.5", text)

    def test_errors_are_structured_panels(self):
        renderer, output = self.renderer()
        renderer.error("Could not load git diff", {"reason": "not a git repository", "next_step": "Run inside a git repository."})
        text = output.getvalue()
        self.assertIn("Error", text)
        self.assertIn("Reason: not a git repository", text)
        self.assertIn("Next step:", text)

    def test_icons_can_be_disabled(self):
        renderer, output = self.renderer(icons=False)
        renderer.context_loaded(ai.ContextBundle(["git status"], "status"))
        text = output.getvalue()
        self.assertIn("OK git_status", text)
        self.assertNotIn("✓", text)


if __name__ == "__main__":
    unittest.main()
