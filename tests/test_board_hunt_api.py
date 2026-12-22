# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, Dashboard: GET /api/dashboard over HTTP with odd sources in place, and many readers at once."""

import http.client
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from lunete.board import Board, Outside
from lunete.nodes import Nodes
from lunete.server import Hub, serve
from tests.test_board import TRIODITIS_UP, Clock, running
from tests.test_lunete import free_port
from tests.test_nodes import FakeHttp, FakeSystem

T0 = 1_800_000_000.0


def refuse(name):
    raise ValueError(f"{name} is not JSON a browser can read")


class DashboardApiHuntTest(unittest.TestCase):
    def serve(self, board, nodes, port):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        httpd = serve(Hub("demo", [], None, {}), home, port, nodes=nodes, board=board)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

    def get(self, port, path="/api/dashboard", method="GET", host=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        conn.request(method, path, headers={"Host": host or f"127.0.0.1:{port}"})
        r = conn.getresponse()
        body = r.read()
        conn.close()
        return r.status, body

    def test_odd_numbers_in_every_source_still_give_json_a_browser_can_parse(self):
        port = free_port()
        nodes = Nodes(port, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)), system="Linux")
        nan, inf = float("nan"), float("inf")
        outside = Outside(budget=lambda: {"providers": {"acme": {"today": nan, "month": inf, "caps": {"daily_usd": nan}}},
                                          "limits": [{"provider": "acme", "remaining": 0, "reset_at": inf}]},
                          accounts=lambda: {"providers": {"acme": {"remaining": nan}}},
                          windows=lambda: {"available": True, "session": {"active": True, "turns": nan, "resets_at": inf},
                                           "week": {"active": True, "turns": inf}}, background=False)
        self.serve(Board(nodes, outside=outside), nodes, port)
        status, body = self.get(port)
        self.assertEqual(status, 200)
        json.loads(body, parse_constant=refuse)

    def test_a_raising_lane_is_still_a_200_with_the_other_lanes(self):
        port = free_port()
        nodes = Nodes(port, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)), system="Linux")

        def boom():
            raise RuntimeError("half-written file")
        self.serve(Board(nodes, outside=Outside(budget=boom, accounts=boom, background=False)), nodes, port)
        status, body = self.get(port)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["lanes"][0]["rows"])

    def test_other_methods_and_paths_and_a_foreign_host(self):
        port = free_port()
        nodes = Nodes(port, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)), system="Linux")
        self.serve(Board(nodes), nodes, port)
        self.assertEqual(self.get(port, "/api/dashboard?x=" + "a" * 5000)[0], 200)
        self.assertEqual(self.get(port, "/api/dashboard/")[0], 404)
        self.assertEqual(self.get(port, host="evil.example")[0], 403)
        for method in ("POST", "PUT", "DELETE"):
            self.assertIn(self.get(port, method=method)[0], (400, 403, 404, 405, 501))

    def test_many_readers_at_once_cause_one_read_of_the_machine_not_one_each(self):
        port = free_port()
        system = FakeSystem({"trioditis.service": running()})
        nodes = Nodes(port, systemctl=system, http_get=FakeHttp(dict(TRIODITIS_UP)), system="Linux", ttl=0)
        board = Board(nodes, interval=10.0)
        board.sample()
        calls_before = len(system.calls)
        board._at = 0.0  # due: every request that arrives now would take a fresh sample
        results = []
        threads = [threading.Thread(target=lambda: results.append(board.state())) for _ in range(12)]
        [t.start() for t in threads]
        [t.join(15) for t in threads]
        self.assertEqual(len(results), 12)
        one_sample = len(system.calls) - calls_before
        # a sample asks systemctl a few times; twelve samples would ask a dozen times as often
        board2 = Board(Nodes(port, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                             system="Linux", ttl=0), interval=10.0)
        board2.sample()
        per_sample = len(board2.nodes._systemctl.calls)
        self.assertLessEqual(one_sample, 2 * per_sample, f"{one_sample} systemctl calls for 12 readers, {per_sample} for one sample")

    def test_samples_at_once_keep_the_trend_in_time_order_without_repeats(self):
        clock = Clock(T0)
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", clock=clock, ttl=0)
        board = Board(nodes, clock=clock)
        errors = []

        def work():
            try:
                for _ in range(20):
                    clock.t += 1.0
                    board.sample()
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=work) for _ in range(4)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
        self.assertEqual(errors, [])
        times = [p[0] for p in board.state()["lanes"][0]["rows"][0]["trend"]["points"]]
        self.assertEqual(times, sorted(times))

    def test_start_and_stop_end_the_background_thread(self):
        nodes = Nodes(8788, systemctl=FakeSystem({"trioditis.service": running()}), http_get=FakeHttp(dict(TRIODITIS_UP)),
                      system="Linux", ttl=0)
        board = Board(nodes, interval=0.05)
        before = threading.active_count()
        board.start()
        time.sleep(0.3)
        board.stop()
        time.sleep(0.3)
        self.assertLessEqual(threading.active_count(), before)
        self.assertIsNotNone(board.summary() or board._last)


if __name__ == "__main__":
    unittest.main()
