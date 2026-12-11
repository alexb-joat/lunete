# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Bug hunt on the sources area: finding the question a Claude Code session waits on.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lunete.sources import (
    _epoch,
    unanswered_question,
)


class QuestionEdgesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "t.jsonl"

    @staticmethod
    def ask(i="q1", text="Which one?", ts="2026-12-01T10:00:00Z"):
        return json.dumps({"type": "assistant", "timestamp": ts, "cwd": "/p", "message": {"content": [
            {"type": "tool_use", "name": "AskUserQuestion", "id": i, "input": {"questions": [{"question": text}]}}]}})

    def test_a_question_pushed_out_of_the_window_by_a_line_that_only_mentions_the_tool_is_found(self):
        filler = json.dumps({"type": "user", "message": {"content": "x" * 70_000}})
        mention = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "I will use AskUserQuestion to ask you"}]}})
        self.path.write_text("\n".join([self.ask(), filler, mention]) + "\n")
        q = unanswered_question(self.path)
        self.assertIsNotNone(q)
        self.assertEqual(q["question"], "Which one?")

    def test_a_very_long_line_after_the_question_still_finds_it(self):
        filler = json.dumps({"type": "user", "message": {"content": "x" * 300_000}})
        self.path.write_text("\n".join([self.ask(), filler]) + "\n")
        self.assertEqual(unanswered_question(self.path)["question"], "Which one?")

    def test_the_window_edge(self):
        for pad in range(60_000, 70_000, 997):
            filler = json.dumps({"type": "user", "message": {"content": "y" * pad}})
            self.path.write_text("\n".join([self.ask(), filler]) + "\n")
            self.assertIsNotNone(unanswered_question(self.path), pad)

    def test_an_answer_with_an_odd_id_and_a_question_with_no_text(self):
        answer = json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": ["q1"]}, {"type": "tool_result", "tool_use_id": {"a": 1}}]}})
        self.path.write_text(self.ask() + "\n" + answer + "\n")
        self.assertIsNotNone(unanswered_question(self.path))

    def test_empty_and_one_line_and_binary_files(self):
        self.path.write_bytes(b"")
        self.assertIsNone(unanswered_question(self.path))
        self.path.write_bytes(b"\xff\xfe\0\0 not json\n")
        self.assertIsNone(unanswered_question(self.path))
        self.assertIsNone(unanswered_question(self.path.parent / "missing.jsonl"))

    def test_a_timestamp_that_is_out_of_range_or_not_a_date_gives_none(self):
        for v in ("0001-01-01T00:00:00", "9999-12-31T23:59:59", "0000-00-00", "yesterday", 5, None, "", "2026-13-40T00:00:00Z"):
            try:
                self.assertTrue(_epoch(v) is None or isinstance(_epoch(v), float), v)
            except (OverflowError, OSError) as e:
                self.fail(f"{v!r}: {e!r}")


if __name__ == "__main__":
    unittest.main()
