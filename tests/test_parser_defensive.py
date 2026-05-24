"""Defensive parsing for ``_parse_oneshot_response``.

The Claude Code JSON envelope can drift between releases — these tests
codify the desired behaviour: never crash, surface a warning, fall back
to estimates when fields are missing or have wrong types.
"""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aimux.launchers.oneshot import OneShotTelemetry, _parse_oneshot_response


def _parse(stdout: str):
    buf = io.StringIO()
    with redirect_stderr(buf):
        text, telemetry = _parse_oneshot_response(stdout)
    return text, telemetry, buf.getvalue()


class ParseResponseTests(unittest.TestCase):
    def test_plain_text_pass_through(self):
        text, telemetry, stderr = _parse("hello world\n")
        self.assertEqual(text, "hello world")
        self.assertIsNone(telemetry.tokens_prompt)
        self.assertIsNone(telemetry.tokens_completion)
        self.assertIsNone(telemetry.cost_usd)
        self.assertEqual(telemetry.schema_warnings, [])
        self.assertEqual(stderr, "")

    def test_empty_input_returns_empty_text_no_warnings(self):
        text, telemetry, stderr = _parse("")
        self.assertEqual(text, "")
        self.assertEqual(telemetry.schema_warnings, [])
        self.assertEqual(stderr, "")

    def test_well_formed_envelope_populates_telemetry(self):
        payload = json.dumps({
            "result": "the answer",
            "usage": {"input_tokens": 100, "output_tokens": 42},
            "total_cost_usd": 0.0123,
        })
        text, telemetry, stderr = _parse(payload)
        self.assertEqual(text, "the answer")
        self.assertEqual(telemetry.tokens_prompt, 100)
        self.assertEqual(telemetry.tokens_completion, 42)
        self.assertAlmostEqual(telemetry.cost_usd, 0.0123)
        self.assertEqual(telemetry.schema_warnings, [])
        self.assertEqual(stderr, "")

    def test_missing_usage_warns_but_extracts_text(self):
        payload = json.dumps({"result": "ok"})
        text, telemetry, stderr = _parse(payload)
        self.assertEqual(text, "ok")
        self.assertIn("`usage` block missing", " ".join(telemetry.schema_warnings))
        self.assertIn("aimux: one-shot telemetry parse drifted", stderr)

    def test_usage_wrong_type_warns_and_keeps_estimates_empty(self):
        payload = json.dumps({"result": "x", "usage": "not a dict"})
        text, telemetry, stderr = _parse(payload)
        self.assertEqual(text, "x")
        self.assertIsNone(telemetry.tokens_prompt)
        self.assertTrue(any("`usage` is str" in w for w in telemetry.schema_warnings))
        self.assertIn("aimux: one-shot telemetry parse drifted", stderr)

    def test_partial_usage_dict_keeps_known_tokens(self):
        payload = json.dumps({
            "result": "partial",
            "usage": {"input_tokens": 50},  # output_tokens missing
            "total_cost_usd": 0.001,
        })
        text, telemetry, stderr = _parse(payload)
        self.assertEqual(telemetry.tokens_prompt, 50)
        self.assertIsNone(telemetry.tokens_completion)
        self.assertTrue(any("output_tokens" in w for w in telemetry.schema_warnings))

    def test_result_field_wrong_type_does_not_crash(self):
        payload = json.dumps({"result": 42, "usage": {"input_tokens": 1, "output_tokens": 1}, "total_cost_usd": 0})
        text, telemetry, stderr = _parse(payload)
        self.assertIn("`result` field is int", " ".join(telemetry.schema_warnings))
        # Still produces some text (the str() coercion) even though we warned.
        self.assertEqual(text, "42")

    def test_completely_invalid_json_falls_through_as_text(self):
        text, telemetry, stderr = _parse("{not valid json}")
        # Falls back to treating the input as plain text; no JSON-schema warnings.
        self.assertEqual(text, "{not valid json}")
        self.assertEqual(telemetry.schema_warnings, [])


if __name__ == "__main__":
    unittest.main()
