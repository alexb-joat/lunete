# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the single-character keys (1-9, ?, / on the whole page, A and D on a focused card) and their switch, in real Firefox and WebKit
(WCAG 2.1.4 Character Key Shortcuts).

    LUNETE_E2E=1 python -m unittest tests.e2e.test_keys_e2e -v
"""

from __future__ import annotations

import json
import time
import unittest

from tests.e2e.test_e2e import Dashboard

VIEW = "localStorage.getItem('lunete.tab')"
SEARCH = 'input[aria-label="Search alerts"]'
# A stand-in card: A and D are read from whichever .gate-card holds the focus, so no waiting command is needed.
CARD = """() => { window.answered = []; window.gateKey = (c, k) => answered.push(k);
  const el = document.createElement('article'); el.className = 'gate-card'; el.dataset.id = 'x'; el.tabIndex = 0;
  document.body.append(el); el.focus(); }"""


class KeysCases(Dashboard):
    def setUp(self):
        super().setUp()
        self.page.set_default_timeout(5000)

    def view(self) -> str:
        return self.page.evaluate(VIEW)

    def open_view(self, view: str) -> None:
        self.page.evaluate("v => { showTab(v); document.activeElement.blur(); }", view)

    def help_open(self) -> bool:
        return self.page.locator(".modal-back").count() > 0

    def assert_keys_off(self) -> None:
        self.open_view("live")
        for key in "123456789?/":
            self.page.keyboard.press(key)
        self.assertEqual(self.view(), '"live"')
        self.assertFalse(self.help_open())

    def assert_card_keys(self) -> None:
        self.page.evaluate(CARD)
        self.page.keyboard.press("a")
        self.page.keyboard.press("d")
        self.assertEqual(self.page.evaluate("answered"), ["allow", "deny"])

    def button_key_shown(self) -> bool:
        """Whether the letter on a card's button shows, on a stand-in for that button."""
        return self.page.evaluate("""() => { const card = document.createElement('article'), key = document.createElement('kbd');
          card.className = 'gate-card'; key.textContent = 'A'; card.append(key); document.body.append(card);
          const shown = key.offsetWidth > 0; card.remove(); return shown; }""")

    def tour_on_cards(self) -> str:
        return self.page.evaluate("(({ text }) => typeof text === 'function' ? text() : text)(TOUR.find(s => s.title === 'Waiting on you'))")

    def overlay(self) -> str:
        self.page.evaluate("showShortcuts()")
        text = self.page.locator(".modal-back").inner_text()
        self.page.keyboard.press("Escape")
        return text

    def help_menu(self) -> str:
        self.page.click("#open-help")
        text = self.page.locator(".help-menu").inner_text()
        self.page.keyboard.press("Escape")
        return text


# Dashboard is a mixin that carries its own tests; here only its server, browser and pairing are wanted.
for _name in [n for n in dir(Dashboard) if n.startswith("test_")]:
    setattr(KeysCases, _name, None)


