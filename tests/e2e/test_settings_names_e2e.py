# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Settings with a screen reader and a keyboard: every control is called by the label beside it, a choice says which
option is chosen, and Tab goes through the controls in the order they are on the page."""
from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from lunete.auth import Owner, issue_pair_code
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

ENABLED = "1" in (os.environ.get("LUNETE_E2E"), os.environ.get("HLIDSKJALV_E2E"))
READY = "() => typeof PREFS !== 'undefined' && !!PREFS && typeof OWNER !== 'undefined' && !!OWNER.key"
SECTIONS = ("appearance", "watching", "pairing", "sync", "team", "computer")
# (role, the label a person sees)
NAMED = {
    "appearance": [("combobox", "Department"), ("radiogroup", "Light and dark"), ("group", "Place"), ("radiogroup", "Density"),
                   ("slider", "Text size"), ("checkbox", "Animations"), ("checkbox", "Higher contrast"), ("slider", "Brightness"),
                   ("group", "Navigation position"), ("radiogroup", "Labels"), ("list", "Views"), ("combobox", "Open on")],
    "watching": [("checkbox", "In-page terminal"), ("checkbox", "Claude Code"), ("checkbox", "Codex"),
                 ("textbox", "Skip folders"), ("checkbox", "Git: this folder only"), ("slider", "Long-context warning")],
}
# Every input, list and choice in the open section that stands beside a label and isn't called by it.
MISNAMED = """() => {
  const text = id => (document.getElementById(id) || {}).textContent || "";
  const nameOf = el => (el.getAttribute("aria-labelledby") || "").split(" ").map(text).join(" ").trim()
    || el.getAttribute("aria-label") || [...(el.labels || [])].map(l => l.textContent).join(" ").trim();
  const bad = [];
  for (const field of document.querySelectorAll(".set-pane .field")) {
    const label = field.querySelector(".field-l b").textContent;
    for (const el of field.querySelectorAll("input, select, textarea, [role=radiogroup]")) {
      if (el.type === "hidden" || el.type === "file") continue;
      const group = el.closest("[aria-labelledby]:not(input, select, textarea)");
      const name = nameOf(el);
      if (name === label || (name && group && nameOf(group) === label)) continue;
      bad.push(`${label}: <${el.tagName.toLowerCase()} ${el.type || ""}> is called "${name}"`);
    }
  }
  return bad;
}"""


class Named:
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
        owner = Owner(home)
        settings = Settings(home / "settings.json")
        settings.update({"setup_done": True})
        httpd = serve(Hub("demo", [], None, {}), home / "sessions", port, owner=owner, settings=settings)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.page = self.browser.new_page(viewport={"width": 1360, "height": 900})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(10000)
        self.page.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
        self.page.goto(f"http://127.0.0.1:{port}/#pair={issue_pair_code(home)}")
        self.page.wait_for_function(READY)

    def open(self, section):
        if self.page.locator(".set-pane").count():  # one Settings window at a time: a second would double every name
            self.page.keyboard.press("Escape")
            self.page.locator(".set-pane").wait_for(state="detached")
        self.page.evaluate(f"openSettings('{section}')")
        self.page.locator(".set-pane .field, .set-pane p").first.wait_for()

    def test_every_control_is_called_by_its_label(self):
        bad = []
        for section in SECTIONS:
            self.open(section)
            bad += self.page.evaluate(MISNAMED)
        self.assertEqual(bad, [])
        for section, controls in NAMED.items():
            self.open(section)
            for role, label in controls:
                with self.subTest(label=label):
                    self.assertEqual(self.page.locator(".set-pane").get_by_role(role, name=label, exact=True).count(), 1)

    def test_a_choice_says_which_option_is_chosen(self):
        self.open("appearance")
        group = self.page.get_by_role("radiogroup", name="Density", exact=True)
        self.assertEqual(group.get_by_role("radio", name="Comfortable", checked=True).count(), 1)
        group.get_by_role("radio", name="Compact").click()
        self.assertEqual(group.get_by_role("radio", name="Compact", checked=True).count(), 1)
        self.assertEqual(group.get_by_role("radio", checked=True).count(), 1)
        chosen = group.get_by_role("radio", name="Compact").evaluate("b => getComputedStyle(b).backgroundColor")
        other = group.get_by_role("radio", name="Spacious").evaluate("b => getComputedStyle(b).backgroundColor")
        self.assertNotEqual(chosen, other)  # it still looks chosen


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 to run the browser tests")
class NamedFirefox(Named, unittest.TestCase):
    engine = "firefox"

    def test_tab_goes_down_the_page(self):
        for section in ("appearance", "watching"):
            self.open(section)
            self.page.evaluate("document.querySelector('.set-nav button[aria-current=true]').focus()")
            seen = []
            for _ in range(80):
                self.page.keyboard.press("Tab")
                at = self.page.evaluate("[...document.querySelectorAll('.set-pane *')].indexOf(document.activeElement)")
                if at < 0 and seen:
                    break
                if at >= 0:
                    seen.append(at)
            self.assertGreater(len(seen), 8, section)
            self.assertEqual(seen, sorted(seen), section)


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 to run the browser tests")
class NamedWebKit(Named, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
