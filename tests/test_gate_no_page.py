# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A held command with no Lunete page open: nobody would see it, so it is answered at once and says what to do."""

import http.client
import json
import threading
import time
import unittest
from unittest import mock

from lunete import gate, gate_hook
from lunete.auth import Owner
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_gate import RM, ask_body, hook_input, temp_home, until
from tests.test_lunete import free_port

URL = "http://127.0.0.1:4321/"
ASK_AND_DENY = (*((m, "ask") for m in gate.ASK_MODES),
                *((m, "deny") for m in ("auto", "bypassPermissions", "dontAsk", "somethingNew", None)))


class NoPageTest(unittest.TestCase):
    """The rule itself, with a made-up count of how long the last page has been away (None: one is open)."""

    def setUp(self):
        self.away = 3600.0
        self.gate = gate.Gate(temp_home(self), wait=lambda: 30, page_away=lambda: self.away, page_url=URL)
        self.gate.poll_s = 0.02

    def wait_in_background(self, mode="auto"):
        req, out = self.gate.submit(ask_body(RM, mode=mode)), {}
        t = threading.Thread(target=lambda: out.update(self.gate.wait(req)), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        return req, out

    def test_it_is_answered_at_once_and_never_with_an_allow(self):
        for mode, want in ASK_AND_DENY:
            began = time.monotonic()
            r = self.gate.wait(self.gate.submit(ask_body(RM, mode=mode)))
            self.assertLess(time.monotonic() - began, 2, mode)
            self.assertEqual((r["decision"], r["outcome"], r["fallback"]), (want, "no page", True), mode)
            self.assertTrue(r["reason"].startswith("No Lunete page is open"), r["reason"])
            self.assertIn(URL, r["reason"])
        self.assertEqual(self.gate.pending(), [])

    def test_the_refusal_says_what_to_do(self):
        r = self.gate.wait(self.gate.submit(ask_body(RM, mode="auto")))
        self.assertEqual(r["reason"], f"No Lunete page is open, so nobody could approve this: open {URL} and run it again.")

    def test_the_log_keeps_it(self):
        self.gate.wait(self.gate.submit(ask_body(RM)))
        row = self.gate.log_rows()["rows"][0]
        self.assertEqual((row["outcome"], row["who"]["name"]), ("no page", "no answer"))

    def test_a_page_that_is_only_reloading_refuses_nothing(self):
        self.away = 1.0
        req, out = self.wait_in_background()
        time.sleep(0.2)
        self.assertEqual(out, {})
        self.away = None  # it is back
        time.sleep(0.1)
        self.gate.decide(req.id, "allow")
        until(self, lambda: out)
        self.assertEqual(out["outcome"], "allowed")

    def test_a_page_that_does_not_come_back_ends_the_wait_after_the_grace(self):
        self.gate.page_grace_s, began = 0.5, time.monotonic()
        self.gate._page_away = lambda: time.monotonic() - began
        _, out = self.wait_in_background()
        time.sleep(0.2)
        self.assertEqual(out, {})
        until(self, lambda: out)
        self.assertEqual((out["decision"], out["outcome"]), ("deny", "no page"))

    def test_a_page_that_went_this_very_moment_is_not_an_open_one(self):
        """Python 3.10's clock on Windows moves in steps of about 16 ms, so a page that just went is 0.0 s away."""
        hub = Hub("demo", [], None, {})
        with mock.patch("time.monotonic", return_value=5.0):
            with hub.page():
                self.assertIsNone(hub.page_away())
            self.assertEqual(hub.page_away(), 0.0)
        self.away = 0.0
        _, out = self.wait_in_background()
        time.sleep(0.2)
        self.assertEqual(out, {})
        self.away = 3600.0
        until(self, lambda: out)
        self.assertEqual((out["decision"], out["outcome"]), ("deny", "no page"))

    def test_once_a_page_could_show_it_the_whole_wait_stands(self):
        """A phone that locks, or a tab closed while deciding, doesn't refuse a command somebody has seen."""
        self.away = None
        req, out = self.wait_in_background()
        time.sleep(0.1)
        self.away = 3600.0
        time.sleep(0.2)
        self.assertEqual(out, {})
        self.gate.decide(req.id, "deny")
        until(self, lambda: out)
        self.assertEqual(out["outcome"], "denied")

    def test_not_knowing_counts_as_open(self):
        def broken():
            raise RuntimeError("made up")
        for away in (None, broken):
            self.gate._page_away = away
            req, out = self.wait_in_background()
            time.sleep(0.1)
            self.assertEqual(out, {})
            self.gate.decide(req.id, "deny")
            until(self, lambda out=out: out)

    def test_an_old_reason_still_tells_what_to_do_without_an_address(self):
        out = gate.fallback("auto", "no page")["hookSpecificOutput"]
        self.assertEqual(out["permissionDecision"], "deny")
        self.assertIn("open Lunete's page and run it again", out["permissionDecisionReason"])


class OpenPagesTest(unittest.TestCase):
    """What the server counts as an open page: a live event stream; and the real hook against it."""

    def setUp(self):
        self.home, self.port = temp_home(self), free_port()
        self.hub = Hub("demo", [], None, {})
        self.gate = gate.Gate(self.home, wait=lambda: 30, publish=self.hub.publish, page_away=self.hub.page_away,
                              page_url=f"http://127.0.0.1:{self.port}/")
        self.gate.poll_s, self.gate.page_grace_s = 0.05, 4.0
        httpd = serve(self.hub, self.home, self.port, None, Owner(self.home), Settings(self.home / "settings.json"), gate=self.gate)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": self.port}))

    def page(self):
        """A page's live stream, open once its first line has arrived. Returns what closes it."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/api/events?after=0")
        r = c.getresponse()
        r.readline()

        def close():
            r.close()
            c.close()
        self.addCleanup(close)
        return close

    def hook(self, mode="auto"):
        """The hook's own answer to a held command, on its own thread."""
        out, call = {}, json.dumps(hook_input(RM, mode))
        t = threading.Thread(target=lambda: out.update(gate_hook.check(call, lambda: self.home) or {"passed": True}), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        return out

    def test_the_count_follows_the_streams(self):
        self.assertLess(self.hub.page_away(), 4)  # Lunete has just started: a page may be on its way back
        one, two = self.page(), self.page()
        self.assertIsNone(self.hub.page_away())
        one()
        time.sleep(5)  # longer than a closed stream takes to be noticed
        self.assertIsNone(self.hub.page_away())
        two()
        until(self, lambda: self.hub.page_away() is not None, 10)

    def test_the_hook_is_answered_soon_and_told_the_address(self):
        self.hub.page_seen -= 60  # the last page went a minute ago
        began = time.monotonic()
        out = self.hook()
        until(self, lambda: out, 5)
        self.assertLess(time.monotonic() - began, 3)
        said = out["hookSpecificOutput"]
        self.assertEqual(said["permissionDecision"], "deny")
        self.assertIn(f"open http://127.0.0.1:{self.port}/ and run it again", said["permissionDecisionReason"])

    def test_with_a_page_open_the_hook_waits_for_a_person(self):
        self.hub.page_seen -= 60
        self.page()
        out = self.hook()
        until(self, lambda: self.gate.pending())
        time.sleep(0.5)
        self.assertEqual(out, {})
        self.gate.decide(self.gate.pending()[0]["id"], "deny", "not now")
        until(self, lambda: out)
        self.assertIn("not now", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_a_page_opened_within_the_grace_is_in_time(self):
        out = self.hook()  # Lunete started a moment ago and no page is back yet
        until(self, lambda: self.gate.pending())
        self.page()
        time.sleep(self.gate.page_grace_s + 0.5)
        self.assertEqual(out, {})
        self.gate.decide(self.gate.pending()[0]["id"], "deny")
        until(self, lambda: out)


if __name__ == "__main__":
    unittest.main()
