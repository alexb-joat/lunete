# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Switching two-factor on, in real browsers: the recovery codes are shown once, so nothing a hurried hand does may close them.

Off by default, like test_e2e.py:

    LUNETE_E2E=1 python -m unittest tests.e2e.test_two_factor_e2e -v
"""

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lunete.auth import RECOVERY_CODES, TOTP_STEP_S, Owner, issue_pair_code, totp_code
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

ENABLED = "1" in (os.environ.get("LUNETE_E2E"), os.environ.get("HLIDSKJALV_E2E"))
CODES = "() => [...document.querySelectorAll('.modal .codes span')].map(s => s.textContent)"
READY = "() => OWNER.paired && PREFS.setup_done && document.getElementById('mode')?.textContent === 'Live'"


class SwitchingOn:
    engine = ""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = getattr(cls.pw, cls.engine).launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home, port = Path(tmp.name), free_port()
        self.owner = Owner(home)
        self.owner.set_password("made up for this test")  # the page offers two-factor once there is a password
        settings = Settings(home / "settings.json")
        settings.update({"setup_done": True})  # the first-visit window has had its turn
        httpd = serve(Hub("demo", [], None, {}), home / "sessions", port, owner=self.owner, settings=settings)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.page = self.browser.new_page(viewport={"width": 1360, "height": 900})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(10000)
        self.page.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
        self.page.goto(f"http://127.0.0.1:{port}/#pair={issue_pair_code(home)}")
        self.page.wait_for_function(READY)
        self.confirms = []
        self.page.on("request", lambda r: r.url.endswith("/api/2fa/confirm") and self.confirms.append(r.url))
        self.set_up()

    def set_up(self):
        self.page.evaluate("openSettings('pairing')")
        self.page.get_by_role("button", name="Set up…", exact=True).click()
        self.page.wait_for_selector(".modal .qr svg")

    def start_again(self):
        self.owner.totp_disable()
        self.confirms.clear()
        self.page.reload()
        self.page.wait_for_function(READY)
        self.set_up()

    def enter_the_right_code(self):
        secret = self.page.locator(".modal .cmd").last.text_content()
        self.page.locator(".modal input.otp").last.fill(totp_code(secret, int(time.time() // TOTP_STEP_S)))

    def codes_stay(self):
        self.page.wait_for_timeout(700)  # what a second press does has happened by now
        self.assertEqual(len(self.page.evaluate(CODES)), RECOVERY_CODES, "the recovery codes are not on the screen")
        self.assertTrue(self.owner.totp_enabled())
        self.assertEqual(len(self.confirms), 1, "a second press asks nothing")

    def double_click(self, gap_ms):
        self.enter_the_right_code()
        box = self.page.get_by_role("button", name="Confirm", exact=True).bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(gap_ms)
        self.page.mouse.click(x, y)

    def test_enter_twice_keeps_the_recovery_codes(self):
        for gap_ms in (0, 300):
            with self.subTest(gap_ms=gap_ms):
                self.enter_the_right_code()
                self.page.locator(".modal input.otp").last.press("Enter")
                self.page.wait_for_timeout(gap_ms)
                self.page.keyboard.press("Enter")
                self.codes_stay()
                self.start_again()

    def test_a_quick_double_click_keeps_the_recovery_codes(self):
        self.double_click(0)
        self.codes_stay()

    def test_a_slow_double_click_keeps_the_recovery_codes(self):
        """The codes have replaced the form by the second click, and the window is smaller: the click lands beside it."""
        self.double_click(300)
        self.codes_stay()

    def test_done_closes_the_codes_and_a_wrong_code_can_be_followed_by_a_right_one(self):
        self.page.locator(".modal input.otp").last.fill("000")
        self.page.keyboard.press("Enter")
        self.page.wait_for_function("() => [...document.querySelectorAll('.toast')].some(t => t.textContent.includes(\"didn't match\"))")
        self.confirms.clear()
        self.enter_the_right_code()
        self.page.get_by_role("button", name="Confirm", exact=True).click()
        self.codes_stay()
        self.page.get_by_role("button", name="Done", exact=True).click()
        self.page.wait_for_function("() => !document.querySelector('.modal .codes')")


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs Playwright, Firefox and WebKit)")
class FirefoxTwoFactorTest(SwitchingOn, unittest.TestCase):
    engine = "firefox"


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (needs Playwright, Firefox and WebKit)")
class WebKitTwoFactorTest(SwitchingOn, unittest.TestCase):
    engine = "webkit"
