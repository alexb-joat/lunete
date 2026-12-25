# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the tab bar's names and what a start leaves on it.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_start_e2e -v
"""

from __future__ import annotations

import time
import unittest

from tests.e2e.test_e2e import Dashboard

# The bar of a fresh Lunete, as people read it.
BAR = ["Activity", "Replay", "Details", "Terminal", "Review", "Nodes", "Log", "Dashboard"]
# settings.json as Lunete 0.5 wrote it: Live (still "live" inside) opens first, Alerts is hidden, Learn and Study are on the bar.
OLD_LAYOUT = {"nav_position": "top", "nav_labels": False, "views": ["live", "replay", "learn", "study", "details", "terminal", "alerts", "nodes"],
              "hidden": ["alerts"], "default_view": "live"}


def harness(cls):
    """Dashboard's Lunete, browser and helpers for `cls`, without Dashboard's own tests (they run in test_e2e.py)."""
    for name, value in vars(Dashboard).items():
        if name.startswith("test_") and getattr(cls, name) is value:
            setattr(cls, name, None)  # not callable, so unittest leaves it out
    return cls


TABS = "[...document.querySelectorAll('#nav [role=\"tab\"]')].map(t => t.getAttribute('aria-label'))"
SELECTED = "document.querySelector('#nav [aria-selected=\"true\"]').getAttribute('aria-label')"


class TabNames:
    """The names on the bar and the addresses that open them."""

    def test_the_bar_reads_its_names_in_order(self):
        self.assertEqual(self.page.evaluate(TABS), BAR)
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('#nav [role=\"tab\"] .lbl')].map(l => l.textContent)"), BAR)

    def test_old_addresses_open_activity_and_review_and_are_rewritten(self):
        pg = self.page
        for old, new, label in (("#alerts", "#review", "Review"), ("#live", "#activity", "Activity"), ("#review", "#review", "Review")):
            pg.goto(self.url + old)
            pg.reload()
            pg.wait_for_function(f"() => {SELECTED} === '{label}'", timeout=15000)
            self.assertEqual(pg.evaluate("location.hash"), new, old)


class OldSettings:
    """A settings file written before the rename still opens as it was saved."""
    settings_file = {"version": 1, "setup_done": True, "layout": OLD_LAYOUT}

    def test_a_saved_live_and_hidden_alerts_open_on_activity_with_review_hidden(self):
        pg = self.page
        pg.wait_for_function(f"() => {SELECTED} === 'Activity'", timeout=15000)
        self.assertNotIn("Review", pg.evaluate(TABS))
        self.assertEqual(pg.evaluate(TABS), [v for v in BAR if v != "Review"])


class TabDuringStart:
    """A tab somebody opens while Lunete is still starting stays open. The page read its settings and alerts first, and
    then went to the view it starts on, whatever had been opened meanwhile (25 Dec 2026, on a busy laptop)."""
    settings_file = {"version": 1, "setup_done": True, "layout": {"default_view": "log"}}

    def start_slowly(self, address: str, open_tab) -> str:
        """Load the page with the answer about alerts held back, call `open_tab`, let the start finish; the tab that is open then."""
        pg, held = self.page, []
        pg.goto(self.url + "static/nodes.js")  # away from the page setUp opened, so that none of its requests is the one held
        pg.route("**/api/alerts", held.append)
        pg.goto(self.url + address)
        pg.wait_for_selector("#nav [role=tab]")
        deadline = time.time() + 15
        while not held:
            self.assertLess(time.time(), deadline, "the page never asked for its alerts")
            pg.wait_for_timeout(50)
        open_tab()
        with pg.expect_response("**/api/alerts"):
            for route in list(held):
                route.continue_()
        pg.wait_for_timeout(500)  # the page reads the answer and finishes its start
        pg.unroute("**/api/alerts")
        return pg.evaluate(SELECTED)

    def test_the_tab_opened_during_the_start_stays_open(self):
        pg = self.page

        def click(name):
            return lambda: pg.click(f'#nav [role="tab"][aria-label="{name}"]')
        for address, name, how in (("", "Details", click("Details")), ("", "Activity", click("Activity")), ("#nodes", "Details", click("Details")),
                                   ("", "Nodes", lambda: pg.evaluate("location.hash = '#nodes'"))):
            with self.subTest(address=address, opened=name):
                self.assertEqual(self.start_slowly(address, how), name)

    def test_with_nothing_opened_the_page_starts_where_it_should(self):
        for address, name in (("", "Log"), ("#nodes", "Nodes")):
            with self.subTest(address=address):
                self.assertEqual(self.start_slowly(address, lambda: None), name)


@harness
class FirefoxTabNamesTest(TabNames, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitTabNamesTest(TabNames, Dashboard, unittest.TestCase):
    engine = "webkit"


@harness
class FirefoxOldSettingsTest(OldSettings, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitOldSettingsTest(OldSettings, Dashboard, unittest.TestCase):
    engine = "webkit"


@harness
class FirefoxTabDuringStartTest(TabDuringStart, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitTabDuringStartTest(TabDuringStart, Dashboard, unittest.TestCase):
    engine = "webkit"
