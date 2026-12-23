# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: a teammate's Dashboard counts and name as they travel through the team file and show as a row."""

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from lunete import team as T
from lunete.board import Board, TeamLane
from lunete.nodes import Nodes
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_board_team import summary
from tests.test_nodes import FakeHttp, FakeSystem
from tests.test_team import NOW, Computer


class BoardCountTest(unittest.TestCase):
    def test_numbers_that_are_not_whole_counts_are_refused(self):
        for bad in (True, False, 1.5, -1, 1000, 10**30, "3", None, [], float("nan"), float("inf")):
            for key in ("down", "slow", "rows"):
                v = {**summary(), key: bad}
                with self.subTest(key=key, bad=repr(bad)):
                    self.assertIsNone(T._board(v))

    def test_a_state_that_is_not_one_of_ours_is_refused(self):
        for bad in ("OK", "fine", "", None, 5, ["ok"], "ok\n"):
            self.assertIsNone(T._board({**summary(), "worst": bad}))

    def test_not_a_dict_is_refused(self):
        for bad in (None, 5, "x", [], [summary()], True):
            self.assertIsNone(T._board(bad))

    def test_extra_keys_do_not_travel(self):
        got = T._board({**summary(), "token": "secret-value", "rows_names": ["a"]})
        self.assertEqual(set(got), {"worst", "down", "slow", "rows"})

    def test_counts_that_cannot_add_up_are_not_passed_on_as_fact(self):
        # 5 rows down and 5 slow among 3 rows: the count is wrong whoever wrote it
        self.assertIsNone(T._board({"worst": "down", "down": 5, "slow": 5, "rows": 3}))

    def test_a_down_row_count_without_a_down_state_is_not_a_fact(self):
        # "worst: ok" with 4 rows down: the two disagree
        self.assertIsNone(T._board({"worst": "ok", "down": 4, "slow": 0, "rows": 9}))
        self.assertIsNone(T._board({"worst": "slow", "down": 4, "slow": 0, "rows": 9}))


class TeamRowsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.clock = Clock(NOW)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)

    def board(self, computer):
        lane = TeamLane(computer.team.members, clock=self.clock, background=False)
        return Board(self.nodes, clock=self.clock, team=lane)

    def team_lane(self, computer):
        return self.board(computer).sample()["lanes"][-1]

    def teammate(self, name, board=None, at=NOW):
        # Join refuses a name in use, so take another and then rename: an older Lunete, or a pair from before, can share one.
        c = Computer(self.folder, "Newcomer")
        c.team.cfg["name"] = T._text(name, T.MAX_NAME)
        c.team.board = (lambda b=board: b) if board is not None else None
        c.team.write(now=at)
        return c

    def test_names_with_control_characters_marks_and_length(self):
        me = Computer(self.folder, "Mei")
        for name in ("Ko\x00fi", "Ko\x1b[2Jfi", "Kofi‮evil", "‏Rtl", "x" * 200):
            self.teammate(name, summary())
            lane = self.team_lane(me)
            for r in lane["rows"]:
                with self.subTest(name=repr(name)[:20]):
                    for text in (r["name"], r["role"]):
                        self.assertFalse(any(ord(c) < 32 or c in "‮‏" for c in text), repr(text))
                    self.assertLessEqual(len(r["name"]), 40)
                    json.dumps(lane, allow_nan=False)

    def test_a_teammate_with_my_name_is_another_row(self):
        me = Computer(self.folder, "Mei")
        self.teammate("Mei", summary())
        lane = self.team_lane(me)
        self.assertEqual(len(lane["rows"]), 1)
        self.assertEqual(lane["rows"][0]["name"], "Mei")
        self.assertNotEqual(lane["rows"][0]["id"], "team:" + me.team.cfg["member"])

    def test_rows_with_the_same_name_are_both_kept_and_sorted_without_error(self):
        me = Computer(self.folder, "Mei")
        for _ in range(3):
            self.teammate("Kofi", summary(worst="slow", down=0, slow=2))
        lane = self.team_lane(me)
        self.assertEqual(len(lane["rows"]), 3)
        self.assertEqual(len({r["id"] for r in lane["rows"]}), 3)

    def test_rows_sort_worst_first_then_by_name_whatever_the_names_hold(self):
        me = Computer(self.folder, "Mei")
        self.teammate("éclair", summary(worst="ok", down=0, slow=0))
        self.teammate("Zed", summary(worst="down"))
        self.teammate("a", summary(worst="slow", down=0, slow=1))
        self.teammate("Quiet", None)
        order = [r["state"] for r in self.team_lane(me)["rows"]]
        self.assertEqual(order, ["down", "slow", "ok", "nodata"])

    def test_a_teammate_whose_file_is_at_the_edge_of_half_an_hour(self):
        me = Computer(self.folder, "Mei")
        self.teammate("Edge", summary(), at=NOW - T.STALE_AFTER_S)
        self.assertEqual(len(self.team_lane(me)["rows"]), 1)
        self.clock.t = NOW + 1
        lane = self.team_lane(me)
        self.assertEqual(lane["rows"], [])
        self.assertTrue(lane["empty"])

    def test_a_teammate_whose_clock_is_ahead_is_never_a_negative_last_heard(self):
        me = Computer(self.folder, "Mei")
        self.teammate("Ahead", summary(), at=NOW + 250)
        for r in self.team_lane(me)["rows"]:
            for x in r["numbers"] + r["more"]:
                self.assertGreaterEqual(x["value"], 0, x)
            self.assertTrue(r["last_ok"] is None or r["last_ok"] <= NOW)

    def test_a_teammate_too_far_ahead_is_not_shown_at_all(self):
        me = Computer(self.folder, "Mei")
        self.teammate("Far", summary(), at=NOW + 3600)
        self.assertEqual(self.team_lane(me)["rows"], [])

    def test_a_teammate_who_goes_stale_keeps_no_row_and_comes_back(self):
        me = Computer(self.folder, "Mei")
        kofi = self.teammate("Kofi", summary(worst="ok", down=0, slow=0))
        self.assertEqual(len(self.team_lane(me)["rows"]), 1)
        self.clock.t = NOW + 4000
        self.assertEqual(self.team_lane(me)["rows"], [])
        kofi.team.write(now=NOW + 4000)
        self.assertEqual(len(self.team_lane(me)["rows"]), 1)

    def test_a_count_with_rows_below_down_plus_slow_is_not_shown_as_fact(self):
        me = Computer(self.folder, "Mei")
        self.teammate("Odd", {"worst": "down", "down": 7, "slow": 5, "rows": 3})
        for r in self.team_lane(me)["rows"]:
            self.assertNotIn("7 of 3", r["reason"])
            self.assertNotIn("of 3 rows", r["reason"])

    def test_random_member_dicts_never_break_the_lane(self):
        rng = random.Random(11)  # noqa: S311
        junk = [None, 5, -3.5, True, "x" * 90, "\x00\x1f", [], {}, float("nan"), 10**9]
        members = []
        for i in range(300):
            members.append({"member": rng.choice(junk) if i % 7 == 0 else f"m{i}", "name": rng.choice(junk + ["Ok"]),
                            "updated": rng.choice([NOW, NOW - 100, NOW + 100, NOW - 1799]),
                            "board": rng.choice([None, summary(), {"worst": "down", "down": 1, "slow": 1, "rows": 2}])})
        members = [m for m in members if isinstance(m["member"], str) and isinstance(m["name"], str)]
        lane = TeamLane(lambda now: {"configured": True, "members": members}, clock=self.clock, background=False)
        rows, _ = lane.read(NOW)
        json.dumps(rows, allow_nan=False)
        self.assertEqual(len(rows), len(members))


class SummaryTest(unittest.TestCase):
    def test_summary_counts_add_up_over_every_lane_but_team(self):
        clock = Clock(NOW)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock)
        self.assertIsNone(board.summary())
        board.sample()
        s = board.summary()
        self.assertLessEqual(s["down"] + s["slow"], s["rows"])
        self.assertIsNotNone(T._board(s))

    def test_summary_during_a_sample_does_not_deadlock(self):
        import threading
        import time
        clock = Clock(NOW)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock)
        board.sample()
        stop = threading.Event()
        seen = []

        def reader():
            while not stop.is_set():
                seen.append(board.summary())
                time.sleep(0)  # hand over the GIL: a reader that never lets go made 50 samples take 21 s on a CI runner

        def sampler():
            for _ in range(50):
                board.sample()

        # A watchdog, not a stopwatch: a deadlock never finishes, while a busy runner only finishes late. Daemon threads,
        # so a deadlock fails this test instead of hanging the whole suite.
        t = threading.Thread(target=reader, daemon=True)
        s = threading.Thread(target=sampler, daemon=True)
        t.start()
        s.start()
        s.join(60)
        stop.set()
        t.join(5)
        self.assertFalse(s.is_alive(), "50 samples with a reader alongside did not finish in 60 s: a deadlock")
        self.assertFalse(t.is_alive())
        self.assertTrue(seen)
        self.assertTrue(all(x is not None for x in seen))  # a sample in progress never makes the count vanish

    def test_summary_is_none_after_three_beats_of_silence_and_back_after_a_sample(self):
        clock = Clock(NOW)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock)
        board.sample()
        clock.t += 3 * board.interval
        self.assertIsNotNone(board.summary())  # exactly three beats: still counted
        clock.t += 0.1
        self.assertIsNone(board.summary())
        board.sample()
        self.assertIsNotNone(board.summary())


if __name__ == "__main__":
    unittest.main()
