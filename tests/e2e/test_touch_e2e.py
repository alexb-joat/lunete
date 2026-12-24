# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: explanations on a touch screen, at phone width.

A tap sends pointer events, then the browser's stand-in mouse events and a click, and every engine differs:
Chromium sends a second mouseover after the click, WebKit reports the click as a mouse click and sends no click
at all on a plain element. These tests tap the way a finger does and check what a person sees: the first tap
explains, the second closes the explanation or opens the details.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_touch_e2e -v
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_start_e2e import harness

PHONE = {"width": 390, "height": 844}
TIP_ON = "document.querySelector('#tip').classList.contains('on')"


class Touch:
    """Tap an entry, a changed file and a plain explanation, once and twice."""

    def tip_text(self) -> str:
        return self.page.locator("#tip").inner_text()

    def a_changed_file(self, name: str):
        (self.project / name).write_text("print('hi')\n")
        self.page.wait_for_function("n => [...document.querySelectorAll('#world-slot .cfile .nm b')].some(b => b.textContent === n)",
                                    arg=name, timeout=15000)
        row = self.page.locator("#world-slot .cfile", has_text=name)
        # A finger taps what is on screen. Playwright's own scroll before a tap can reach the page after the tap
        # (seen in Firefox), and any scroll closes an explanation, so scroll first and let that event land.
        row.scroll_into_view_if_needed()
        self.page.wait_for_timeout(200)
        return row

    def test_a_first_tap_on_a_changed_file_explains_and_a_second_opens_its_details(self):
        row = self.a_changed_file(f"tap_{self.engine}.py")
        row.tap()
        self.page.wait_for_function(f"() => {TIP_ON}", timeout=5000)
        self.assertIn("Tap again for every detail.", self.tip_text())
        self.assertEqual(self.page.evaluate("currentTab"), "live", "the first tap must not leave the page")
        row.tap()
        self.page.wait_for_function("() => currentTab === 'details'", timeout=5000)
        self.assertFalse(self.page.evaluate(TIP_ON))

    def test_a_tap_on_a_plain_explanation_shows_it_and_a_second_tap_closes_it(self):
        logo = self.page.locator(".logo[data-tip]")
        logo.tap()
        self.page.wait_for_function(f"() => {TIP_ON}", timeout=5000)
        self.assertIn("Lunete", self.tip_text())
        self.page.wait_for_timeout(400)  # Chromium-style late stand-in events would close it here
        self.assertTrue(self.page.evaluate(TIP_ON), "the explanation closed by itself after the tap")
        logo.tap()
        self.page.wait_for_function(f"() => !{TIP_ON}", timeout=5000)

    def test_a_tap_elsewhere_closes_an_explanation(self):
        self.page.locator(".logo[data-tip]").tap()
        self.page.wait_for_function(f"() => {TIP_ON}", timeout=5000)
        self.page.locator("#world-title").tap()
        self.page.wait_for_function(f"() => !{TIP_ON}", timeout=5000)


class Mouse:
    """A mouse still gets the explanation on hover and the details on the first click."""

    def test_hover_explains_and_one_click_opens_the_details(self):
        row = Touch.a_changed_file(self, f"hover_{self.engine}.py")
        row.hover()
        self.page.wait_for_function(f"() => {TIP_ON}", timeout=5000)
        self.assertIn("Click for every detail.", self.page.locator("#tip").inner_text())
        self.page.click("#more-btn")
        self.assertIn("Hover over anything", self.page.locator("#world-sub").inner_text())
        row.click()
        self.page.wait_for_function("() => currentTab === 'details'", timeout=5000)


class PhoneWording:
    """A phone (no hover) reads "tap", never "hover over"."""

    def test_the_page_says_tap_on_a_phone(self):
        pg = self.page
        self.assertTrue(pg.evaluate("matchMedia('(hover: none)').matches"))
        pg.click("#more-btn")  # the explanations are behind "Sources, models and counts"
        for sel in ("#world-sub", "#hint"):
            text = pg.locator(sel).inner_text()
            self.assertIn("Tap", text, sel)
            self.assertNotIn("Hover", text, sel)


@harness
class FirefoxTouchTest(Touch, Dashboard, unittest.TestCase):
    engine = "firefox"
    page_options = {"viewport": PHONE, "has_touch": True}  # Firefox has no is_mobile


@harness
class WebKitTouchTest(Touch, PhoneWording, Dashboard, unittest.TestCase):
    engine = "webkit"
    page_options = {"viewport": PHONE, "has_touch": True, "is_mobile": True}


@harness
class FirefoxMouseTest(Mouse, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitMouseTest(Mouse, Dashboard, unittest.TestCase):
    engine = "webkit"
