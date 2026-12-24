# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt on the sources area: the poller's threads survive odd events, odd errors and clock steps.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import time
import unittest
from unittest import mock

from lunete.poller import Poller


class PollerEdgesTest(unittest.TestCase):
    def test_one_event_that_cannot_be_published_does_not_cost_the_rest_of_the_batch(self):
        got = []

        def publish(ev):
            if ev["n"] == 2:
                raise ValueError("cannot encode")
            got.append(ev["n"])

        class Src:
            def poll(self):
                return [{"n": 1}, {"n": 2}, {"n": 3}]

        said = []
        p = Poller("files", Src(), 1, publish, warn=said.append)
        p.once()
        self.assertEqual(got, [1, 3])
        self.assertIn("cannot encode", p.health()["error"])  # still said, so it can be found

    def test_a_warning_that_cannot_be_written_does_not_end_the_source(self):
        class Bad:
            def poll(self):
                raise RuntimeError("away")

        def broken(msg):
            raise BrokenPipeError(32, "stderr is gone")

        p = Poller("files", Bad(), 0.05, lambda ev: None, warn=broken)
        p.once()  # "Never raises"
        self.assertEqual(p.health()["errors"], 1)

    def test_the_thread_keeps_polling_after_a_warning_failed(self):
        calls = []

        class Bad:
            def poll(self):
                calls.append(1)
                raise RuntimeError("away")

        def broken(msg):
            raise ValueError("I/O operation on closed file")

        p = Poller("files", Bad(), 0.05, lambda ev: None, warn=broken)
        p.start()
        try:
            time.sleep(0.4)
            self.assertGreaterEqual(len(calls), 2)
            self.assertTrue(p.is_alive())
        finally:
            p.stop.set()

    def test_a_hung_source_still_reads_stalled_after_the_clock_stepped_back(self):
        p = Poller("files", mock.Mock(poll=lambda: []), 1, lambda ev: None)
        p.once()
        p.last_ok = time.time() + 3600  # the wall clock was set back an hour after the last good poll
        p._ok_mono -= 100  # while 100 real seconds went by
        h = p.health()
        self.assertTrue(h["stalled"], h)
        self.assertGreaterEqual(h["silent_s"], 99)

    def test_a_long_interval_does_not_read_as_stalled_between_two_polls(self):
        p = Poller("files", mock.Mock(poll=lambda: []), 60, lambda ev: None)
        p.once()
        self.assertFalse(p.health(now=p.last_ok + 45)["stalled"])
        self.assertTrue(p.health(now=p.last_ok + 181)["stalled"])  # three polls missed

    def test_an_interval_that_is_not_a_number_still_polls(self):
        for bad in (float("nan"), float("inf"), -1, 0):
            p = Poller("files", mock.Mock(poll=lambda: []), bad, lambda ev: None)
            self.assertTrue(0 < p.interval < 1e6, (bad, p.interval))


if __name__ == "__main__":
    unittest.main()
