# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""Sessions waiting on a question Claude asked (an AskUserQuestion with no answer yet): lunete/sources.py."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from lunete import sources

SECRET = "sk-ant-api03-SUPERSECRETVALUE1234567890abcdef"


def ask(tid, question="Which database should it use?", more=0, when="2026-12-01T10:00:00Z", cwd="/work/shop"):
    qs = [{"question": question}] + [{"question": f"extra {i}"} for i in range(more)]
    return {"type": "assistant", "timestamp": when, "cwd": cwd, "message": {"content": [
        {"type": "text", "text": "One question."}, {"type": "tool_use", "id": tid, "name": "AskUserQuestion", "input": {"questions": qs}}]}}


def answer(tid):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "Postgres"}]}}


def write(path: Path, *records, raw=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([*raw, *(json.dumps(r) for r in records)]) + "\n")


class UnansweredQuestionTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lunete-questions-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.t = self.dir / "s1.jsonl"

    def test_a_question_nobody_answered_is_found_with_its_folder_and_time(self):
        write(self.t, ask("t1"))
        q = sources.unanswered_question(self.t)
        self.assertEqual((q["question"], q["cwd"]), ("Which database should it use?", "/work/shop"))
        self.assertAlmostEqual(q["at"], 1796119200, delta=1)  # 2026-12-01 10:00 UTC

    def test_an_answered_question_is_not_waiting(self):
        write(self.t, ask("t1"), answer("t1"))
        self.assertIsNone(sources.unanswered_question(self.t))

    def test_the_unanswered_one_of_two_is_the_one_waiting(self):
        write(self.t, ask("t1", "First?"), answer("t1"), ask("t2", "Second?"))
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Second?")

    def test_a_result_for_another_tool_call_answers_nothing(self):
        write(self.t, ask("t1"), answer("somebody-else"))
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Which database should it use?")

    def test_several_questions_in_one_call_say_so(self):
        write(self.t, ask("t1", more=2))
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Which database should it use? (and 2 more)")

    def test_broken_lines_are_skipped_and_never_raise(self):
        write(self.t, ask("t1"), raw=["{not json", "[1, 2]", '{"type": "assistant", "message": "text"}', '{"type": "user", "message": {"content": 5}}', ""])
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Which database should it use?")
        self.t.write_bytes(b"\xff\xfe\x00 garbage \xff\n" + json.dumps(ask("t2")).encode() + b"\n{\"type\": \"assis")  # and a cut last line
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Which database should it use?")
        self.assertIsNone(sources.unanswered_question(self.dir / "missing.jsonl"))

    def test_a_result_with_an_unhashable_tool_use_id_is_skipped_not_fatal(self):
        bad = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": ["t1"], "content": "x"},
                                                       {"type": "tool_result", "tool_use_id": {"a": 1}, "content": "x"}]}}
        write(self.t, ask("t1"), bad)
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Which database should it use?")
        write(self.t, ask("t1"), bad, answer("t1"))
        self.assertIsNone(sources.unanswered_question(self.t))  # a real answer after it still counts

    def test_a_question_followed_by_a_line_over_the_first_window_is_still_found(self):
        huge = {"type": "assistant", "message": {"content": [{"type": "text", "text": "y" * (sources.QUESTION_TAIL * 3)}]}}
        write(self.t, ask("t1", "Before the big one?"), huge)
        self.assertGreater(self.t.stat().st_size, 2 * sources.QUESTION_TAIL)
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Before the big one?")
        write(self.t, ask("t1", "Before the big one?"), huge, answer("t1"))  # and answered after it: none
        self.assertIsNone(sources.unanswered_question(self.t))

    def test_the_window_stops_growing_at_its_limit(self):
        huge = {"type": "assistant", "message": {"content": [{"type": "text", "text": "y" * (sources.QUESTION_TAIL_MAX + 10)}]}}
        write(self.t, ask("t1", "Too far back?"), huge)
        self.assertIsNone(sources.unanswered_question(self.t))  # the documented limit: a line over 1 MiB hides it

    def test_only_the_end_of_a_big_transcript_is_read(self):
        filler = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "x" * 500}]}}] * 400  # > 64 KB
        write(self.t, ask("old", "Long ago?"), *filler, ask("t1", "Now?"))
        self.assertGreater(self.t.stat().st_size, sources.QUESTION_TAIL)
        self.assertEqual(sources.unanswered_question(self.t)["question"], "Now?")  # the cut first line was dropped, not misread


class WaitingQuestionsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lunete-questions-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.root = (self.dir / "shop").resolve()
        self.root.mkdir()
        self.claude = self.dir / "claude"
        self.folder = sources.claude_code_project_dir(self.root, self.claude)

    def watcher(self):
        return sources.ClaudeCodeWatcher(self.root, self.claude)

    def test_lists_waiting_sessions_newest_first_with_the_question_masked(self):
        write(self.folder / "aaa.jsonl", ask("t1", "Old one?", when="2026-12-01T09:00:00Z"))
        write(self.folder / "bbb.jsonl", ask("t2", f"Use the key {SECRET}?", when="2026-12-01T10:00:00Z"))
        write(self.folder / "ccc.jsonl", ask("t3"), answer("t3"))  # answered: not listed
        got = self.watcher().waiting_questions(now=time.time())
        self.assertEqual([g["session"] for g in got], ["bbb", "aaa"])
        self.assertNotIn("SUPERSECRETVALUE", json.dumps(got))
        self.assertIn("•••", got[0]["question"])

    def test_a_session_untouched_for_a_day_was_left_not_waiting(self):
        write(self.folder / "old.jsonl", ask("t1"))
        os.utime(self.folder / "old.jsonl", (time.time() - 2 * 86400,) * 2)
        self.assertEqual(self.watcher().waiting_questions(), [])

    def test_a_worktree_session_is_named_and_a_subagent_is_left_out(self):
        wt = self.root / ".claude" / "worktrees" / "feature"
        wt.mkdir(parents=True)
        write(sources.claude_code_project_dir(wt, self.claude) / "w1.jsonl", ask("t1", "In the worktree?", cwd=str(wt)))
        write(self.folder / "main" / "subagents" / "sub.jsonl", ask("t2", "A subagent asks?"))
        got = self.watcher().waiting_questions(now=time.time())
        self.assertEqual([(g["session"], g["worktree"], g["question"]) for g in got], [("w1", "feature", "In the worktree?")])

    def test_no_transcripts_no_questions(self):
        self.assertEqual(self.watcher().waiting_questions(), [])


if __name__ == "__main__":
    unittest.main()
