# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Dashboard's Agents' tools lane: calls, failed calls and wait time per tool group, read from Claude Code
transcripts written here as fixtures. Only tool names may come out; inputs and outputs never do."""

import json
import os
import re
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from lunete.board import AgentTools, Board
from lunete.nodes import Nodes
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_nodes import FakeHttp, FakeSystem

T0 = float(int(time.time()))  # near the real time: a fresh transcript is told by its mtime
SECRET = "hunter2-do-not-show"


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


class Transcript:
    """Writes Claude Code-shaped lines: an assistant line per tool call, a user line per result."""

    def __init__(self, path: Path):
        self.path, self.n = path, 0

    def write(self, *records):
        with self.path.open("a") as f:
            for r in records:
                f.write(json.dumps(r) + "\n")

    def call(self, name, at, took=None, error=False, tool_id=None):
        self.n += 1
        tid = tool_id or f"toolu_{self.n}"
        self.write({"type": "assistant", "timestamp": stamp(at), "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": {"command": SECRET}}]}})
        if took is not None:
            self.result(tid, at + took, error)
        return tid

    def result(self, tid, at, error=False):
        block = {"type": "tool_result", "tool_use_id": tid, "content": SECRET}
        if error:
            block["is_error"] = True
        self.write({"type": "user", "timestamp": stamp(at), "message": {"role": "user", "content": [block]}})


class AgentToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        self.paths = [self.tmp / "a.jsonl"]
        self.t = Transcript(self.paths[0])
        self.t.write({"type": "user", "timestamp": stamp(T0 - 7200), "message": {"role": "user", "content": "hi"}})
        self.tools = AgentTools(lambda: self.paths, clock=self.clock)

    def rows(self):
        return {r["id"]: r for r in self.tools.rows(self.clock())}

    def nums(self, row):
        return {x["label"]: x["value"] for x in row["numbers"]}

    def test_built_in_tools_share_one_row_with_calls_failures_and_median_wait(self):
        self.t.call("Bash", T0 - 300, took=2.0)
        self.t.call("Read", T0 - 200, took=0.5)
        self.t.call("Bash", T0 - 100, took=9.0, error=True)
        row = self.rows()["claude-code"]
        self.assertEqual(row["name"], "Claude Code tools")
        self.assertEqual(self.nums(row), {"calls, last hour": 3, "failed, last hour": 1, "median wait": 2.0})
        self.assertEqual([x["unit"] for x in row["numbers"]], ["", "", "s"])

    def test_each_mcp_server_gets_its_own_row(self):
        self.t.call("mcp__lunete__runs", T0 - 50, took=0.25)
        self.t.call("mcp__claude-vscode__getDiagnostics", T0 - 40, took=1.0)
        self.t.call("mcp__lunete__services", T0 - 30, took=0.75)
        rows = self.rows()
        self.assertEqual(self.nums(rows["mcp:lunete"])["calls, last hour"], 2)
        self.assertEqual(rows["mcp:lunete"]["name"], "lunete (MCP)")
        self.assertEqual(self.nums(rows["mcp:claude-vscode"])["calls, last hour"], 1)
        self.assertNotIn("claude-code", rows)

    def test_calls_older_than_an_hour_drop_out(self):
        self.t.call("Bash", T0 - 3700, took=1.0)
        self.t.call("Bash", T0 - 60, took=1.0)
        self.assertEqual(self.nums(self.rows()["claude-code"])["calls, last hour"], 1)
        self.clock.t += 3600
        self.assertEqual(self.rows(), {})

    def test_only_tool_names_come_out(self):
        self.t.call("Bash", T0 - 60, took=1.0, error=True)
        self.t.call("mcp__lunete__runs", T0 - 50, took=1.0, error=True)
        self.t.call("mcp__lunete__runs", T0 - 40, took=1.0, error=True)
        self.t.call("mcp__lunete__runs", T0 - 30, took=1.0, error=True)
        self.assertNotIn(SECRET, json.dumps(self.tools.rows(self.clock())))

    def test_tools_that_wait_on_a_person_are_left_out(self):
        self.t.call("AskUserQuestion", T0 - 900, took=600)
        self.t.call("ExitPlanMode", T0 - 200, took=100)
        self.assertEqual(self.rows(), {})

    def test_an_mcp_server_whose_last_three_calls_failed_is_down(self):
        self.t.call("mcp__lunete__runs", T0 - 100, took=0.1)
        for at in (T0 - 60, T0 - 40, T0 - 20):
            self.t.call("mcp__lunete__runs", at, took=0.1, error=True)
        row = self.rows()["mcp:lunete"]
        self.assertEqual((row["state"], row["word"]), ("down", "down"))
        self.assertEqual(row["reason"], "its last 3 calls failed")
        self.assertEqual(row["never"], "no call has worked in the last hour")
        self.assertAlmostEqual(row["last_ok"], T0 - 100 + 0.1, places=3)

    def test_an_mcp_server_whose_last_call_failed_is_slow(self):
        self.t.call("mcp__lunete__runs", T0 - 60, took=0.1)
        self.t.call("mcp__lunete__runs", T0 - 20, took=0.1, error=True)
        row = self.rows()["mcp:lunete"]
        self.assertEqual(row["state"], "slow")
        self.assertEqual(row["reason"], "its last call failed")

    def test_an_mcp_call_waiting_over_a_minute_is_slow(self):
        self.t.call("mcp__lunete__runs", T0 - 90)
        row = self.rows()["mcp:lunete"]
        self.assertEqual(row["state"], "slow")
        self.assertEqual(row["reason"], "a call has waited 1 min 30 s")
        self.t.result("toolu_1", T0 - 1)
        row = self.rows()["mcp:lunete"]
        self.assertEqual(row["state"], "ok")
        self.assertEqual(self.nums(row)["median wait"], 89.0)

    def test_failed_built_in_calls_do_not_turn_the_row(self):
        # a failed Bash call is a command that failed, not a broken tool
        for at in (T0 - 60, T0 - 40, T0 - 20):
            self.t.call("Bash", at, took=0.1, error=True)
        self.t.call("Bash", T0 - 300)
        self.assertEqual(self.rows()["claude-code"]["state"], "ok")

    def test_lines_appended_later_are_read(self):
        self.t.call("Bash", T0 - 60, took=1.0)
        self.assertEqual(self.nums(self.rows()["claude-code"])["calls, last hour"], 1)
        self.t.call("Bash", T0 - 30, took=1.0)
        self.assertEqual(self.nums(self.rows()["claude-code"])["calls, last hour"], 2)

    def test_a_result_in_a_later_transcript_line_matches_its_call(self):
        tid = self.t.call("mcp__lunete__runs", T0 - 30)
        self.rows()
        self.t.result(tid, T0 - 28)
        self.assertEqual(self.nums(self.rows()["mcp:lunete"])["median wait"], 2.0)

    def test_a_transcript_untouched_for_an_hour_is_not_read_back(self):
        old = self.tmp / "old.jsonl"
        Transcript(old).call("Bash", T0 - 30, took=1.0)
        os.utime(old, (T0 - 4000, T0 - 4000))
        self.paths.append(old)
        self.assertEqual(self.rows(), {})

    def test_bad_lines_and_api_request_copies_are_skipped(self):
        self.t.write({"type": "api-request-blob", "timestamp": stamp(T0 - 50), "message": {"content": [
            {"type": "tool_use", "id": "x", "name": "Bash"}]}})
        with self.paths[0].open("a") as f:
            f.write("{not json\n[1, 2]\n")
        self.t.write({"type": "assistant", "timestamp": 5, "message": {"content": [{"type": "tool_use", "id": "y", "name": "Bash"}]}})
        self.t.write({"type": "assistant", "timestamp": stamp(T0 - 40), "message": {"content": [{"type": "tool_use", "id": ["z"], "name": 7}]}})
        self.t.call("Read", T0 - 30, took=1.0)
        self.assertEqual(self.nums(self.rows()["claude-code"])["calls, last hour"], 1)

    def test_a_removed_transcript_is_forgotten_but_its_calls_stay_for_the_hour(self):
        self.t.call("Bash", T0 - 30, took=1.0)
        self.rows()
        self.paths.clear()
        self.assertEqual(self.nums(self.rows()["claude-code"])["calls, last hour"], 1)
        self.assertEqual(self.tools._tails, {})


class BoardLaneTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)
        self.path = self.tmp / "a.jsonl"
        self.t = Transcript(self.path)

    def lane(self, board):
        lanes = {x["id"]: x for x in board.state()["lanes"]}
        return lanes["tools"]

    def test_the_lane_follows_on_this_computer(self):
        self.t.call("Bash", T0 - 30, took=1.0)
        board = Board(self.nodes, clock=self.clock, tools=AgentTools(lambda: [self.path], clock=self.clock))
        st = board.state()
        self.assertEqual([x["id"] for x in st["lanes"]][:2], ["computer", "tools"])
        lane = st["lanes"][1]
        self.assertEqual(lane["title"], "Agents' tools")
        row = lane["rows"][0]
        self.assertEqual((row["id"], row["state"], row["open"]), ("claude-code", "ok", None))
        self.assertEqual(row["trend"]["label"], "calls, last hour")
        self.assertEqual(row["trend"]["points"], [[int(T0), 1]])

    def test_the_trend_grows_one_point_per_sample(self):
        tools = AgentTools(lambda: [self.path], clock=self.clock)
        board = Board(self.nodes, clock=self.clock, tools=tools)
        self.t.call("Bash", T0 - 30, took=1.0)
        board.sample()
        self.clock.t += 10
        self.t.call("Bash", T0 + 5, took=1.0)
        row = board.sample()["lanes"][1]["rows"][0]
        self.assertEqual(row["trend"]["points"], [[int(T0), 1], [int(T0) + 10, 2]])

    def test_mcp_servers_come_after_claude_codes_own_tools(self):
        self.t.call("mcp__zeta__x", T0 - 30, took=1.0)
        self.t.call("mcp__alpha__x", T0 - 30, took=1.0)
        self.t.call("Bash", T0 - 30, took=1.0)
        board = Board(self.nodes, clock=self.clock, tools=AgentTools(lambda: [self.path], clock=self.clock))
        self.assertEqual([r["id"] for r in self.lane(board)["rows"]], ["claude-code", "mcp:alpha", "mcp:zeta"])

    def test_no_calls_says_what_would_fill_the_lane(self):
        board = Board(self.nodes, clock=self.clock, tools=AgentTools(lambda: [self.path], clock=self.clock))
        lane = self.lane(board)
        self.assertEqual(lane["rows"], [])
        self.assertIn("last hour", lane["empty"])

    def test_without_transcripts_the_lane_says_how_to_turn_it_on(self):
        lane = self.lane(Board(self.nodes, clock=self.clock))
        self.assertEqual(lane["rows"], [])
        self.assertIn("Settings", lane["empty"])

    def test_the_settings_place_it_names_is_on_the_page(self):
        # 16 Dec: the text said "Settings → Sources"; Sources is a part of Settings → Watching
        lane = self.lane(Board(self.nodes, clock=self.clock))
        named = re.search(r"Settings → ([^.]+?)\.", lane["empty"]).group(1).split(" → ")
        app = (Path(__file__).resolve().parents[1] / "lunete" / "static" / "app.js").read_text(encoding="utf-8")
        block = app[app.index("const sections = ["):app.index('const list = h("nav"')]
        section = re.search(r'\["[a-z]+", "' + re.escape(named[0]) + r'", [^\n]*(?:\n(?!    \[")[^\n]*)*', block)
        self.assertIsNotNone(section, f"Settings has no section {named[0]!r}")
        for part in named[1:]:
            self.assertIn(f'setSub("{part}"', section.group(0), f"Settings → {named[0]} has no part {part!r}")


if __name__ == "__main__":
    unittest.main()
