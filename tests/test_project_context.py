import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aimux as ai
# The runtime-mutable state monkey-patched below lives in `_monolith` (paths)
# and in `aimux.project.context` (the analyzer helper).
import aimux._monolith as ai_mono
import aimux.project.context as ai_project


class ProjectContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self._orig_contexts_dir = ai_mono.CONTEXTS_DIR
        ai_mono.CONTEXTS_DIR = self.tmp / "contexts"
        self._orig_project_root = ai_mono.PROJECT_ROOT
        ai_mono.PROJECT_ROOT = self.tmp / "myproj"
        ai_mono.PROJECT_ROOT.mkdir()

    def tearDown(self):
        ai_mono.CONTEXTS_DIR = self._orig_contexts_dir
        ai_mono.PROJECT_ROOT = self._orig_project_root

    def test_project_context_path_is_sharded_by_slug(self):
        path = ai.project_context_path()
        self.assertTrue(str(path).startswith(str(ai_mono.CONTEXTS_DIR)))
        self.assertTrue(str(path).endswith("context.md"))
        self.assertIn(ai.project_slug(ai_mono.PROJECT_ROOT), str(path))

    def test_init_creates_template_when_missing(self):
        path, created = ai.init_project_context(analyze=False)
        self.assertTrue(created)
        self.assertTrue(path.exists())
        text = path.read_text(encoding="utf-8")
        self.assertIn("# myproj", text)
        self.assertIn("## Project Overview", text)
        self.assertIn("## Goals", text)
        self.assertIn(ai.CONTEXT_ACTIVITY_MARKER, text)
        self.assertIn("<describe this project in 1-3 lines>", text)

    def test_init_with_analyze_replaces_placeholder_when_helper_returns_text(self):
        original = ai_project.analyze_project_for_init
        ai_project.analyze_project_for_init = lambda timeout_seconds=120: "A test project that ships X for Y."
        try:
            path, created = ai.init_project_context(analyze=True)
        finally:
            ai_project.analyze_project_for_init = original
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("<describe this project in 1-3 lines>", text)
        self.assertIn("A test project that ships X for Y.", text)

    def test_init_with_analyze_keeps_placeholder_when_helper_fails(self):
        original = ai_project.analyze_project_for_init
        ai_project.analyze_project_for_init = lambda timeout_seconds=120: None
        try:
            ai.init_project_context(analyze=True)
        finally:
            ai_project.analyze_project_for_init = original
        text = ai.read_project_context()
        self.assertIn("<describe this project in 1-3 lines>", text)

    def test_init_is_idempotent_and_preserves_user_edits(self):
        path, _ = ai.init_project_context(analyze=False)
        path.write_text("# my custom header\n\n" + ai.CONTEXT_ACTIVITY_MARKER + "\n", encoding="utf-8")
        path2, created = ai.init_project_context(analyze=False)
        self.assertEqual(path, path2)
        self.assertFalse(created)
        self.assertIn("# my custom header", path.read_text(encoding="utf-8"))

    def test_append_context_entry_adds_block(self):
        ai.init_project_context(analyze=False)
        ai.append_context_entry("plan", "opencode", "gpt-5-5", "fix the table", "exit 0")
        text = ai.read_project_context()
        self.assertIn("plan  opencode/gpt-5-5", text)
        self.assertIn("**Prompt:** fix the table", text)
        self.assertIn("**Outcome:** exit 0", text)

    def test_append_preserves_user_header(self):
        path, _ = ai.init_project_context(analyze=False)
        original = "# custom\n\nMy notes about the project\n\n" + ai.CONTEXT_ACTIVITY_MARKER + "\n"
        path.write_text(original, encoding="utf-8")
        ai.append_context_entry("plan", "opencode", "gpt-5-5", "x", "exit 0")
        text = ai.read_project_context()
        self.assertIn("My notes about the project", text)

    def test_truncates_to_max_entries(self):
        ai.init_project_context(analyze=False)
        for i in range(ai.CONTEXT_MAX_ENTRIES + 5):
            ai.append_context_entry("plan", "opencode", "gpt-5-5", f"prompt {i}", "exit 0")
        text = ai.read_project_context()
        self.assertNotIn("prompt 0", text)
        self.assertNotIn("prompt 4", text)
        self.assertIn(f"prompt {ai.CONTEXT_MAX_ENTRIES + 4}", text)
        entry_count = text.count("### ")
        self.assertEqual(entry_count, ai.CONTEXT_MAX_ENTRIES)

    def test_append_includes_summary_when_provided(self):
        ai.init_project_context(analyze=False)
        ai.append_context_entry("plan", "claude", "sonnet", "do it", "exit 0", summary="Edited foo.tsx")
        self.assertIn("**Summary:** Edited foo.tsx", ai.read_project_context())

    def test_read_returns_empty_when_no_file(self):
        self.assertEqual(ai.read_project_context(), "")

    def test_append_auto_creates_file_when_missing(self):
        ai.append_context_entry("plan", "opencode", "x", "first prompt", "exit 0")
        path = ai.project_context_path()
        self.assertTrue(path.exists())
        self.assertIn("## Project Overview", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
