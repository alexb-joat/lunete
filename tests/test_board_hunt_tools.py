# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: the Agents' tools lane on malformed and hostile Claude Code transcripts."""

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from lunete.board import AgentTools
from tests.test_board import Clock
from tests.test_board_tools import SECRET, T0, Transcript, stamp


class ToolsHuntTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        self.path = self.tmp / "a.jsonl"
        self.t = Transcript(self.path)
        self.tools = AgentTools(lambda: [self.path], clock=self.clock)

    def raw(self, *lines):
        with self.path.open("a") as f:
            for line in lines:
                f.write((line if isinstance(line, str) else json.dumps(line)) + "\n")

    def rows(self):
        return {r["id"]: r for r in self.tools.rows(self.clock())}

    def use(self, **b):
        return {"type": "assistant", "timestamp": stamp(T0 - 30), "message": {"content": [{"type": "tool_use", **b}]}}

    def result(self, **b):
        return {"type": "user", "timestamp": stamp(T0 - 20), "message": {"content": [{"type": "tool_result", **b}]}}

    def test_wrong_types_everywhere_never_raise(self):
        junk = [None, 5, 1.5, True, "x", [], {}, [[]], {"a": 1}, float("nan")]
        for a in junk:
            for b in junk:
                self.raw({"type": "assistant", "timestamp": a, "message": b},
                         {"type": "user", "timestamp": stamp(T0), "message": {"content": a}},
                         {"type": "assistant", "timestamp": stamp(T0), "message": {"content": [b, a]}},
                         self.use(id=a, name=b), self.result(tool_use_id=a, is_error=b), self.use(id="k", name=b),
                         self.result(tool_use_id=b))
        self.raw("{", "[1,2", '"tool_use"', "null", '{"type":"user"} "tool_result"', "\x00" * 10, '"tool_use" "tool_result"')
        self.rows()  # must not raise

    def test_a_result_without_its_use_is_not_a_call(self):
        self.raw(self.result(tool_use_id="never-seen"))
        self.assertEqual(self.rows(), {})

    def test_the_same_id_used_twice_counts_the_last_use_once(self):
        self.raw(self.use(id="d", name="Bash"), self.use(id="d", name="Read"), self.result(tool_use_id="d"))
        self.assertEqual(sum(r["numbers"][0]["value"] for r in self.rows().values()), 1)

    def test_a_result_twice_for_one_use_counts_once(self):
        self.raw(self.use(id="e", name="Bash"), self.result(tool_use_id="e"), self.result(tool_use_id="e"))
        self.assertEqual(self.rows()["claude-code"]["numbers"][0]["value"], 1)

    def test_a_result_that_comes_before_its_use_is_not_a_negative_wait(self):
        self.raw({"type": "user", "timestamp": stamp(T0 - 40), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "f", "content": SECRET}]}},
            {"type": "assistant", "timestamp": stamp(T0 - 30), "message": {"content": [
                {"type": "tool_use", "id": "f", "name": "Bash", "input": {"command": SECRET}}]}},
            {"type": "user", "timestamp": stamp(T0 - 10), "message": {"content": [{"type": "tool_result", "tool_use_id": "f"}]}})
        for r in self.rows().values():
            for x in r["numbers"] + r["more"] if "more" in r else r["numbers"]:
                self.assertGreaterEqual(x["value"], 0)

    def test_a_huge_input_is_skipped_or_read_and_never_shown(self):
        big = "A" * 5_000_000
        self.raw({"type": "assistant", "timestamp": stamp(T0 - 30), "message": {"content": [
            {"type": "tool_use", "id": "g", "name": "mcp__srv__do", "input": {"text": SECRET + big}}]}},
            self.result(tool_use_id="g", content=SECRET + big))
        out = json.dumps(self.rows())
        self.assertNotIn(SECRET, out)
        self.assertLess(len(out), 5000)

    def test_a_tool_name_that_holds_odd_characters_is_clipped_and_does_not_leak_the_input(self):
        weird = "mcp__" + "s" * 500 + "__x"
        self.raw(self.use(id="h", name=weird, input={"q": SECRET}), self.result(tool_use_id="h"))
        rows = self.rows()
        for rid, r in rows.items():
            self.assertLessEqual(len(rid), 64)
            self.assertLessEqual(len(r["name"]), 80)
        self.assertNotIn(SECRET, json.dumps(rows))

    def test_an_mcp_name_with_control_characters_has_no_control_characters_on_the_row(self):
        self.raw(self.use(id="i", name="mcp__bad\x07‮server__x", input={}), self.result(tool_use_id="i"))
        for r in self.rows().values():
            for text in (r["id"], r["name"], r["role"]):
                self.assertFalse(any(ord(c) < 32 or c == "‮" for c in text), repr(text))

    def test_mcp_with_no_server_or_only_prefix_goes_to_claude_code(self):
        self.raw(self.use(id="j", name="mcp__"), self.result(tool_use_id="j"), self.use(id="k", name="mcp____x"),
                 self.result(tool_use_id="k"))
        self.assertEqual(list(self.rows()), ["claude-code"])

    def test_a_call_in_the_future_is_not_counted_as_an_hour_ago_forever(self):
        self.raw({"type": "assistant", "timestamp": stamp(T0 + 86400), "message": {"content": [
            {"type": "tool_use", "id": "z", "name": "Bash", "input": {}}]}},
            {"type": "user", "timestamp": stamp(T0 + 86401), "message": {"content": [{"type": "tool_result", "tool_use_id": "z"}]}})
        self.rows()
        self.clock.t += 7200  # two hours on, the call is old
        self.assertEqual(self.rows(), {})

    def test_a_result_with_a_time_before_its_start_is_a_wait_of_zero(self):
        self.raw(self.use(id="y", name="Bash"), {"type": "user", "timestamp": stamp(T0 - 600), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "y"}]}})
        row = self.rows().get("claude-code")
        if row:
            for x in row["numbers"]:
                if x["label"] == "median wait":
                    self.assertEqual(x["value"], 0)

    def test_random_lines_never_raise(self):
        rng = random.Random(7)  # noqa: S311
        kinds = ["assistant", "user", "system", 5, None]
        blocks = ["tool_use", "tool_result", "text", 3, None]
        for _ in range(600):
            line = {"type": rng.choice(kinds), "timestamp": rng.choice([stamp(T0 - rng.randint(0, 5000)), None, 5, "bad"]),
                    "message": rng.choice([None, 5, {"content": [{"type": rng.choice(blocks), "id": rng.choice(["a", "b", 1, None]),
                                                                 "name": rng.choice(["Bash", "mcp__s__t", 4, ""]),
                                                                 "tool_use_id": rng.choice(["a", "b", 1, None]),
                                                                 "is_error": rng.choice([True, False, "yes", None])}]},
                                           {"content": "text"}])}
            self.raw(line)
        out = self.rows()
        json.dumps(out, allow_nan=False)
        for r in out.values():
            self.assertGreaterEqual(r["numbers"][0]["value"], 0)

    def test_a_file_that_is_not_utf8_is_skipped_line_by_line(self):
        with self.path.open("ab") as f:
            f.write(b'\xff\xfe"tool_use" garbage\n')
        self.raw(self.use(id="u", name="Bash"), self.result(tool_use_id="u"))
        self.assertEqual(self.rows()["claude-code"]["numbers"][0]["value"], 1)

    def test_a_transcript_that_vanishes_between_listing_and_reading(self):
        self.raw(self.use(id="v", name="Bash"), self.result(tool_use_id="v"))
        gone = self.tmp / "gone.jsonl"
        tools = AgentTools(lambda: [self.path, gone, self.tmp], clock=self.clock)  # one missing, one a folder
        self.assertEqual(tools.rows(T0)[0]["numbers"][0]["value"], 1)


