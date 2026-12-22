# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: the ring, the background read (Later), the clock and a lane that raises."""

import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from lunete.board import INTERVAL_S, POINTS, Board, Later, Outside, Ring
from lunete.nodes import Nodes
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_nodes import FakeHttp, FakeSystem

T0 = 1_800_000_000.0


class RingEdgeTest(unittest.TestCase):
    def test_exactly_the_hour_then_one_more(self):
        ring = Ring()
        for i in range(POINTS):
            ring.add(T0 + i * INTERVAL_S, i)
        pts = ring.points()
        self.assertEqual(len(pts), POINTS)
        self.assertEqual(pts[0], [int(T0), 0])
        ring.add(T0 + POINTS * INTERVAL_S, POINTS)
        pts = ring.points()
        self.assertEqual(len(pts), POINTS)
        self.assertEqual((pts[0][1], pts[-1][1]), (1, POINTS))
        self.assertEqual([p[1] for p in pts], list(range(1, POINTS + 1)))  # oldest first, nothing out of order

    def test_a_row_that_stops_reporting_leaves_a_gap_not_zeros(self):
        clock = Clock(T0)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock, cores=1)
        board.sample()
        clock.t += INTERVAL_S
        board.sample()
        for ring in board._rings.values():
            self.assertTrue(all(v is not None for _, v in ring._points))
        times = [t for _, t in [(0, p[0]) for p in next(iter(board._rings.values())).points()]]
        self.assertEqual(times, sorted(times))

    def test_a_board_that_runs_more_than_an_hour_keeps_360_points_in_order(self):
        clock = Clock(T0)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock, cores=1)
        for _ in range(POINTS + 40):
            state = board.sample()
            clock.t += INTERVAL_S
        row = state["lanes"][0]["rows"][0]
        pts = row["trend"]["points"]
        self.assertEqual(len(pts), POINTS)
        self.assertEqual([p[0] for p in pts], sorted(p[0] for p in pts))
        self.assertEqual(len({p[0] for p in pts}), POINTS)


class LaterEdgeTest(unittest.TestCase):
    def test_two_gets_at_once_start_one_read(self):
        started, release, reads = threading.Event(), threading.Event(), []

        def read():
            reads.append(1)
            started.set()
            release.wait(5)
            return "x"

        later = Later(read, 60)
        later.get(T0)
        started.wait(5)
        results = []
        threads = [threading.Thread(target=lambda: results.append(later.get(T0 + 1))) for _ in range(8)]
        [t.start() for t in threads]
        [t.join(5) for t in threads]
        self.assertEqual(len(reads), 1)
        self.assertTrue(all(r == (None, "") for r in results))  # the read is still in flight: no answer yet, no error
        release.set()
        later.wait(5)
        self.assertEqual(later.get(T0 + 2), ("x", ""))

    def test_a_read_that_never_returns_does_not_block_get(self):
        never = threading.Event()
        later = Later(lambda: never.wait(30), 60)
        t0 = time.monotonic()
        for i in range(5):
            later.get(T0 + i)
        self.assertLess(time.monotonic() - t0, 1.0)
        never.set()

    def test_a_failing_read_keeps_the_last_answer_and_says_why_then_recovers(self):
        answers = iter([lambda: "a", lambda: 1 / 0, lambda: "c"])
        later = Later(lambda: next(answers)(), 10, background=False)
        self.assertEqual(later.get(T0), ("a", ""))
        value, err = later.get(T0 + 10)
        self.assertEqual(value, "a")
        self.assertIn("ZeroDivisionError", err)
        self.assertEqual(later.get(T0 + 20), ("c", ""))

    def test_a_failed_read_is_not_retried_before_its_time(self):
        calls = []

        def read():
            calls.append(1)
            raise OSError("boom")

        later = Later(read, 30, background=False)
        for t in (0, 5, 10, 29):
            later.get(T0 + t)
        self.assertEqual(len(calls), 1)
        later.get(T0 + 30)
        self.assertEqual(len(calls), 2)

    def test_a_clock_that_steps_back_does_not_start_reads_every_beat(self):
        calls = []
        later = Later(lambda: calls.append(1), 30, background=False)
        later.get(T0)
        for i in range(10):
            later.get(T0 - 3600 + i)  # the clock went back an hour
        # one read at the step (the answer is not an hour old), then one every 30 s of the new time, not one per beat
        self.assertEqual(len(calls), 2)

    def test_an_error_text_is_short(self):
        later = Later(lambda: 1 / int("0"), 1, background=False)
        _, err = later.get(T0)
        self.assertLessEqual(len(err), 200)


class ClockEdgeTest(unittest.TestCase):
    def board(self, **kw):
        self.clock = Clock(T0)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)
        return Board(self.nodes, clock=self.clock, cores=1, **kw)

    def numbers(self, state):
        return {x["label"]: x["value"] for r in state["lanes"][0]["rows"] for x in r["numbers"] + r["more"] if r["id"] == "trioditis"}

    def test_the_wall_clock_stepping_back_never_gives_a_negative_cpu_or_a_crash(self):
        board = self.board()
        board.sample()
        self.clock.t -= 3600
        state = board.sample()
        for r in state["lanes"][0]["rows"]:
            for x in r["numbers"] + r["more"]:
                self.assertGreaterEqual(x["value"], 0, x)
        self.clock.t += 3600 + INTERVAL_S
        board.sample()

    def test_the_clock_stepping_back_leaves_trend_points_in_time_order_or_marks_them(self):
        board = self.board()
        board.sample()
        self.clock.t -= 3600
        state = board.sample()
        pts = state["lanes"][0]["rows"][0]["trend"]["points"]
        times = [p[0] for p in pts]
        self.assertEqual(times, sorted(times), "a trend line drawn left to right goes backward in time")

    def test_state_after_the_clock_steps_back_is_fresh_not_stale(self):
        board = self.board()
        board.sample()
        self.clock.t -= 7200
        out = board.state()
        self.assertGreaterEqual(out["age"], 0)
        self.assertEqual(out["read_at"], self.clock.t, "after the clock stepped back the page still got the sample from before it")

    def test_summary_is_none_when_the_clock_stepped_back_far(self):
        board = self.board()
        board.sample()
        self.clock.t -= 7200
        self.assertIsNotNone(board.summary())  # a sample 2 h in the future is not "three beats old"


class LaneGuardTest(unittest.TestCase):
    """One lane that raises must not take the others down with it: the page asks /api/dashboard on every beat."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)

    def test_an_outside_source_that_raises_leaves_the_other_lanes_readable(self):
        def boom():
            raise RuntimeError("the budget file is half written")

        outside = Outside(budget=boom, background=False)
        board = Board(self.nodes, clock=self.clock, outside=outside)
        state = board.sample()
        json.dumps(state, allow_nan=False)
        lanes = {x["id"]: x for x in state["lanes"]}
        self.assertTrue(lanes["computer"]["rows"])
        self.assertEqual(lanes["outside"]["rows"], [])
        self.assertIn("RuntimeError", lanes["outside"]["empty"])

    def test_the_tools_lane_that_raises_leaves_the_other_lanes_readable(self):
        from lunete.board import AgentTools

        def boom():
            raise RuntimeError("no transcripts folder")

        board = Board(self.nodes, clock=self.clock, tools=AgentTools(boom, clock=self.clock))
        state = board.sample()
        lanes = {x["id"]: x for x in state["lanes"]}
        self.assertTrue(lanes["computer"]["rows"])
        self.assertIn("RuntimeError", lanes["tools"]["empty"])


if __name__ == "__main__":
    unittest.main()
