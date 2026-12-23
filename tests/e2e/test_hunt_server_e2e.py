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
from tests.test_lunete import free_port

ENABLED = "1" in (os.environ.get("LUNETE_E2E"), os.environ.get("HLIDSKJALV_E2E"))
MODE = "want => document.getElementById('mode')?.textContent === want"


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
        httpd = serve(self.hub, Path(tmp.name), port)
        self.connections = []
        accept = httpd.get_request

        def get_request():
            request = accept()
            self.connections.append(request[0])
            return request
        httpd.get_request = get_request
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{port}/"
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.context.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")

    def open(self):
        page = self.context.new_page()
        page.goto(self.url, timeout=10000)
        page.wait_for_function(MODE, arg="Live", timeout=10000)
        return page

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

    @unittest.expectedFailure  # open: a browser allows 6 connections to one host and each tab holds one for its stream
    def test_a_seventh_tab_still_loads(self):
        for _ in range(7):
            self.open()


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs playwright with its browsers)")
class FirefoxTest(Stream, unittest.TestCase):
    engine = "firefox"


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs playwright with its browsers)")
class WebKitTest(Stream, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