class SeveralTranscriptsTest(unittest.TestCase):
    """Calls come in file by file, so one session's days-old calls arrive after another's recent ones."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        a, b = self.tmp / "a.jsonl", self.tmp / "b.jsonl"
        Transcript(a).call("Bash", T0 - 600, 2, tool_id="a1")
        old = Transcript(b)
        for i in range(20):
            old.call("Bash", T0 - 3 * 86400 + i, 1, tool_id=f"old{i}")
        for i in range(5):
            old.call("mcp__files__read", T0 - 3 * 86400 + 100 + i, 1, error=True, tool_id=f"mcp{i}")
        old.call("Bash", T0 - 300, 2, tool_id="b1")
        self.tools = AgentTools(lambda: [a, b], clock=self.clock)

    def rows(self):
        return {r["id"]: r for r in self.tools.rows(self.clock())}

    def test_days_old_calls_are_not_counted_as_the_last_hour(self):
        rows = self.rows()
        self.assertEqual(rows["claude-code"]["numbers"][0]["value"], 2)
        self.assertNotIn("mcp:files", rows, "failures from three days ago say nothing about the server now")

    def test_each_call_leaves_when_it_is_an_hour_old(self):
        self.rows()
        self.clock.t = T0 + 3600 - 450  # a's call (600 s old at T0) is past the hour, b's (300 s old) isn't
        self.assertEqual(self.rows()["claude-code"]["numbers"][0]["value"], 1)
        self.clock.t = T0 + 3600
        self.assertEqual(self.rows(), {})


if __name__ == "__main__":
    unittest.main()
