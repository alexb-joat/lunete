# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the page shows what is true and leaves alone what the reader opened, in real Firefox and WebKit.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_hunt_page_e2e -v

Every name, path and command here is made up.
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_gate_e2e import FakeHook, GateHarness
from tests.e2e.test_start_e2e import harness

NEW, OLD = "\u05d7\u05d3\u05e9", "\u05d9\u05e9\u05df"  # "new" and "old" in Hebrew, which is read right to left
# The words found in an element's text, sorted by where they are on the screen.
ON_SCREEN = """([el, words]) => words.map(w => {
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) {
    const at = n.data.indexOf(w); if (at < 0) continue;
    const r = document.createRange(); r.setStart(n, at); r.setEnd(n, at + w.length);
    const box = r.getClientRects()[0]; return [box.top, box.left, w];
  }
  return null;
}).sort((a, b) => Math.abs(a[0] - b[0]) > 4 ? a[0] - b[0] : a[1] - b[1]).map(x => x[2])"""


class CommandOrder:
    """A command with right-to-left names reads in the order the shell takes its words."""

    def order(self, selector: str, words: list) -> list:
        return self.page.evaluate(ON_SCREEN, [self.page.query_selector(selector), words])

    def test_the_card_keeps_source_before_destination(self):
        self.open_review()
        FakeHook(self, command=f"mv -f {NEW} {OLD} && sudo true", session="rtl-words")
        self.wait_cards(1)
        self.assertEqual(self.order(".gate-card .cmd", [NEW, OLD, "sudo"]), [NEW, OLD, "sudo"])

    def test_the_card_keeps_the_parts_of_a_path_and_of_a_quoted_text_in_order(self):
        self.open_review()
        FakeHook(self, command=f"rm -rf {NEW}/{OLD} \"{OLD} {NEW}\"", session="rtl-path")
        self.wait_cards(1)
        self.assertEqual(self.order(".gate-card .tok.path", [NEW, OLD]), [NEW, OLD])
        self.assertEqual(self.order(".gate-card .tok.str", [NEW, OLD]), [OLD, NEW])

    def test_the_line_below_the_card_keeps_the_order(self):
        self.open_review()
        FakeHook(self, command="rm -rf build", session="rtl-queue")
        self.wait_cards(1)
        FakeHook(self, command=f"mv -f {NEW} {OLD}; rm -rf build", session="rtl-queue")
        self.page.wait_for_selector(".gate-queued code")
        self.assertEqual(self.order(".gate-queued code", [NEW, OLD]), [NEW, OLD])


@harness
class FirefoxCommandOrderTest(CommandOrder, GateHarness, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitCommandOrderTest(CommandOrder, GateHarness, unittest.TestCase):
    engine = "webkit"


class Away:
    """Lunete is not answering as the page loads: the page says so and keeps trying, and shows no example."""

    def test_on_this_computer_it_waits_for_lunete_and_never_shows_the_example(self):
        pg = self.page
        pg.route("**/api/**", lambda route: route.abort())
        self.expected_errors += ["Failed to load resource", "access control checks", "NetworkError", "Cross-Origin Request Blocked"]
        pg.reload()
        pg.wait_for_timeout(33000)
        self.assertEqual(pg.locator("#mode").text_content(), "Connecting")
        self.assertNotIn("(example)", pg.inner_text("body"))
        self.assertIn("Lunete isn't answering", pg.inner_text("#away"))
        pg.unroute("**/api/**")
        pg.wait_for_function("() => document.querySelector('#mode').textContent === 'Live'", timeout=20000)
        self.assertEqual(pg.locator("#away").count(), 0)


@harness
class FirefoxAwayTest(Away, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitAwayTest(Away, Dashboard, unittest.TestCase):
    engine = "webkit"
