# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Dashboard's Team lane: each Lunete puts a count of its Dashboard's rows (how many are down or slow) in its sealed
team file, and each teammate's computer becomes one row. Two computers share a temporary folder; nothing else is read."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from lunete import sync as S
from lunete import team as T
from lunete.board import Board, TeamLane
from lunete.nodes import Nodes
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_nodes import FAILED, FakeHttp, FakeSystem
from tests.test_team import NOW, Computer, stall


def summary(worst="down", down=2, slow=1, rows=14):
    return {"worst": worst, "down": down, "slow": slow, "rows": rows}


class TeamLaneTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.clock = Clock(NOW)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)

    def board(self, computer):
        lane = TeamLane(computer.team.members, clock=self.clock, background=False)
        return Board(self.nodes, clock=self.clock, team=lane)

    def lane(self, board):
        lanes = board.sample()["lanes"]
        self.assertEqual([x["id"] for x in lanes], ["computer", "tools", "outside", "team"])
        self.assertEqual(lanes[-1]["title"], "Team")
        return lanes[-1]

    def plain(self, reader, writer):
        return S.open_blob(reader.team.key(), (self.folder / f"lunete-team-{writer.team.cfg['member']}.json").read_text())

    # -- what travels

    def test_a_teammates_computer_is_one_row_with_its_worst_state_and_counts(self):
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        kofi.team.board = lambda: summary()
        kofi.team.write(now=NOW)
        lane = self.lane(self.board(mei))
        self.assertEqual(len(lane["rows"]), 1)  # Mei's own computer is the rest of the board, not a Team row
        row = lane["rows"][0]
        self.assertEqual((row["id"], row["name"], row["state"], row["word"]), ("team:" + kofi.team.cfg["member"], "Kofi", "down", "down"))
        self.assertEqual(row["reason"], "2 of 14 rows down, 1 slow")
        self.assertEqual([(x["label"], x["value"]) for x in row["numbers"]], [("down", 2), ("slow", 1), ("last heard", 0)])
        self.assertEqual([(x["label"], x["value"]) for x in row["more"]], [("rows on their board", 14)])
        self.assertEqual(row["trend"]["label"], "down")
        self.assertIsNone(row["open"])
        self.assertIsNone(row["last_ok"])
        self.assertEqual(row["never"], "not OK in their files since this Lunete started")  # not "since Lunete started": whose?

    def test_only_the_four_counts_travel_and_a_board_that_cannot_be_read_stays_home(self):
        kofi, mei = Computer(self.folder, "Kofi", stalls=[stall()]), Computer(self.folder, "Mei")
        kofi.team.board = lambda: {**summary(), "rows_detail": ["Trioditis", "mcp:billing"], "project": "lunete-docs"}
        kofi.team.write(now=NOW)
        plain = self.plain(mei, kofi)
        self.assertEqual(set(plain), {"name", "stops", "helping", "board"})
        self.assertEqual(plain["board"], summary())
        self.assertNotIn("billing", json.dumps(plain["board"]))
        for broken in (lambda: None, lambda: {"worst": "on fire"}, lambda: 1 / 0):
            kofi.team.board = broken
            kofi.team.write(now=NOW)  # a broken read never stops the stops from travelling
            plain = self.plain(mei, kofi)
            self.assertNotIn("board", plain)
            self.assertEqual(len(plain["stops"]), 1)

    def test_an_old_format_file_without_a_board_is_still_read(self):
        kofi, mei = Computer(self.folder, "Kofi", stalls=[stall()]), Computer(self.folder, "Mei")
        self.assertNotIn("board", self.plain(mei, kofi))  # what a Lunete from before the Dashboard writes
        row = self.lane(self.board(mei))["rows"][0]
        self.assertEqual((row["name"], row["state"], row["word"]), ("Kofi", "nodata", "no data"))
        self.assertEqual((row["reason"], row["never"]), ("their Lunete doesn't share its Dashboard", "an older Lunete, or one that has just started"))
        self.assertEqual([x["label"] for x in row["numbers"]], ["last heard"])
        self.assertEqual(len(mei.team.view(now=NOW)["stops"]), 1)  # and its stops still arrive

    def test_a_board_field_from_a_teammate_is_checked(self):
        mei = Computer(self.folder, "Mei")
        bad = [{"worst": "rm -rf", "down": 1, "slow": 0, "rows": 1}, {"worst": "ok", "down": -1, "slow": 0, "rows": 1},
               {"worst": "ok", "down": True, "slow": 0, "rows": 1}, {"worst": "ok", "down": 0, "slow": 0, "rows": 10 ** 9},
               {"worst": "ok", "down": "2", "slow": 0, "rows": 3}, "down", ["ok"]]
        for i, b in enumerate(bad):
            member = f"{i:016x}"
            (self.folder / f"lunete-team-{member}.json").write_text(
                S.seal(mei.team.key(), mei.team.salt(), member, {"name": f"N{i}", "stops": [], "helping": [], "board": b}, after=NOW))
        rows = self.lane(self.board(mei))["rows"]
        self.assertEqual(len(rows), len(bad))
        self.assertEqual({r["state"] for r in rows}, {"nodata"})

    # -- the rows

    def test_states_read_in_words_and_last_ok_is_when_their_file_last_said_ok(self):
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        board = self.board(mei)
        kofi.team.board = lambda: summary("ok", 0, 0, 9)
        kofi.team.write(now=NOW - 60)
        row = self.lane(board)["rows"][0]
        self.assertEqual((row["state"], row["reason"], row["last_ok"]), ("ok", "", NOW - 60))
        self.assertEqual(row["numbers"][2]["text"], "1 min ago")
        kofi.team.board = lambda: summary("slow", 0, 2, 9)
        kofi.team.write(now=NOW)
        self.clock.t = NOW + 40  # the lane reads the folder every 30 s
        row = self.lane(board)["rows"][0]
        self.assertEqual((row["state"], row["reason"], row["last_ok"]), ("slow", "2 of 9 rows slow", NOW - 60))
        kofi.team.board = lambda: summary("nodata", 0, 0, 3)
        kofi.team.write(now=NOW + 40)
        self.clock.t = NOW + 80
        row = self.lane(board)["rows"][0]
        self.assertEqual((row["state"], row["reason"]), ("nodata", "nothing on their board has answered yet"))

    def test_the_folder_is_read_every_30_seconds_not_on_every_sample(self):
        mei = Computer(self.folder, "Mei")
        reads = []
        lane = TeamLane(lambda now: reads.append(now) or mei.team.members(now), clock=self.clock, background=False)
        board = Board(self.nodes, clock=self.clock, team=lane)
        for dt in (0, 10, 20, 30, 40):
            self.clock.t = NOW + dt
            board.sample()
        self.assertEqual(reads, [NOW, NOW + 30])

    def test_two_teammates_are_two_rows_worst_first(self):
        kofi, ana, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Ana"), Computer(self.folder, "Mei")
        kofi.team.board = lambda: summary("ok", 0, 0, 5)
        ana.team.board = lambda: summary("down", 1, 0, 7)
        kofi.team.write(now=NOW)
        ana.team.write(now=NOW)
        rows = self.lane(self.board(mei))["rows"]
        self.assertEqual([(r["name"], r["state"]) for r in rows], [("Ana", "down"), ("Kofi", "ok")])

    # -- empty lanes say what would fill them

    def test_without_a_team_the_lane_says_where_to_switch_it_on(self):
        lone = T.Team(Path(tempfile.mkdtemp()))
        for board in (Board(self.nodes, clock=self.clock),
                      Board(self.nodes, clock=self.clock, team=TeamLane(lone.members, clock=self.clock, background=False))):
            lane = self.lane(board)
            self.assertEqual(lane["rows"], [])
            self.assertIn("Settings → Team", lane["empty"])

    def test_a_team_with_nobody_else_heard_from_says_so(self):
        mei = Computer(self.folder, "Mei")
        lane = self.lane(self.board(mei))
        self.assertEqual(lane["rows"], [])
        self.assertIn("No teammate heard from in the last half hour", lane["empty"])

    def test_a_team_folder_that_stopped_working_says_why(self):
        mei = Computer(self.folder, "Mei")
        board = self.board(mei)
        shutil.rmtree(self.folder)
        lane = self.lane(board)
        self.assertEqual(lane["rows"], [])
        self.assertIn("Couldn't read the team folder", lane["empty"])

    # -- this computer's count, for its own team file

    def test_the_summary_counts_this_computers_rows_and_never_the_team_lane(self):
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": FAILED}), http_get=FakeHttp({}),
                           system="Linux", clock=self.clock, ttl=0)
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        kofi.team.board = lambda: summary("down", 5, 0, 5)
        kofi.team.write(now=NOW)
        board = self.board(mei)
        self.assertIsNone(board.summary())  # nothing read yet
        state = board.sample()
        rows = [r for lane in state["lanes"] if lane["id"] != "team" for r in lane["rows"]]
        got = board.summary()
        self.assertEqual(got["rows"], len(rows))
        self.assertEqual(got["down"], sum(r["state"] == "down" for r in rows))
        self.assertEqual(got["worst"], "down")
        self.assertGreaterEqual(got["down"], 1)
        self.clock.t = NOW + 3 * board.interval + 1  # the sampler stopped: an old count isn't passed on
        self.assertIsNone(board.summary())

    def test_this_computers_file_carries_its_own_summary_end_to_end(self):
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        kboard = self.board(kofi)
        kofi.team.board = kboard.summary
        kboard.sample()
        kofi.team.tick(now=NOW)
        row = self.lane(self.board(mei))["rows"][0]
        self.assertEqual(row["name"], "Kofi")
        self.assertEqual(row["state"], kboard.summary()["worst"])


if __name__ == "__main__":
    unittest.main()
