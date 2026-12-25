# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, server: the page's event stream in real browsers, when it drops and when many tabs are open."""

import os
import socket
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

ENABLED = "1" in (os.environ.get("LUNETE_E2E"), os.environ.get("HLIDSKJALV_E2E"))
MODE = "want => document.getElementById('mode')?.textContent === want"
# Keeps every toast (they vanish after a few seconds) and every system notification the page asks for.
RECORD = """localStorage.setItem('lunete.tour', JSON.stringify({done: true}));
window.__toasts = []; window.__notes = [];
window.Notification = class { static permission = 'granted'; constructor(title, o) { window.__notes.push(o.body); } };
new MutationObserver(list => { for (const m of list) for (const n of m.addedNodes)
  if (n.classList?.contains('toast')) window.__toasts.push(n.textContent); }).observe(document, {childList: true, subtree: true});"""
TOASTED = "title => window.__toasts.some(t => t.endsWith(title))"
NOTED = "title => window.__notes.includes(title)"


class Stream:
    """One in-process server per test, so the test can cut its connections."""
    engine = ""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, cls.engine).launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        port = free_port()
        self.hub = Hub("demo", [], None, {})
        settings = Settings(Path(tmp.name) / "settings.json")
        settings.update({"alerts": {"notify": True}})
        httpd = serve(self.hub, Path(tmp.name), port, settings=settings)
        self.connections, self.unreachable = [], False
        accept = httpd.get_request

        def get_request():
            request = accept()
            self.connections.append(request[0])
            if self.unreachable:
                self.drop()
            return request
        httpd.get_request = get_request
        self.streams = []  # one entry per /api/events request: the id it asked to resume after
        handler = httpd.RequestHandlerClass
        serve_stream = handler._stream

        def stream(request, last):
            self.streams.append(last)
            serve_stream(request, last)
        handler._stream = stream
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{port}/"
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.context.add_init_script(RECORD)

    def open(self):
        page = self.context.new_page()
        page.goto(self.url, timeout=10000)
        page.wait_for_function(MODE, arg="Live", timeout=10000)
        for _ in range(100):  # Live comes from the state read; the stream is asked for a moment later
            if self.streams:
                break
            page.wait_for_timeout(50)
        self.has_settings(page)
        return page

    def has_settings(self, page):
        # The page reads its settings after it says Live, and they replace what it held: a switch set by the test
        # before that answer came was lost, and no notification followed. So the server holds it, and we wait for it.
        page.wait_for_function("() => PREFS.alerts.notify", timeout=10000)

    def alert_reaches(self, pages, title, within=5000):
        self.hub.publish({"type": "alert", "severity": "high", "source": "persistence", "title": title, "detail": "made up"})
        for page in pages:
            self.hears(page, title, within)

    def hears(self, page, title, within=5000):
        page.wait_for_function(TOASTED, arg=title, timeout=within)
        page.wait_for_function(NOTED, arg=title, timeout=within)
        self.assertEqual(page.evaluate("t => window.__notes.filter(n => n === t).length", title), 1, "said once")
        self.assertEqual(page.locator("#mode").text_content(), "Live")

    def drop(self):
        for sock in self.connections:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # already closed

    def test_a_stream_that_reconnects_reads_live_again_without_waiting_for_an_event(self):
        page = self.open()
        self.drop()
        page.wait_for_function(MODE, arg="Reconnecting", timeout=5000)
        page.wait_for_function(MODE, arg="Live", timeout=15000)

    def test_a_connection_lost_for_half_a_minute_is_said_in_words_until_it_is_back(self):
        page = self.open()
        title, away = "document.querySelector('#world-title').textContent", "document.querySelector('#away')?.textContent"
        self.unreachable = True
        self.drop()
        page.wait_for_function(MODE, arg="Reconnecting", timeout=5000)
        page.wait_for_timeout(5000)
        self.assertEqual(page.evaluate(title), "Your project, live")  # a short break says nothing more than the pill
        page.wait_for_function(f"() => {title} === 'Your project, not connected'", timeout=35000)
        self.assertEqual(page.evaluate(away), "Lunete isn't answering on this computer. This page keeps trying. What you see here may be old.")
        self.unreachable = False
        page.wait_for_function(MODE, arg="Live", timeout=40000)
        self.assertEqual(page.evaluate(title), "Your project, live")
        self.assertIsNone(page.evaluate(away))

    def test_a_seventh_tab_still_loads(self):
        pages = [self.open() for _ in range(7)]
        self.alert_reaches(pages, "seven tabs")
        self.assertEqual(len(self.streams), 1, "the tabs share one stream")

    def test_closing_the_tab_that_holds_the_stream_leaves_the_others_live(self):
        first, second, third = (self.open() for _ in range(3))
        self.alert_reaches([first, second, third], "before closing")
        first.close()
        self.alert_reaches([second, third], "after closing")
        self.alert_reaches([second, third, self.open()], "with a new tab")
        self.assertEqual(len(self.streams), 2, "one tab took the stream over")

    def test_another_tab_takes_the_stream_over_from_one_put_to_sleep(self):
        first, second, third = (self.open() for _ in range(3))
        self.alert_reaches([first, second, third], "before sleeping")
        # asleep: the first tab's script thread is held for 16 s, so it can neither read nor pass anything on
        first.evaluate("setTimeout(() => { const end = Date.now() + 16000; while (Date.now() < end) {} window.__woke = true; }, 0)")
        second.wait_for_timeout(200)
        self.alert_reaches([second, third], "while the first tab slept", within=12000)
        self.assertEqual(len(self.streams), 2)
        first.wait_for_function("() => window.__woke === true", timeout=20000)
        self.hears(first, "while the first tab slept")
        self.alert_reaches([first, second, third], "after waking")
        self.assertEqual(len(self.streams), 2, "the woken tab follows and opens nothing")

    def test_a_tab_put_away_for_the_back_button_comes_back_with_what_it_missed(self):
        first, second = self.open(), self.open()
        first.evaluate("dispatchEvent(new PageTransitionEvent('pagehide', {persisted: true}))")
        self.alert_reaches([second], "while put away")
        self.assertEqual(first.evaluate("window.__notes"), [], "a tab put away is sent nothing")
        first.evaluate("dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
        self.hears(first, "while put away")

    def test_a_tab_opening_as_an_event_happens_still_gets_it(self):
        first = self.open()
        late = self.context.new_page()
        published = []

        def meanwhile(route):  # the second tab is handed a state that is one event old by the time it follows the stream
            answer = route.fetch()
            if not published:
                published.append(True)
                self.hub.publish({"type": "alert", "severity": "high", "source": "persistence",
                                  "title": "while the second tab loaded", "detail": "made up"})
            route.fulfill(response=answer)
        late.route("**/api/state", meanwhile)
        late.goto(self.url, timeout=10000)
        self.hears(first, "while the second tab loaded")
        late.wait_for_function(TOASTED, arg="while the second tab loaded", timeout=10000)

    def test_every_tab_reads_reconnecting_then_live(self):
        pages = [self.open(), self.open()]
        self.drop()
        for page in pages:
            page.wait_for_function(MODE, arg="Live", timeout=10000)
        self.alert_reaches(pages, "after the drop")

    def test_every_tab_starts_over_after_lunete_restarts(self):
        pages = [self.open(), self.open()]
        for page in pages:
            page.evaluate("window.__before = true")
        self.hub.boot = self.hub.snapshot["boot"] = self.hub.boot + 1  # what another process would say
        self.drop()
        for page in pages:
            page.wait_for_function("() => window.__before === undefined", timeout=15000)
            page.wait_for_function(MODE, arg="Live", timeout=10000)
            self.has_settings(page)
        self.alert_reaches(pages, "after the restart")

    def each_tab_on_its_own(self, script):
        self.context.add_init_script(script)
        pages = [self.open(), self.open()]
        self.alert_reaches(pages, "each on its own")
        self.assertEqual(len(self.streams), 2)

    def test_a_browser_without_locks_gives_each_tab_its_own_stream(self):
        self.each_tab_on_its_own("Object.defineProperty(Navigator.prototype, 'locks', {value: undefined})")

    def test_a_browser_without_broadcast_channels_gives_each_tab_its_own_stream(self):
        self.each_tab_on_its_own("delete window.BroadcastChannel")

    def test_a_refused_lock_falls_back_to_a_stream_per_tab(self):
        self.each_tab_on_its_own("navigator.locks.request = () => Promise.reject(new DOMException('no', 'SecurityError'))")


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs playwright with its browsers)")
class FirefoxTest(Stream, unittest.TestCase):
    engine = "firefox"


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs playwright with its browsers)")
class WebKitTest(Stream, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
