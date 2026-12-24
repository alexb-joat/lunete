# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The name of a Claude Code session in the lists of what waits for you, and the command that opens it again:
lunete/sources.py."""

import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from lunete import sources
from tests.test_questions import ask, write
from tests.test_stalls import stop_line

SESSION = "3f2a9c1e-5b7d-4c11-9a52-0d6e8f1b2c34"
SECRET = "sk-ant-api03-SUPERSECRETVALUE1234567890abcdef"


def titled(text, kind="ai-title"):
    """A made-up line in the shape github.com/sirmalloc/ccstatusline/issues/734 gives for both kinds."""
    return {"type": kind, {"ai-title": "aiTitle", "custom-title": "customTitle"}[kind]: text, "sessionId": SESSION}


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class SessionNameTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lunete-names-")).resolve()
        self.home = Path(tempfile.mkdtemp(prefix="lunete-names-claude-"))
        for d in (self.root, self.home):
            self.addCleanup(shutil.rmtree, d, True)
        self.t = sources.claude_code_project_dir(self.root, self.home) / f"{SESSION}.jsonl"

    def watcher(self):
        return sources.ClaudeCodeWatcher(self.root, self.home)

    def test_the_name_you_gave_wins_over_the_one_claude_code_wrote_and_the_last_of_each_counts(self):
        write(self.t, titled("Old title"), titled("Fix the cart total"))
        self.assertEqual(sources.session_title(self.t), "Fix the cart total")
        write(self.t, titled("cart", "custom-title"), titled("cart-fix", "custom-title"), titled("Fix the cart total"))
        self.assertEqual(sources.session_title(self.t), "cart-fix")

    def test_a_name_is_masked_put_on_one_line_and_cut(self):
        write(self.t, titled(f"Use {SECRET}\n now"))
        name = sources.session_title(self.t)
        self.assertNotIn("SUPERSECRET", name)
        self.assertNotIn("\n", name)
        write(self.t, titled("x y " * 200))
        self.assertLessEqual(len(sources.session_title(self.t)), 80)

    def test_no_name_a_broken_one_or_no_file_is_none(self):
        write(self.t, ask("t1"), {"type": "ai-title", "aiTitle": ["a"]}, {"type": "ai-title"}, titled("   "), raw=['{"type":"ai-title"', "[1]"])
        self.assertIsNone(sources.session_title(self.t))
        self.assertIsNone(sources.session_title(self.t.with_name("missing.jsonl")))

    def test_a_question_and_a_stop_carry_the_name_and_the_command_that_opens_the_session(self):
        write(self.t, titled("Fix the cart total"), ask("t1", when=now()))
        [q] = self.watcher().waiting_questions()
        self.assertEqual((q["title"], q["open"]), ("Fix the cart total", f"claude --resume {SESSION}"))
        write(self.t, titled("Fix the cart total"), json.loads(stop_line("u1", "limit", when=now())))
        [s] = self.watcher().waiting_stalls()
        self.assertEqual((s["title"], s["open"]), ("Fix the cart total", f"claude --resume {SESSION}"))

    def test_a_permission_prompt_carries_them_too(self):
        write(self.t, titled("Fix the cart total"))
        w = self.watcher()
        w.prompts_file = self.home / "permission-prompts.jsonl"
        w.prompts_file.write_text(json.dumps({"at": datetime.now(timezone.utc).timestamp(), "session": SESSION, "cwd": str(self.root),
                                              "transcript": str(self.t), "message": "Claude needs your permission"}) + "\n")
        [p] = w.waiting_permissions()
        self.assertEqual((p["title"], p["open"]), ("Fix the cart total", f"claude --resume {SESSION}"))

    def test_a_file_name_that_is_no_session_id_gives_no_command(self):
        """The name goes into a command someone pastes in a shell: only an id Claude Code could have made gets there."""
        for name in ("a; rm -rf b", "$(id)", "--help", "s1"):
            self.assertIsNone(sources.open_command(name), name)
        self.assertEqual(sources.open_command(SESSION), f"claude --resume {SESSION}")


if __name__ == "__main__":
    unittest.main()
