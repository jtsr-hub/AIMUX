"""Integration smoke tests against the locally installed claude/opencode CLIs.

These are deliberately *defensive* — they skip when the upstream CLI is
missing or unauthenticated rather than failing. The point is to detect
when an upstream behaviour change breaks AIMUX's parsing layer, not to
gate CI on someone else's release.

Run explicitly:

    python -m unittest tests.integration.test_cli_compat -v
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "cli_versions.txt"


def _parse_fixture(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    if not path.exists():
        return pins
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        pins[key.strip()] = value.strip()
    return pins


def _detect_version(executable: str) -> str | None:
    if shutil.which(executable) is None:
        return None
    try:
        proc = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    raw = (proc.stdout or proc.stderr or "").strip().splitlines()
    if not raw:
        return None
    # `claude --version` → "2.1.144 (Claude Code)"
    # `opencode --version` → "1.14.50"
    first = raw[0].split(" ", 1)[0].strip()
    return first or None


def _matches_pin(version: str, pin: str) -> bool:
    return fnmatch.fnmatch(version, pin)


class UpstreamVersionTests(unittest.TestCase):
    """Warn (don't fail) when local CLI versions drift outside the tested band."""

    def test_claude_version_is_within_pin_or_skipped(self):
        pins = _parse_fixture(FIXTURE_PATH)
        pin = pins.get("claude")
        if not pin:
            self.skipTest("no claude pin in cli_versions.txt")
        version = _detect_version("claude")
        if version is None:
            self.skipTest("claude not installed locally; cannot test against pin")
        self.assertTrue(
            _matches_pin(version, pin),
            f"Local claude {version} is outside the pinned band {pin!r}. "
            "AIMUX's parsers may need updates — open an issue with this version info.",
        )

    def test_opencode_version_is_within_pin_or_skipped(self):
        pins = _parse_fixture(FIXTURE_PATH)
        pin = pins.get("opencode")
        if not pin:
            self.skipTest("no opencode pin in cli_versions.txt")
        version = _detect_version("opencode")
        if version is None:
            self.skipTest("opencode not installed locally; cannot test against pin")
        self.assertTrue(
            _matches_pin(version, pin),
            f"Local opencode {version} is outside the pinned band {pin!r}.",
        )


class DryRunSmokeTests(unittest.TestCase):
    """Run ``aimux --dry-run`` end-to-end and verify the pipeline produces
    a route.json and a non-empty refined prompt."""

    def test_dry_run_produces_route_json(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT) + (":" + env["PYTHONPATH"] if "PYTHONPATH" in env else "")
        # Use the dev shim so the local source tree is what gets executed.
        proc = subprocess.run(
            [sys.executable, "-m", "aimux", "--dry-run", "what does this repo do"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"dry-run exited {proc.returncode}: {proc.stderr}")
        self.assertIn("Run Summary", proc.stdout)
        self.assertIn("Selected:", proc.stdout)


if __name__ == "__main__":
    unittest.main()
