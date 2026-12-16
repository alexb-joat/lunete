# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The Dashboard's collector: the programs lane, the `numbers` part of the /healthz contract, the 1-hour ring,
and GET /api/dashboard. systemctl, the local pages and the clock are faked; metrics.db is a temp file."""

import http.client
import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from lunete.board import POINTS, Board, Ring
from lunete.nodes import Nodes, contract_numbers, parse_show, unit_state
from tests.test_lunete import free_port
from tests.test_nodes import ACTIVE, FAILED, STOPPED, TIMER, FakeHttp, FakeSystem

TRIODITIS_UP = {"http://127.0.0.1:8787/health": (200, b'{"status": "ok"}')}


def running(**extra):
    return {**ACTIVE, "MemoryCurrent": "50000000", "CPUUsageNSec": "1000000000", "NRestarts": "0",
            "ActiveEnterTimestamp": "Wed 2026-12-16 01:00:00 CET", **extra}


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class UnitMetricsTest(unittest.TestCase):
    def test_memory_cpu_restarts_and_start_time_are_read(self):
        u = unit_state(parse_show("".join(f"{k}={v}\n" for k, v in running(NRestarts="2").items())))
        self.assertEqual(u["memory"], 50_000_000)
        self.assertEqual(u["cpu_ns"], 1_000_000_000)
        self.assertEqual(u["restarts"], 2)
        self.assertIsNotNone(u["since"])

    def test_values_systemd_leaves_unset_are_none(self):
        u = unit_state(parse_show("".join(f"{k}={v}\n" for k, v in running(
            MemoryCurrent="[not set]", CPUUsageNSec="18446744073709551615", NRestarts="", ActiveEnterTimestamp="").items())))
        self.assertEqual((u["memory"], u["cpu_ns"], u["restarts"], u["since"]), (None, None, None, None))

    def test_show_asks_for_the_new_properties(self):
        sysctl = FakeSystem({"trioditis.service": running()})
        Nodes(8788, systemctl=sysctl, http_get=FakeHttp(TRIODITIS_UP), system="Linux").state()
        asked = next(c for c in sysctl.calls if "trioditis.service" in c)[-1]
        for prop in ("MemoryCurrent", "CPUUsageNSec", "NRestarts", "ActiveEnterTimestamp"):
            self.assertIn(prop, asked)


class ContractTest(unittest.TestCase):
    def test_plain_numbers_pass(self):
        body = {"status": "ok", "numbers": [{"label": "queue", "value": 4, "unit": "jobs"}, {"label": "lag", "value": 0.25}]}
        self.assertEqual(contract_numbers(json.dumps(body).encode()),
                         [{"label": "queue", "value": 4, "unit": "jobs"}, {"label": "lag", "value": 0.25, "unit": ""}])

    def test_bad_entries_are_dropped_one_by_one(self):
        body = {"numbers": [{"label": "ok", "value": 1}, {"label": "flag", "value": True}, {"label": "x" * 41, "value": 1},
                            {"label": "neg", "value": -1}, {"value": 3}, "seven", {"label": "u", "value": 1, "unit": "y" * 13},
                            {"label": "inf", "value": 1e309}]}
        self.assertEqual(contract_numbers(json.dumps(body).encode()), [{"label": "ok", "value": 1, "unit": ""}])

    def test_not_json_or_not_a_list_gives_nothing(self):
        for raw in (b"", b"<html>", b"[1,2]", b'{"numbers": {"a": 1}}', b'{"numbers": "4"}'):
            self.assertEqual(contract_numbers(raw), [], raw)

    def test_at_most_eight(self):
        body = {"numbers": [{"label": f"n{i}", "value": i} for i in range(20)]}
        self.assertEqual(len(contract_numbers(json.dumps(body).encode())), 8)

    def test_any_tool_shows_its_own_numbers_on_the_nodes_page(self):
        http = FakeHttp({"http://127.0.0.1:8787/health": (200, b'{"status": "ok", "numbers": [{"label": "queue", "value": 4}]}')})
        state = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=http, system="Linux").state()
        tri = next(n for n in state["nodes"] if n["id"] == "trioditis")
        self.assertEqual(tri["numbers"][0]["label"], "queue")
        self.assertEqual(tri["numbers"][0]["value"], "4")  # the Nodes page prints `value` as text

    def test_ninshubur_state_stays_the_fallback(self):
        http = FakeHttp({"http://127.0.0.1:8790/healthz": (200, b'{"ok": true}'),
                         "http://127.0.0.1:8790/api/state": (200, b'{"totals": {"suggestions": {"new": 3}}}')})
        state = Nodes(8788, systemctl=FakeSystem({"ninshubur.service": running()}), http_get=http, system="Linux").state()
        ns = next(n for n in state["nodes"] if n["id"] == "ninshubur")
        self.assertEqual([(x["label"], x["value"], x["n"]) for x in ns["numbers"]], [("new suggestions", "3", 3)])


class RingTest(unittest.TestCase):
    def test_keeps_one_hour_at_ten_seconds(self):
        self.assertEqual(POINTS, 360)
        r = Ring()
        for i in range(400):
            r.add(float(i), i)
        pts = r.points()
        self.assertEqual(len(pts), 360)
        self.assertEqual(pts[0], [40, 40])
        self.assertEqual(pts[-1], [399, 399])


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.sysctl = FakeSystem({"trioditis.service": running(), "trioditis-refit.timer": TIMER})
        self.http = FakeHttp(dict(TRIODITIS_UP))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = self.tmp / "metrics.db"
        self.nodes = Nodes(8788, systemctl=self.sysctl, http_get=self.http, system="Linux", clock=self.clock, ttl=0)
        self.board = Board(self.nodes, metrics=lambda: self.db, clock=self.clock, cores=1)

    def lane(self, state=None):
        state = state or self.board.state()
        self.assertEqual(state["lanes"][0]["id"], "computer")
        self.assertEqual(state["lanes"][0]["title"], "On this computer")
        return {r["id"]: r for r in state["lanes"][0]["rows"]}

    def calls(self, rows):
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, ts REAL, route TEXT, model TEXT, local INTEGER, status INTEGER, cost REAL)")
        con.executemany("INSERT INTO calls (ts, local, status) VALUES (?, 0, ?)", rows)
        con.commit()
        con.close()

    def test_a_running_program_is_ok_with_its_memory(self):
        rows = self.lane()
        tri = rows["trioditis"]
        self.assertEqual((tri["state"], tri["word"], tri["reason"]), ("ok", "ok", ""))
        self.assertEqual(tri["last_ok"], self.clock.t)
        mem = next(n for n in tri["numbers"] + tri["more"] if n["label"] == "memory")
        self.assertEqual((mem["value"], mem["unit"], mem["text"]), (50.0, "MB", "50 MB"))

    def test_lunete_is_always_a_row_with_its_read_time(self):
        lun = self.lane()["lunete"]
        self.assertEqual(lun["state"], "ok")
        self.assertTrue(any(n["label"] == "read time" and n["unit"] == "ms" for n in lun["numbers"] + lun["more"]))

    def test_stopping_a_service_turns_its_row_down_and_keeps_last_ok(self):
        first_ok = self.clock.t
        self.board.sample()
        self.sysctl.units["trioditis.service"] = dict(STOPPED)
        del self.http.answers["http://127.0.0.1:8787/health"]
        self.clock.t += 10
        tri = self.lane()["trioditis"]
        self.assertEqual((tri["state"], tri["word"]), ("down", "down"))
        self.assertIn("trioditis.service", tri["reason"])
        self.assertEqual(tri["last_ok"], first_ok)

    def test_a_failed_unit_is_down_a_restarting_one_is_slow(self):
        self.sysctl.units["trioditis.service"] = dict(FAILED)
        self.assertEqual(self.lane()["trioditis"]["state"], "down")
        self.sysctl.units["trioditis.service"] = running(ActiveState="activating", SubState="auto-restart")
        self.clock.t += 10
        tri = self.lane()["trioditis"]
        self.assertEqual((tri["state"], tri["word"]), ("slow", "slow"))
        self.assertIn("restarting", tri["reason"])

    def test_never_ok_has_no_last_ok(self):
        self.sysctl.units["trioditis.service"] = dict(FAILED)
        self.assertIsNone(self.lane()["trioditis"]["last_ok"])

    def test_requests_and_errors_in_the_last_hour_lead_trioditis(self):
        now = self.clock.t
        self.calls([(now - 60, 200), (now - 120, 200), (now - 300, 502), (now - 7200, 500)])
        tri = self.lane()["trioditis"]
        self.assertEqual([(n["label"], n["value"]) for n in tri["numbers"][:2]], [("requests, last hour", 3), ("errors, last hour", 1)])

    def test_at_most_three_numbers_rest_in_more(self):
        body = {"status": "ok", "numbers": [{"label": f"n{i}", "value": i} for i in range(5)]}
        self.http.answers["http://127.0.0.1:8787/health"] = (200, json.dumps(body).encode())
        tri = self.lane()["trioditis"]
        self.assertEqual([n["label"] for n in tri["numbers"]], ["n0", "n1", "n2"])
        self.assertEqual([n["label"] for n in tri["more"]][:2], ["n3", "n4"])

    def test_cpu_share_comes_from_two_reads(self):
        self.board.sample()
        self.sysctl.units["trioditis.service"] = running(CPUUsageNSec=str(1_000_000_000 + 500_000_000))
        self.clock.t += 10
        tri = self.lane()["trioditis"]
        cpu = next(n for n in tri["numbers"] + tri["more"] if n["label"] == "CPU")
        self.assertEqual((cpu["value"], cpu["text"]), (5.0, "5 %"))

    def test_cpu_is_a_share_of_the_whole_machine(self):
        board = Board(self.nodes, metrics=lambda: None, clock=self.clock, cores=8)
        board.sample()
        self.sysctl.units["trioditis.service"] = running(CPUUsageNSec=str(1_000_000_000 + 40_000_000_000))  # 4 cores busy for 10 s
        self.clock.t += 10
        row = board.sample()["lanes"][0]["rows"][0]
        cpu = next(n for n in row["numbers"] + row["more"] if n["label"] == "CPU")
        self.assertEqual(cpu["value"], 50.0)

    def test_trend_follows_the_first_number(self):
        for _ in range(3):
            self.board.sample()
            self.clock.t += 10
        tri = self.lane()["trioditis"]
        self.assertEqual(tri["trend"]["label"], tri["numbers"][0]["label"])
        self.assertEqual(len(tri["trend"]["points"]), 4)

    def test_state_reuses_a_fresh_sample(self):
        self.board.sample()
        n = len(self.sysctl.calls)
        self.board.state()
        self.assertEqual(len(self.sysctl.calls), n)

    def test_state_says_how_old_its_sample_is(self):
        # The page asks again just after the next sample is due, rather than on a timer of its own.
        self.board.sample()
        self.clock.t += 4
        self.assertEqual(self.board.state()["age"], 4)
        self.clock.t += 7  # past the interval: a new sample, so it is new again
        self.assertEqual(self.board.state()["age"], 0)

    def test_the_background_loop_keeps_its_beat_when_a_read_is_slow(self):
        # A sample every 10 s means one starts every 10 s, not 10 s after the last one ended.
        waits = []
        board = Board(self.nodes, metrics=lambda: None, clock=self.clock, interval=10)
        board.sample = lambda: threading.Event().wait(0.3)

        def wait(t):
            waits.append(t)
            return len(waits) >= 2

        board._stop.wait = wait
        board.start()
        for _ in range(300):
            if len(waits) >= 2:
                break
            threading.Event().wait(0.01)
        self.assertEqual(len(waits), 2)
        self.assertTrue(all(9.5 < w < 9.8 for w in waits), waits)

    def test_a_failed_background_sample_is_reported_not_hidden(self):
        self.board.sample()
        self.board.interval = 0.01
        self.nodes.state = lambda force=False: 1 / 0
        self.board.start()
        self.addCleanup(self.board.stop)
        for _ in range(200):
            if self.board.error:
                break
            threading.Event().wait(0.01)
        self.board.stop()
        self.board.interval = 1e9  # the last good rows stay; the error rides along
        self.assertIn("ZeroDivisionError", self.board.state()["error"])
        self.assertIn("trioditis", self.lane()["trioditis"]["id"])

    def test_without_systemd_rows_still_come_from_ports(self):
        sysctl = FakeSystem({}, user_systemd=False)
        nodes = Nodes(8788, systemctl=sysctl, http_get=FakeHttp(dict(TRIODITIS_UP)), system="Linux", clock=self.clock, ttl=0)
        state = Board(nodes, metrics=lambda: None, clock=self.clock).state()
        rows = self.lane(state)
        self.assertEqual(rows["trioditis"]["state"], "ok")
        self.assertTrue(state["note"])


class DashboardApiTest(unittest.TestCase):
    def test_get_dashboard_over_http(self):
        from lunete.server import Hub, serve
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        port = free_port()
        nodes = Nodes(port, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux")
        httpd = serve(Hub("demo", [], None, {}), home, port, nodes=nodes, board=Board(nodes, metrics=lambda: None))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/api/dashboard", headers={"Host": f"127.0.0.1:{port}"})
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        self.assertEqual(r.status, 200)
        self.assertEqual(data["lanes"][0]["id"], "computer")
        self.assertIn("trioditis", [row["id"] for row in data["lanes"][0]["rows"]])


if __name__ == "__main__":
    unittest.main()
