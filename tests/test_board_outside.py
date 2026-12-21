# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Dashboard's Outside services lane: model providers from Trioditis's metrics.db and budget, the Claude plan's
windows and stops, and GitHub Actions through a fake `gh`. Nothing here reaches the network."""

import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from lunete.board import Board, Later, Outside
from lunete.nodes import Nodes
from lunete.settings import SettingsError, defaults, merge
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_nodes import FakeHttp, FakeSystem

T0 = 1_800_000_000.0


def run(status="completed", conclusion="success", branch="main", created=T0 - 900, took=300, workflow="CI"):
    from datetime import datetime, timezone
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")  # noqa: E731
    return {"databaseId": int(created), "workflowName": workflow, "displayTitle": "a commit title", "status": status,
            "conclusion": conclusion if status == "completed" else "", "headBranch": branch, "event": "push",
            "createdAt": iso(created), "updatedAt": iso(created + took), "url": "https://github.com/o/r/actions/runs/1"}


class FakeGh:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, exe, folder):
        self.calls.append((exe, str(folder)))
        a = self.answers[str(folder)] if isinstance(self.answers, dict) else self.answers
        return a if isinstance(a, tuple) else (0, json.dumps(a), "")


class OutsideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.clock = Clock(T0)
        self.db = self.tmp / "metrics.db"
        self.budget = {"available": True, "providers": {}, "limits": []}
        self.accounts = {"available": False, "providers": {}}
        self.windows = None
        self.stalls = []
        self.repos = []
        self.gh = FakeGh([])

    def outside(self, **kw):
        args = dict(metrics=lambda: self.db, budget=lambda: self.budget, accounts=lambda: self.accounts,
                    windows=lambda: self.windows, stalls=lambda: self.stalls, repos=lambda: self.repos,
                    gh=lambda: "/usr/bin/gh", run_gh=self.gh, background=False)
        return Outside(**{**args, **kw})

    def rows(self, out=None):
        return {r["id"]: r for r in (out or self.outside()).rows(self.clock())}

    def nums(self, row):
        return {x["label"]: x["value"] for x in row["numbers"] + row.get("more", [])}

    def calls(self, rows):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, ts REAL, route TEXT, model TEXT, local INTEGER, "
                    "status INTEGER, cost REAL, provider TEXT)")
        con.executemany("INSERT INTO calls (ts, local, status, provider) VALUES (?, ?, ?, ?)", rows)
        con.commit()
        con.close()

    # -- model providers

    def test_a_provider_row_has_its_calls_errors_and_spend_today(self):
        self.calls([(T0 - 600, 0, 200, "anthropic"), (T0 - 300, 0, 529, "anthropic"), (T0 - 60, 0, 200, "anthropic"),
                    (T0 - 7200, 0, 200, "anthropic"), (T0 - 60, 1, 200, "ollama")])
        self.budget["providers"] = {"anthropic": {"today": 0.4321, "month": 12.5, "calls_month": 40, "caps": {}}}
        rows = self.rows()
        row = rows["provider:anthropic"]
        self.assertEqual((row["name"], row["state"], row["word"]), ("anthropic", "ok", "ok"))
        self.assertEqual([x["label"] for x in row["numbers"]][:3], ["calls, last hour", "errors, last hour", "spent today"])  # the Board shows these 3
        self.assertEqual(self.nums(row)["calls, last hour"], 3)
        self.assertEqual(self.nums(row)["errors, last hour"], 1)
        self.assertEqual(self.nums(row)["spent today"], 0.43)
        self.assertEqual(self.nums(row)["spent this month"], 12.5)
        self.assertEqual(row["last_ok"], T0 - 60)
        self.assertNotIn("provider:ollama", rows, "a local model is on this computer, not outside")

    def test_a_provider_whose_last_three_calls_failed_is_down(self):
        self.calls([(T0 - 600, 0, 200, "openai")] + [(T0 - t, 0, 503, "openai") for t in (300, 200, 100)])
        row = self.rows()["provider:openai"]
        self.assertEqual(row["state"], "down")
        self.assertEqual(row["reason"], "its last 3 calls failed")
        self.assertEqual(row["last_ok"], T0 - 600)

    def test_a_provider_whose_last_call_failed_is_slow(self):
        self.calls([(T0 - 600, 0, 200, "openai"), (T0 - 100, 0, 429, "openai")])
        row = self.rows()["provider:openai"]
        self.assertEqual((row["state"], row["reason"]), ("slow", "its last call failed (429)"))

    def test_a_provider_at_its_daily_cap_is_slow(self):
        self.calls([(T0 - 60, 0, 200, "openrouter")])
        self.budget["providers"] = {"openrouter": {"today": 5.0, "month": 9.0, "calls_month": 3, "caps": {"daily_usd": 5.0}}}
        row = self.rows()["provider:openrouter"]
        self.assertEqual((row["state"], row["reason"]), ("slow", "spent $5.00 today, its daily cap is $5.00"))

    def test_a_used_up_rate_limit_is_slow_until_it_resets(self):
        self.calls([(T0 - 60, 0, 200, "anthropic")])
        self.budget["limits"] = [{"provider": "anthropic", "name": "requests", "limit": 50, "remaining": 0,
                                  "reset_at": T0 + 90, "seen": T0 - 30}]
        row = self.rows()["provider:anthropic"]
        self.assertEqual((row["state"], row["reason"]), ("slow", "its requests limit is used up; it resets in 1 min 30 s"))
        self.clock.t += 120
        self.assertEqual(self.rows()["provider:anthropic"]["state"], "ok")

    def test_a_provider_with_no_calls_this_hour_has_no_data(self):
        self.calls([(T0 - 7200, 0, 200, "anthropic")])
        self.budget["providers"] = {"anthropic": {"today": 0.0, "month": 1.0, "calls_month": 1, "caps": {}}}
        row = self.rows()["provider:anthropic"]
        self.assertEqual((row["state"], row["reason"], row["last_ok"]), ("nodata", "no calls in the last hour", T0 - 7200))

    def test_credit_left_comes_from_the_account(self):
        self.calls([(T0 - 60, 0, 200, "openrouter")])
        self.accounts = {"available": True, "providers": {"openrouter": {"kind": "credits", "remaining": 7.5},
                                                          "openai": {"error": "no API key set"}}}
        rows = self.rows()
        self.assertEqual(self.nums(rows["provider:openrouter"])["credit left"], 7.5)
        self.assertNotIn("provider:openai", rows, "an account Trioditis can't read, with no calls, is no row")

    def test_an_old_metrics_db_without_providers_gives_no_rows(self):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, ts REAL, local INTEGER, status INTEGER, cost REAL)")
        con.execute("INSERT INTO calls (ts, local, status) VALUES (?, 0, 200)", (T0 - 60,))
        con.commit()
        con.close()
        self.assertEqual(self.rows(), {})

    def test_no_metrics_db_gives_no_provider_rows(self):
        self.db = self.tmp / "missing.db"
        self.assertEqual(self.rows(), {})

    # -- the Claude plan

    def plan(self, session_turns=12, week_turns=300, active=True):
        return {"available": True, "now": T0, "session": {"active": active, "turns": session_turns, "resets_at": T0 + 3600 if active else None},
                "week": {"active": True, "turns": week_turns, "resets_at": T0 + 86400}}

    def test_the_claude_plan_row_counts_turns_and_the_reset(self):
        self.windows = self.plan()
        row = self.rows()["claude-plan"]
        self.assertEqual((row["name"], row["state"]), ("Claude plan", "ok"))
        self.assertEqual(self.nums(row), {"turns, 5-h window": 12, "resets in": 60, "turns, this week": 300})
        self.assertEqual(row["numbers"][1]["unit"], "min")
        self.assertEqual(row["last_ok"], T0)

    def test_a_usage_limit_stop_turns_the_plan_down(self):
        self.windows = self.plan()
        self.stalls = [{"kind": "usage_limit_reached", "resets": "3pm (Europe/Belgrade)"},
                       {"kind": "usage_limit_reached", "resets": None}]
        row = self.rows()["claude-plan"]
        self.assertEqual(row["state"], "down")
        self.assertEqual(row["reason"], "a usage limit stopped 2 sessions here; it resets 3pm (Europe/Belgrade)")

    def test_a_connection_stop_makes_the_plan_slow(self):
        self.windows = self.plan()
        self.stalls = [{"kind": "connection_failed", "resets": None}, {"kind": "autocompact_thrashing", "resets": None}]
        row = self.rows()["claude-plan"]
        self.assertEqual((row["state"], row["reason"]), ("slow", "a session here couldn't reach the API"))

    def test_no_window_open_has_no_data_and_no_reset(self):
        self.windows = self.plan(session_turns=0, active=False)
        self.windows["week"]["active"] = False
        row = self.rows()["claude-plan"]
        self.assertEqual(row["state"], "nodata")
        self.assertNotIn("resets in", self.nums(row))

    def test_no_transcripts_no_plan_row(self):
        self.windows = {"available": False}
        self.assertNotIn("claude-plan", self.rows())

    # -- GitHub Actions

    def repo(self, name="trioditis"):
        d = self.tmp / name
        d.mkdir()
        self.repos.append(str(d))
        return str(d)

    def test_ci_is_off_until_a_repo_is_listed(self):
        self.assertEqual([k for k in self.rows() if k.startswith("ci:")], [])
        self.assertEqual(self.gh.calls, [], "gh never runs while runs.remote_repos is empty")

    def test_the_newest_finished_run_on_main_sets_the_state(self):
        d = self.repo()
        self.gh = FakeGh([run("in_progress", branch="main", created=T0 - 60), run(conclusion="failure", branch="fix", created=T0 - 300),
                          run(conclusion="success", created=T0 - 900, took=240), run(conclusion="failure", created=T0 - 2000)])
        row = self.rows()["ci:trioditis"]
        self.assertEqual((row["name"], row["state"]), ("trioditis CI", "ok"))
        self.assertEqual(self.nums(row), {"failed, last 5 runs": 2, "running now": 1, "last run on main took": 4})
        self.assertEqual(row["last_ok"], T0 - 900 + 240)
        self.assertEqual(self.gh.calls, [("/usr/bin/gh", d)])

    def test_a_failed_run_on_main_is_down_and_names_the_workflow(self):
        self.repo()
        self.gh = FakeGh([run(conclusion="failure", workflow="CodeQL"), run(conclusion="success", created=T0 - 5000)])
        row = self.rows()["ci:trioditis"]
        self.assertEqual((row["state"], row["reason"]), ("down", "the last run on main failed (CodeQL)"))

    def test_a_cancelled_run_on_main_is_slow(self):
        self.repo()
        self.gh = FakeGh([run(conclusion="cancelled")])
        self.assertEqual(self.rows()["ci:trioditis"]["state"], "slow")

    def test_gh_is_asked_at_most_every_two_minutes(self):
        self.repo()
        self.gh = FakeGh([run()])
        out = self.outside()
        out.rows(self.clock())
        self.clock.t += 60
        out.rows(self.clock())
        self.assertEqual(len(self.gh.calls), 1)
        self.clock.t += 61
        out.rows(self.clock())
        self.assertEqual(len(self.gh.calls), 2)

    def test_gh_trouble_is_a_no_data_row_that_says_why(self):
        self.repo("a")
        self.repo("b")
        self.gh = FakeGh({self.repos[0]: (4, "", "To get started with GitHub CLI, please run:  gh auth login"),
                          self.repos[1]: (0, "not json", "")})
        rows = self.rows()
        self.assertEqual((rows["ci:a"]["state"], rows["ci:a"]["reason"]), ("nodata", "gh isn't logged in: run gh auth login"))
        self.assertEqual(rows["ci:b"]["reason"], "gh run list printed something that isn't a JSON list")

    def test_no_gh_and_a_missing_folder_say_so(self):
        self.repos += [os.path.abspath("/nowhere/at/all"), "relative/path"]  # abspath: on Windows /nowhere has no drive, so it isn't absolute
        rows = self.rows(self.outside(gh=lambda: None))
        self.assertEqual(rows["ci:all"]["reason"], "the GitHub CLI gh isn't installed")
        rows = self.rows()
        self.assertEqual(rows["ci:all"]["reason"], "this folder doesn't exist")
        self.assertEqual(rows["ci:path"]["reason"], "this isn't an absolute path")
        self.assertEqual(self.gh.calls, [])

    def test_order_is_providers_then_the_plan_then_ci(self):
        self.calls([(T0 - 60, 0, 200, "openai"), (T0 - 60, 0, 200, "anthropic")])
        self.windows = self.plan()
        self.repo()
        self.gh = FakeGh([run()])
        self.assertEqual(list(self.rows()), ["provider:anthropic", "provider:openai", "claude-plan", "ci:trioditis"])


class LaterTest(unittest.TestCase):
    def test_a_slow_read_runs_in_the_background_and_the_last_answer_is_used(self):
        gate, n = threading.Event(), []

        def read():
            gate.wait(5)
            n.append(1)
            return len(n)
        later = Later(read, every=60)
        self.assertEqual(later.get(0.0), (None, ""), "the first answer isn't in yet")
        self.assertEqual(later.get(1.0), (None, ""), "one read at a time")
        gate.set()
        later.wait(5)
        self.assertEqual(later.get(2.0), (1, ""))
        self.assertEqual(n, [1])

    def test_a_failed_read_keeps_the_last_answer_and_says_why(self):
        answers = [1, RuntimeError("boom")]

        def read():
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        later = Later(read, every=10, background=False)
        self.assertEqual(later.get(0.0), (1, ""))
        self.assertEqual(later.get(20.0), (1, "RuntimeError: boom"))


class SettingTest(unittest.TestCase):
    def test_remote_repos_is_a_list_of_folders_off_by_default(self):
        self.assertEqual(defaults()["runs"]["remote_repos"], [])
        self.assertEqual(merge(defaults(), {"runs": {"remote_repos": [" /a ", "/a", "/b"]}})["runs"]["remote_repos"], ["/a", "/b"])
        for bad in ("/a", [f"/{i}" for i in range(11)], [""], [3]):
            with self.assertRaises(SettingsError):
                merge(defaults(), {"runs": {"remote_repos": bad}})


class BoardLaneTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                           system="Linux", clock=self.clock, ttl=0)

    def test_outside_services_is_the_third_lane(self):
        out = Outside(windows=lambda: OutsideTest.plan(None), background=False)  # plan() reads nothing from self
        st = Board(self.nodes, clock=self.clock, outside=out).state()
        self.assertEqual([x["id"] for x in st["lanes"]], ["computer", "tools", "outside", "team"])
        lane = st["lanes"][2]
        self.assertEqual(lane["title"], "Outside services")
        row = lane["rows"][0]
        self.assertEqual((row["id"], row["open"], row["trend"]["label"]), ("claude-plan", None, "turns, 5-h window"))

    def test_an_empty_lane_says_what_would_fill_it(self):
        lane = Board(self.nodes, clock=self.clock, outside=Outside(background=False)).state()["lanes"][2]
        self.assertEqual(lane["rows"], [])
        self.assertIn("runs.remote_repos", lane["empty"])

    def test_without_a_watched_folder_the_lane_says_so(self):
        lane = Board(self.nodes, clock=self.clock).state()["lanes"][2]
        self.assertIn("lunete watch", lane["empty"])


if __name__ == "__main__":
    unittest.main()
