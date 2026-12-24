# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: metrics.db in odd states, and `gh run list` that answers oddly or not at all."""

import json
import os
import subprocess
import threading
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from lunete.board import GH_EVERY_S, Board
from lunete.nodes import Nodes
from tests.test_board import Clock
from tests.test_board_outside import T0, FakeGh, OutsideTest, run
from tests.test_nodes import FakeHttp, FakeSystem

CALLS_SCHEMA = ("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, ts REAL, route TEXT, model TEXT, local INTEGER, "
                "status INTEGER, cost REAL, provider TEXT)")


class MetricsDbTest(OutsideTest):
    def test_files_that_are_not_a_usable_database_give_no_provider_rows(self):
        for name, data in (("empty", b""), ("text", b"this is not a database at all" * 50), ("zeros", b"\x00" * 4096),
                           ("header only", b"SQLite format 3\x00" + b"\x00" * 100)):
            self.db.write_bytes(data)
            with self.subTest(name):
                self.assertEqual([r for r in self.rows() if r.startswith("provider:")], [])

    def test_other_schemas_give_no_provider_rows(self):
        import sqlite3
        for ddl in ("CREATE TABLE other (x)", "CREATE TABLE calls (ts REAL)", "CREATE TABLE calls (ts REAL, provider TEXT)",
                    "CREATE TABLE calls (ts REAL, provider TEXT, local INTEGER)"):
            self.db.unlink(missing_ok=True)
            con = sqlite3.connect(self.db)
            con.execute(ddl)
            con.commit()
            con.close()
            with self.subTest(ddl):
                self.assertEqual([r for r in self.rows() if r.startswith("provider:")], [])

    def test_text_and_null_values_in_the_columns_do_not_raise(self):
        import sqlite3
        con = sqlite3.connect(self.db)
        con.execute(CALLS_SCHEMA)
        con.executemany("INSERT INTO calls (ts, local, status, provider) VALUES (?, ?, ?, ?)",
                        [("yesterday", 0, 200, "acme"), (T0 - 5, None, 200, "acme"), (T0 - 5, 0, None, "acme"),
                         (T0 - 5, 0, "ok", "acme"), (None, 0, 500, "acme"), (T0 - 5, 0, 500.5, "acme"), (T0 - 5, 0, 200, 7)])
        con.commit()
        con.close()
        self.assertTrue(isinstance(self.rows(), dict))

    def test_a_database_locked_by_a_writer_does_not_hang_the_sample(self):
        import sqlite3
        self.calls([(T0 - 5, 0, 200, "acme")])
        writer = sqlite3.connect(self.db, isolation_level=None)
        writer.execute("BEGIN EXCLUSIVE")
        try:
            t0 = time.monotonic()
            rows = self.rows()
            self.assertLess(time.monotonic() - t0, 10)
            self.assertIsInstance(rows, dict)
        finally:
            writer.execute("ROLLBACK")
            writer.close()

    def test_provider_names_with_odd_characters_are_clean_and_short(self):
        self.calls([(T0 - 5, 0, 200, "ac\x1b[31mme‮"), (T0 - 5, 0, 200, "x" * 200)])
        for r in self.rows().values():
            for text in (r["id"], r["name"], r["role"]):
                self.assertFalse(any(ord(c) < 32 or c == "‮" for c in text), repr(text))
            self.assertLessEqual(len(r["name"]), 60)

    def test_two_providers_that_differ_only_in_odd_characters_do_not_crash_the_lane(self):
        self.calls([(T0 - 5, 0, 200, "acme"), (T0 - 5, 0, 200, "ac\x07me")])
        ids = [r["id"] for r in (self.outside().rows(T0))]
        self.assertGreaterEqual(len(ids), 1)

    def test_a_future_call_time_does_not_make_a_negative_wait_or_a_stuck_ok(self):
        self.calls([(T0 + 86400, 0, 200, "acme")])
        rows = self.rows()
        for r in rows.values():
            for x in r["numbers"]:
                self.assertGreaterEqual(x["value"], 0)

    def test_last_ok_from_a_text_time_is_not_passed_on_as_text(self):
        import sqlite3
        con = sqlite3.connect(self.db)
        con.execute(CALLS_SCHEMA)
        con.execute("INSERT INTO calls (ts, local, status, provider) VALUES ('yesterday', 0, 200, 'acme')")
        con.execute("INSERT INTO calls (ts, local, status, provider) VALUES (?, 0, 200, 'acme')", (T0 - 5,))
        con.commit()
        con.close()
        state = Board(self._nodes(), clock=Clock(T0), outside=self.outside()).sample()
        for lane in state["lanes"]:
            for r in lane["rows"]:
                self.assertTrue(r["last_ok"] is None or isinstance(r["last_ok"], (int, float)), r["last_ok"])

    def test_metrics_path_that_is_a_folder_or_missing(self):
        self.db.mkdir()
        self.assertTrue(isinstance(self.rows(), dict))
        self.db.rmdir()
        self.assertTrue(isinstance(self.rows(), dict))

    def test_the_trioditis_count_survives_the_same_files(self):
        import sqlite3
        for data in (b"", b"junk" * 100):
            self.db.write_bytes(data)
            board = Board(self._nodes(), metrics=lambda: self.db, clock=Clock(T0))
            self.assertTrue(board.sample()["lanes"])
        self.db.unlink()
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE calls (ts REAL)")
        con.commit()
        con.close()
        self.assertTrue(Board(self._nodes(), metrics=lambda: self.db, clock=Clock(T0)).sample()["lanes"])

    def _nodes(self):
        from lunete.nodes import Nodes
        from tests.test_board import TRIODITIS_UP, running
        return Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                     system="Linux", clock=Clock(T0), ttl=0)

    def test_trioditis_count_in_a_database_missing_the_status_column(self):
        import sqlite3
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE calls (ts REAL)")
        con.execute("INSERT INTO calls VALUES (?)", (T0 - 5,))
        con.commit()
        con.close()
        board = Board(self._nodes(), metrics=lambda: self.db, clock=Clock(T0))
        board.sample()


