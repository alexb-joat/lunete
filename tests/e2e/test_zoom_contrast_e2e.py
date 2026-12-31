# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the header at 400% zoom, the chosen view and option in forced colours, and the view bar's roles,
in real Firefox and WebKit (WCAG 2.4.11 Focus Not Obscured, 1.3.1 Info and Relationships).

    LUNETE_E2E=1 python -m unittest tests.e2e.test_zoom_contrast_e2e -v
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard

# Buttons under the page's own content, so there is something to walk back through under the header.
FILL = """() => { for (let i = 0; i < 30; i++) { const b = document.createElement('button'); b.textContent = 'row ' + i;
  b.style.display = 'block'; b.className = 'filler'; document.querySelector('.wrap').append(b); }
  scrollTo(0, document.body.scrollHeight); document.querySelector('.wrap > .filler:last-child').focus(); }"""
# True when the focused row lies completely under the header.
HIDDEN = """() => { const f = document.activeElement.getBoundingClientRect(), h = document.querySelector('.hud').getBoundingClientRect();
  return f.top >= h.top && f.bottom <= h.bottom; }"""
MARK = "e => getComputedStyle(e, '::after').borderTopStyle + ' ' + getComputedStyle(e, '::after').borderTopWidth"


class ZoomCases(Dashboard):
    def test_at_400_percent_the_header_never_hides_the_focused_row(self):
        self.page.set_viewport_size({"width": 320, "height": 256})
        self.page.evaluate(FILL)
        hidden = []
        for _ in range(29):
            self.page.keyboard.press("Shift+Tab")
            if self.page.evaluate(HIDDEN):
                hidden.append(self.page.evaluate("document.activeElement.textContent"))
        self.assertEqual(hidden, [])

    def test_a_tall_window_keeps_the_header_in_view(self):
        self.assertEqual(self.page.evaluate("getComputedStyle(document.querySelector('.hud')).position"), "sticky")

    def test_forced_colours_mark_the_chosen_view_and_option(self):
        self.page.emulate_media(forced_colors="active")
        if not self.page.evaluate("matchMedia('(forced-colors: active)').matches"):
            self.skipTest("this engine has no forced-colours mode")
        self.assertEqual(self.page.locator('#nav [aria-selected="true"]').evaluate(MARK), "solid 3px")
        self.assertNotEqual(self.page.locator('#nav [role="tab"][aria-selected="false"]').first.evaluate(MARK), "solid 3px")
        self.page.evaluate("openSettings()")
        chosen = self.page.locator('.seg button[aria-pressed="true"]').first
        self.assertEqual(chosen.evaluate(MARK), "solid 3px")
        self.assertNotEqual(self.page.locator('.seg button[aria-pressed="false"]').first.evaluate(MARK), "solid 3px")

    def test_the_tablist_holds_the_views_and_nothing_else(self):
        inside = self.page.evaluate("[...document.querySelectorAll('[role=tablist][aria-label=Views] button')].map(b => b.getAttribute('role'))")
        self.assertEqual(inside, ["tab"] * len(self.page.evaluate("visibleViews()")))
        self.assertEqual(self.page.get_by_role("tablist", name="Views").get_by_role("tab").count(), len(inside))
        # The wrapper takes no part in the layout: the views keep the bar's own gap between them.
        self.assertEqual(self.page.evaluate("""() => { const [a, b] = document.querySelectorAll('#nav [role=tab]');
          return Math.round(b.getBoundingClientRect().left - a.getBoundingClientRect().right); }"""), 4)
        # The arrows still move between the views.
        self.page.locator('#nav [aria-selected="true"]').focus()
        first = self.page.evaluate("document.activeElement.id")
        self.page.keyboard.press("ArrowRight")
        self.assertNotEqual(self.page.evaluate("document.activeElement.id"), first)


# Dashboard is a mixin that carries its own tests; here only its server, browser and pairing are wanted.
for _name in [n for n in dir(Dashboard) if n.startswith("test_")]:
    setattr(ZoomCases, _name, None)


class FirefoxZoomTest(ZoomCases, unittest.TestCase):
    engine = "firefox"


class WebKitZoomTest(ZoomCases, unittest.TestCase):
    engine = "webkit"
