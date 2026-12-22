# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the header's Dawn or Dusk label, the sky strip under it, and the right edges.

The label names the half the page wears and how it was chosen. The sky strip draws today's sun for the place in
Settings > Look (sunrise, sunset, now) and is only the colour band until a place is set. Every right edge lines up
(Alex, 18 Dec 2026): the header's rows, the sky strip and the page share one edge at 1366 and at 390 px, in Dawn and
in Dusk; in Settings > Look the controls start on one column and the values (px, %) end on one edge in tabular
figures; a meter's amount ends on its meter's edge. The clock is Playwright's, 17 Dec 2026 in Belgrade.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_sky_e2e -v
"""

from __future__ import annotations

import time
import unittest

from tests.e2e import test_e2e as base
from tests.e2e.test_start_e2e import harness
from tests.e2e.test_sun_e2e import BELGRADE, TROMSO, FollowTheSun

# Where things end, in CSS px. `inner` is an element's content edge: its right side less padding and border.
EDGES = """() => {
  const q = s => document.querySelector(s), right = el => el.getBoundingClientRect().right;
  const inner = el => { const cs = getComputedStyle(el); return right(el) - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth); };
  const rows = {};
  for (const el of q('.hud-in').children) {
    const b = el.getBoundingClientRect();
    if (!b.width) continue;
    const row = Math.round((b.top + b.height / 2) / 30);  // items on one row share a middle, give or take
    rows[row] = Math.max(rows[row] || 0, b.right);
  }
  const svg = q('#sky .sky-in > svg'), line = svg && svg.querySelector('.horizon');
  return { header: inner(q('.hud-in')), rows: Object.values(rows), label: right(q('#look-now')),
    sky: inner(q('#sky .sky-in')), svg: svg && right(svg), horizon: line && line.getBoundingClientRect().right,
    band: right(q('#sky .band')), page: inner(q('.wrap')),
    view: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth };
}"""
LOOK_EDGES = """() => {
  const fields = [...document.querySelectorAll('.modal .field')].filter(f => f.querySelector('.field-l'));
  const inner = el => { const cs = getComputedStyle(el), b = el.getBoundingClientRect();
    return b.right - parseFloat(cs.paddingRight) - parseFloat(cs.borderRightWidth); };
  return fields.filter(f => f.querySelector('.range output')).map(f => { const out = f.querySelector('.range output');
    return { name: f.querySelector('.field-l b').textContent, value: out.textContent, right: out.getBoundingClientRect().right,
      edge: inner(f), start: f.children[1].getBoundingClientRect().left, align: getComputedStyle(out).textAlign,
      figures: getComputedStyle(out).fontVariantNumeric }; })
    .concat(fields.filter(f => f.querySelector('.seg, .place')).map(f => ({ name: f.querySelector('.field-l b').textContent,
      right: f.children[1].getBoundingClientRect().right, edge: inner(f), start: f.children[1].getBoundingClientRect().left })));
}"""


class Sky:
    page_options = FollowTheSun.page_options
    at = FollowTheSun.at

    def look(self, **change) -> None:
        """Save these look settings and start the page again."""
        self.page.evaluate("c => OWNER.post('/api/settings', { change: { look: c } })", change)
        self.reload_and_first_frame()

    def label(self) -> str:
        return " ".join(self.page.locator("#look-now").inner_text().split())

    def label_becomes(self, want: str) -> None:
        """The label follows the theme, which goes on once its faces are checked: a moment after the switch."""
        deadline = time.time() + 10
        while self.label() != want and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.label(), want)

    def sky(self):
        return self.page.locator("#sky .sky-in > svg")  # the drawing, not the small icons inside it

    def near(self, a: float, b: float, what: str) -> None:
        self.assertLessEqual(abs(a - b), 1, f"{what}: {a} against {b}")

    # ------------------------------------------------------------- the label

    def test_the_header_names_the_half_and_how_it_was_chosen(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            self.assertEqual(self.label(), "Dawn by the sun")
            self.page.clock.run_for("06:00:00")  # past the 15:58 sunset
            self.label_becomes("Dusk by the sun")
            self.look(mode="dark")
            self.assertEqual(self.label(), "Dusk")
            self.look(mode="light")
            self.assertEqual(self.label(), "Dawn")
            self.page.emulate_media(color_scheme="dark")
            self.look(mode="system")
            self.assertEqual(self.label(), "Dusk matches the computer")
            self.look(mode="sun", place={"city": None, "lat": None, "lon": None})
            self.assertEqual(self.label(), "Dusk matches the computer")  # Follow the sun without a place
        finally:
            self.page.emulate_media(color_scheme="light")
            self.restore_look()

    def test_the_label_opens_settings_at_the_look(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            self.page.click("#look-now")
            self.page.wait_for_selector('.seg button[data-v="sun"]')
            self.assertEqual(self.mode_button("sun").get_attribute("aria-pressed"), "true")
        finally:
            self.restore_look()

    # ------------------------------------------------------------- the sky strip

    def test_the_sky_draws_todays_sun_for_the_place(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            sky = self.sky()
            self.assertEqual(sky.get_attribute("role"), "img")
            self.assertEqual(sky.get_attribute("aria-label"), "Today's sun in Belgrade, Serbia: up 07:10, down 15:58, now 10:40.")
            self.assertEqual(sky.locator(".arc").count(), 1)
            self.assertEqual(sky.locator(".sun-mark").count(), 1)
            self.assertEqual(sky.locator(".moon-mark").count(), 0)
            self.assertEqual(sky.locator("text.now").text_content(), "10:40")
            self.page.clock.run_for("00:01:01")  # the strip keeps time: a minute later, one minute on
            self.assertEqual(sky.locator("text.now").text_content(), "10:41")
            self.page.clock.run_for("06:49:00")  # 17:30, after sunset: a moon, no sun
            self.assertEqual(sky.locator("text.now").text_content(), "17:30")
            self.assertEqual(sky.locator(".sun-mark").count(), 0)
            self.assertEqual(sky.locator(".moon-mark").count(), 1)
            self.assertEqual(sky.get_attribute("aria-label"), "Today's sun in Belgrade, Serbia: up 07:10, down 15:58, now 17:30.")
        finally:
            self.restore_look()

    def test_a_fixed_half_still_shows_the_sun_once_a_place_is_known(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            self.look(mode="dark")
            self.assertEqual(self.page.evaluate("document.documentElement.dataset.theme"), "dusk")
            self.assertEqual(self.sky().locator(".sun-mark").count(), 1)
        finally:
            self.restore_look()

    def test_without_a_place_the_strip_is_only_the_band(self):
        self.at("2026-12-17T10:40:00+01:00")
        try:
            self.assertEqual(self.sky().count(), 0)
            self.assertTrue(self.page.locator("#sky .band").is_visible())
        finally:
            self.restore_look()

    def test_where_the_sun_stays_down_the_strip_says_so_and_draws_no_arc(self):
        self.at("2026-12-17T10:40:00+01:00", TROMSO)
        try:
            sky = self.sky()
            self.assertEqual(sky.get_attribute("aria-label"), "Today's sun at 69.65, 18.96: it doesn't rise, now 10:40.")
            self.assertEqual(sky.locator(".arc").count(), 0)
            self.assertEqual(sky.locator(".moon-mark").count(), 1)
        finally:
            self.restore_look()

    # ------------------------------------------------------------- right edges

    def test_every_right_edge_lines_up(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            for mode in ("light", "dark"):
                self.look(mode=mode)
                for width in (1366, 390):
                    with self.subTest(mode=mode, width=width):
                        self.page.set_viewport_size({"width": width, "height": 900})
                        # the strip redraws at its new width a frame after the window changes
                        self.page.wait_for_function("() => { const s = document.querySelector('#sky .sky-in > svg'), box = s && s.parentElement;"
                                                    " return s && Math.abs(s.getBoundingClientRect().right"
                                                    " - (box.getBoundingClientRect().right - parseFloat(getComputedStyle(box).paddingRight))) <= 1; }")
                        e = self.page.evaluate(EDGES)
                        self.assertLessEqual(e["scroll"], e["view"], "the page scrolls sideways")
                        for i, row in enumerate(e["rows"]):
                            self.near(row, e["header"], f"header row {i + 1}")
                        if width == 390:
                            self.near(e["label"], e["header"], "the Dawn or Dusk label")
                        self.near(e["sky"], e["header"], "the sky strip against the header")
                        self.near(e["page"], e["header"], "the page against the header")
                        self.near(e["svg"], e["sky"], "the sky drawing")
                        self.near(e["horizon"], e["sky"], "the horizon line")
                        self.near(e["band"], e["view"], "the colour band")
            # With the icons at the bottom the label is the last thing in the header, at both widths.
            self.page.evaluate("OWNER.post('/api/settings', { change: { layout: { nav_position: 'bottom' } } })")
            for width in (1366, 390):
                with self.subTest(nav="bottom", width=width):
                    self.page.set_viewport_size({"width": width, "height": 900})
                    self.reload_and_first_frame()
                    e = self.page.evaluate(EDGES)
                    self.assertEqual(len(e["rows"]), 1)
                    self.near(e["label"], e["header"], "the Dawn or Dusk label")
                    self.assertLessEqual(e["scroll"], e["view"], "the page scrolls sideways")
        finally:
            self.page.evaluate("OWNER.post('/api/settings', { change: { layout: { nav_position: 'top' } } })")
            self.page.set_viewport_size(self.page_options["viewport"])
            self.restore_look()

    def test_settings_values_end_on_one_edge_and_controls_start_on_one_column(self):
        self.at("2026-12-17T10:40:00+01:00", BELGRADE)
        try:
            for width in (1366, 390):
                with self.subTest(width=width):
                    self.page.set_viewport_size({"width": width, "height": 900})
                    self.reload_and_first_frame()
                    self.open_look()
                    rows = self.page.evaluate(LOOK_EDGES)
                    values = [r for r in rows if "value" in r]
                    self.assertEqual([r["name"] for r in values], ["Text size", "Brightness"])
                    self.assertEqual([r["value"] for r in values], ["16 px", "50%"])
                    for r in rows:
                        self.near(r["right"], r["edge"], f"{r['name']}'s right edge")
                        self.near(r["start"], rows[0]["start"], f"{r['name']}'s column")
                    for r in values:
                        self.assertEqual(r["align"], "right")
                        self.assertIn("tabular-nums", r["figures"])
        finally:
            self.page.set_viewport_size(self.page_options["viewport"])
            self.restore_look()

    def test_a_meters_amount_ends_on_the_meters_edge(self):
        self.pair()
        got = self.page.evaluate("""() => { const m = meter("Today", 3, 10, "today"); document.querySelector("#view-live").append(m);
          const amount = m.querySelector(".meter-top span"), out = { right: amount.getBoundingClientRect().right,
            edge: m.getBoundingClientRect().right, figures: getComputedStyle(amount).fontVariantNumeric };
          m.remove(); return out; }""")
        self.near(got["right"], got["edge"], "the meter's amount")
        self.assertIn("tabular-nums", got["figures"])


@harness
class FirefoxSkyTest(Sky, base.Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitSkyTest(Sky, base.Dashboard, unittest.TestCase):
    engine = "webkit"