class OnCases(KeysCases):
    def test_on_every_key_acts(self):
        views = self.page.evaluate("visibleViews()")
        for i, name in enumerate(views[:9]):
            self.open_view("live" if name != "live" else "replay")
            self.page.keyboard.press(str(i + 1))
            self.assertEqual(self.view(), json.dumps(name))
        self.open_view("live")
        self.page.keyboard.press("?")
        self.assertTrue(self.help_open())
        self.page.keyboard.press("Escape")
        self.page.keyboard.press("/")
        self.page.wait_for_function("s => document.activeElement.matches(s)", arg=SEARCH)
        self.assert_card_keys()
        self.assertTrue(self.button_key_shown())
        self.assertIn("press A or D", self.tour_on_cards())
        self.assertIn("1 – 9", self.overlay())
        self.assertIn("Or press ?", self.help_menu())

    def assert_open_tab_learns(self, one_browser: bool) -> None:
        """A second tab opened before the switch was turned off: in the same browser, or in another one (or the app's window)."""
        tabs = self.page.context.browser.new_context()
        self.addCleanup(tabs.close)
        tabs.set_default_timeout(5000)
        tabs.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
        first = self.page
        if one_browser:
            first = tabs.new_page()
            first.goto(self.url)
            first.wait_for_function("() => PREFS.setup_done", timeout=15000)
        other = tabs.new_page()
        other.goto(self.url)
        other.wait_for_function("() => PREFS.setup_done && localStorage.getItem('lunete.tab') !== null", timeout=15000)
        mine, self.page = self.page, first
        self.pair()
        first.evaluate("savePrefs({layout: {single_keys: false}})")
        try:
            if not one_browser:
                other.evaluate("dispatchEvent(new Event('focus'))")  # the person comes back to this window
            other.wait_for_function("() => PREFS.layout.single_keys === false")
            self.page = other
            self.assert_keys_off()
        finally:
            first.evaluate("savePrefs({layout: {single_keys: true}})")
            self.page = mine

    def test_a_tab_already_open_in_this_browser_learns_the_switch(self):
        self.assert_open_tab_learns(one_browser=True)

    def test_a_window_of_another_browser_learns_the_switch_when_focused(self):
        self.assert_open_tab_learns(one_browser=False)

    def test_typing_in_a_field_triggers_none(self):
        self.open_view("alerts")
        self.page.locator(".all-alerts > summary").click()  # the list starts folded
        self.page.click(SEARCH)
        self.page.keyboard.type("12?/ad")
        self.assertEqual(self.page.input_value(SEARCH), "12?/ad")
        self.assertEqual(self.view(), '"alerts"')
        self.assertFalse(self.help_open())

    def test_the_switch_in_settings_turns_them_off_and_is_saved(self):
        self.pair()
        self.page.evaluate("openSettings('appearance')")
        box = self.page.get_by_role("checkbox", name="Single-key shortcuts")
        self.assertTrue(box.is_checked())
        box.uncheck()
        self.page.wait_for_function("() => PREFS.layout.single_keys === false")
        path, deadline = self.data / "settings.json", time.time() + 5  # the panel saves a moment after the click
        while json.loads(path.read_text()).get("layout", {}).get("single_keys") is not False:
            self.assertLess(time.time(), deadline, "the switch was not saved")
            time.sleep(0.1)
        self.page.keyboard.press("Escape")
        self.assert_keys_off()
        self.page.evaluate("savePrefs({layout: {single_keys: true}})")


class OffCases(KeysCases):
    settings_file = {"version": 2, "setup_done": True, "layout": {"single_keys": False}}

    def test_off_none_of_the_page_wide_keys_acts(self):
        self.assert_keys_off()

    def test_off_a_and_d_answer_no_card(self):
        self.page.evaluate(CARD)
        for key in ("a", "d", "A", "D"):
            self.page.keyboard.press(key)
        self.assertEqual(self.page.evaluate("answered"), [])
        self.assertTrue(self.page.evaluate("document.activeElement.matches('.gate-card')"))  # so it was the switch, not the focus

    def test_off_nothing_advertises_them(self):
        text = self.overlay()
        for key in ("1 – 9", "Search the alerts", "Show these shortcuts", "Allow the command", "Deny the command"):
            self.assertNotIn(key, text)
        self.assertIn("are off", text)
        self.assertIn("A and D", text)
        self.assertFalse(self.button_key_shown())
        self.assertNotIn("A or D", self.tour_on_cards())
        self.assertNotIn("Or press ?", self.help_menu())
        self.assertNotIn("number keys", self.page.evaluate("TOUR[0].text()"))


class FirefoxKeysOnTest(OnCases, unittest.TestCase):
    engine = "firefox"


class WebKitKeysOnTest(OnCases, unittest.TestCase):
    engine = "webkit"


class FirefoxKeysOffTest(OffCases, unittest.TestCase):
    engine = "firefox"


class WebKitKeysOffTest(OffCases, unittest.TestCase):
    engine = "webkit"