class GhTest(OutsideTest):
    def ci(self, answer, **kw):
        self.repos = [str(self.tmp)]
        self.gh.answers = answer
        rows = [r for r in self.outside(**kw).rows(T0) if r["id"].startswith("ci:")]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_output_that_is_not_what_gh_should_print(self):
        for out in ("", "not json", "null", "{}", "[]", '"x"', "5", "[1, 2, null, []]", "[{}]", "\xff", "[" * 5000):
            with self.subTest(out=out[:12]):
                row = self.ci((0, out, ""))
                self.assertIn(row["state"], ("nodata", "ok", "slow", "down"))

    def test_runs_with_wrong_typed_fields(self):
        for bad in (5, None, [], {}, True, 1.5):
            r = {**run(), "status": bad, "conclusion": bad, "headBranch": bad, "createdAt": bad, "updatedAt": bad, "workflowName": bad}
            with self.subTest(bad=repr(bad)):
                self.ci([r, r])

    def test_updated_before_created_and_in_the_future(self):
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
        r = {**run(), "createdAt": iso(T0), "updatedAt": iso(T0 - 600)}
        row = self.ci([r])
        self.assertNotIn("last run on main took", [x["label"] for x in row["numbers"] + row.get("more", [])])
        f = {**run(), "createdAt": iso(T0 + 9e7), "updatedAt": iso(T0 + 9e7 + 60)}
        self.repos = [str(self.tmp)]
        self.gh.answers = [f]
        state = Board(MetricsDbTest._nodes(self), clock=Clock(T0), outside=self.outside()).sample()
        row = next(r for lane in state["lanes"] for r in lane["rows"] if r["id"].startswith("ci:"))
        for x in row["numbers"]:
            self.assertGreaterEqual(x["value"], 0)
        self.assertTrue(row["last_ok"] is None or row["last_ok"] <= T0, "last OK is in the future")

    def test_a_dates_that_no_clock_can_hold(self):
        r = {**run(), "createdAt": "9999-12-31T23:59:59Z", "updatedAt": "0001-01-01T00:00:00Z"}
        self.ci([r])

    def test_gh_that_times_out_or_cannot_start(self):
        for exc in (subprocess.TimeoutExpired("gh", 10), FileNotFoundError("gh"), PermissionError("gh"), OSError("boom")):
            def raiser(exe, folder, exc=exc):
                raise exc
            self.repos = [str(self.tmp)]
            rows = [r for r in self.outside(run_gh=raiser).rows(T0) if r["id"].startswith("ci:")]
            with self.subTest(type(exc).__name__):
                self.assertEqual(rows[0]["state"], "nodata")
                self.assertTrue(rows[0]["reason"])

    def test_a_gh_that_raises_something_else_is_a_row_not_a_crash(self):
        def raiser(exe, folder):
            raise ValueError("gh's wrapper broke")
        self.repos = [str(self.tmp)]
        rows = [r for r in self.outside(run_gh=raiser).rows(T0) if r["id"].startswith("ci:")]
        self.assertEqual(rows[0]["state"], "nodata")

    def test_repo_entries_that_are_not_folders(self):
        file = self.tmp / "afile"
        file.write_text("x")
        self.repos = [str(self.tmp / "missing"), str(file), 5, None, ["x"], "", "  ", "relative/path", "~nonexistentuser/x", "a\x00b",
                      *[f"/nonexistent/{i}" for i in range(50)]]
        rows = [r for r in self.outside().rows(T0) if r["id"].startswith("ci:")]
        self.assertLessEqual(len(rows), 10)
        self.assertEqual(self.gh.calls, [])  # none of them is a folder gh could run in

    def test_one_call_per_folder_per_two_minutes_even_with_failures(self):
        self.repos = [str(self.tmp)]
        self.gh.answers = (1, "", "boom")
        out = self.outside()
        for dt in (0, 10, 60, 119):
            out.rows(T0 + dt)
        self.assertEqual(len(self.gh.calls), 1)
        out.rows(T0 + GH_EVERY_S)
        self.assertEqual(len(self.gh.calls), 2)

    def test_two_boards_beats_at_once_make_one_call(self):
        self.repos = [str(self.tmp)]
        self.gh.answers = [run()]
        out = self.outside(background=True)
        threads = [threading.Thread(target=out.rows, args=(T0,)) for _ in range(8)]
        [t.start() for t in threads]
        [t.join(5) for t in threads]
        for later in out._ci.values():
            later.wait(5)
        self.assertEqual(len(self.gh.calls), 1)

    def test_a_gh_that_never_answers_does_not_block_the_beat(self):
        never = threading.Event()
        self.addCleanup(never.set)

        def slow(exe, folder):
            never.wait(30)
            return 0, "[]", ""
        self.repos = [str(self.tmp)]
        out = self.outside(run_gh=slow, background=True)
        t0 = time.monotonic()
        for i in range(5):
            out.rows(T0 + i)
        self.assertLess(time.monotonic() - t0, 2)

    def test_a_long_error_line_and_a_secret_in_it_do_not_reach_the_row(self):
        secret = "ghp_" + "a" * 36
        row = self.ci((1, "", f"error: token {secret} " + "x" * 5000))
        self.assertNotIn(secret, json.dumps(row))
        self.assertLessEqual(len(row["reason"]), 400)

    def test_the_gh_command_is_only_ever_run_list(self):
        seen = []

        def fake_run(args, **kw):
            seen.append((args, kw))
            return subprocess.CompletedProcess(args, 0, "[]", "")
        from unittest import mock

        from lunete import board as B
        with mock.patch.object(B.subprocess, "run", fake_run):
            B.real_gh("/usr/bin/gh", self.tmp)
        args, kw = seen[0]
        self.assertEqual(args[1:3], ["run", "list"])
        self.assertEqual(kw["timeout"], B.GH_TIMEOUT_S)
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)


class SameFolderNameTest(OutsideTest):
    """Two repos in folders of the same name: each keeps a row of its own."""

    def folder(self, *parts):
        d = self.tmp.joinpath(*parts)
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def ci(self, out=None):
        return [r for r in (out or self.outside()).rows(self.clock()) if r["id"].startswith("ci:")]

    def board(self):
        nodes = Nodes(8788, systemctl=FakeSystem({}), http_get=FakeHttp({}), system="Linux", clock=self.clock, ttl=0)
        return Board(nodes, clock=self.clock, outside=self.outside())

    def board_ci(self, board):
        return {r["name"]: r for lane in board.sample()["lanes"] for r in lane["rows"] if r["id"].startswith("ci:")}

    def test_a_failing_repo_is_not_hidden_by_a_passing_one(self):
        client, work = self.folder("client", "app"), self.folder("work", "app")
        self.repos = [client, work]
        self.gh = FakeGh({client: [run(conclusion="failure")], work: [run()]})
        rows = self.ci()
        self.assertEqual([(r["name"], r["state"]) for r in rows], [("client/app CI", "down"), ("work/app CI", "ok")])
        self.assertEqual(len({r["id"] for r in rows}), 2, "the page keeps one row per id")

    def test_a_repo_whose_name_nobody_shares_keeps_its_name_and_id(self):
        self.repos = [self.folder("client", "app"), self.folder("work", "app"), self.folder("work", "site")]
        self.gh = FakeGh([run()])
        self.assertEqual([(r["id"], r["name"]) for r in self.ci()][2], ("ci:site", "site CI"))
        self.repos = self.repos[:1]
        self.assertEqual([(r["id"], r["name"]) for r in self.ci()], [("ci:app", "app CI")])

    def test_the_ids_do_not_depend_on_the_order_of_the_list(self):
        self.repos = [self.folder("client", "app"), self.folder("work", "app")]
        self.gh = FakeGh([run()])
        before = {r["name"]: r["id"] for r in self.ci()}
        self.repos.reverse()
        self.assertEqual({r["name"]: r["id"] for r in self.ci()}, before)

    def test_parents_of_the_same_name_too(self):
        self.repos = [self.folder("a", "src", "app"), self.folder("b", "src", "app"), self.folder("c", "app")]
        self.gh = FakeGh([run()])
        self.assertEqual([r["name"] for r in self.ci()], ["a/src/app CI", "b/src/app CI", "c/app CI"])

    def test_one_folder_written_two_ways_is_one_row(self):
        d = self.folder("client", "app")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}):
            self.repos = [d, d + "/", "~/client/app"]
            self.gh = FakeGh([run()])
            self.assertEqual([(r["id"], r["name"]) for r in self.ci()], [("ci:app", "app CI")])
        self.assertEqual(len(self.gh.calls), 1)

    def test_at_most_ten_folders_are_read(self):
        self.repos = [self.folder(f"p{i}", "app") for i in range(12)]
        self.gh = FakeGh([run()])
        self.assertEqual((len(self.ci()), len(self.gh.calls)), (10, 10))

    def test_odd_entries_of_the_same_name_do_not_raise(self):
        self.repos = ["app", "x/app", "/app", "~nobody-by-this-name/app", "/", "//", "\x00/app", "/" + "y" * 90 + "/app"]
        rows = self.ci()
        self.assertEqual(len({r["id"] for r in rows}), len(rows))

    def test_each_keeps_its_own_trend_when_the_list_changes(self):
        client, work = self.folder("client", "app"), self.folder("work", "app")
        self.gh = FakeGh({client: [run(conclusion="failure")], work: [run()]})
        self.repos = [client]
        board = self.board()
        self.board_ci(board)
        self.clock.t += 10
        self.repos.append(work)
        rows = self.board_ci(board)
        points = lambda r: [v for _, v in r["trend"]["points"]]  # noqa: E731
        self.assertEqual(points(rows["client/app CI"]), [1, 1])
        self.assertEqual(points(rows["work/app CI"]), [0])
        self.clock.t += 10
        self.repos.remove(client)
        rows = self.board_ci(board)
        self.assertEqual(points(rows["app CI"]), [0, 0], "work's own line, not client's under the id client had alone")
        self.assertNotIn("series", rows["app CI"])


if __name__ == "__main__":
    unittest.main()
