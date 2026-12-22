# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: Follow the sun. Settings > Look > Place picks a city from the shipped list (typed, then the keyboard) or
takes typed coordinates; the page wears Dawn from sunrise and Dusk from sunset there, switching at the moment with a
cross-fade, never while a dialog is open, and from the first frame of a reload. The clock is Playwright's, set to
17 Dec 2026 in Belgrade (sunset 15:57:59 local by Astral, 15:58 by sun.js) and run forward.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_sun_e2e -v
"""

from __future__ import annotations

import unittest

from tests.e2e import test_e2e as base
from tests.e2e.test_start_e2e import harness

BELGRADE = {"city": "Belgrade, Serbia", "lat": 44.8, "lon": 20.47}
TROMSO = {"lat": 69.65, "lon": 18.96}
# Records every theme the page wears and whether the cross-fade class was on at that moment.
WORN = """window.__worn = [];
new MutationObserver(() => { const r = document.documentElement;
  window.__worn.push([r.dataset.theme, r.classList.contains('sun-fade')]); })
  .observe(document, { subtree: true, attributes: true, attributeFilter: ['data-theme'] });"""  # <html> may not exist yet (WebKit)


class FollowTheSun:
    page_options = {"viewport": {"width": 1360, "height": 900}, "timezone_id": "Europe/Belgrade", "locale": "en-GB"}

    def at(self, iso: str, place: dict | None = None) -> None:
        """Pair, set Follow the sun (at `place` if given), put the page's clock at `iso` and reload."""
        self.pair()
        change = {"mode": "sun", "place": {"city": None, "lat": None, "lon": None, **(place or {})}}
        self.page.evaluate("c => OWNER.post('/api/settings', { change: { look: c } })", change)
        self.page.clock.install(time=iso)
        self.page.add_init_script(base.FIRST_FRAME)
        self.page.add_init_script(WORN)
        self.reload_and_first_frame()

    def place_field(self):
        return self.page.locator(".field", has_text="Place")

    def line(self) -> str:
        return self.place_field().locator(".sunline").inner_text()

    def test_a_city_is_found_by_typing_and_picked_with_the_keyboard(self):
        self.at("2026-12-17T10:40:00+01:00")
        try:
            self.open_look()
            field = self.place_field()
            self.assertEqual(self.line(), "Pick a city or type coordinates. Until then, Follow the sun matches the computer.")
            self.assertEqual(field.locator(".place-credit").inner_text(), "City list from GeoNames, CC BY 4.0.")
            self.assertEqual(field.locator(".place-credit a").evaluate_all("as => as.map(a => a.href)"),
                             ["https://www.geonames.org/", "https://creativecommons.org/licenses/by/4.0/"])
            box = field.get_by_role("combobox", name="City")
            box.click()
            box.press_sequentially("novi s")
            options = field.get_by_role("option")
            options.first.wait_for()
            self.assertEqual(options.first.inner_text(), "Novi Sad, Serbia")
            self.assertEqual(box.get_attribute("aria-expanded"), "true")
            self.assertEqual(box.get_attribute("aria-activedescendant"), options.first.get_attribute("id"))
            box.press("Enter")
            self.assertEqual(box.input_value(), "Novi Sad, Serbia")
            self.assertEqual(box.get_attribute("aria-expanded"), "false")
            self.wait_saved(place={"city": "Novi Sad, Serbia", "lat": 45.25, "lon": 19.84})
            self.assertRegex(self.line(), r"^Today: Dawn from 07:1\d \(sunrise\), Dusk from 15:5\d \(sunset\)\.$")
            # Belgrade's line, to the nearest minute: Astral says 07:10:22 and 15:57:59.
            box.fill("")
            box.press_sequentially("belgrade")
            options.first.wait_for()
            box.press("Enter")
            self.assertEqual(self.line(), "Today: Dawn from 07:10 (sunrise), Dusk from 15:58 (sunset).")
            # Accents and case don't matter, and the biggest city of a name comes first.
            box.fill("")
            box.press_sequentially("sao paulo")
            options.first.wait_for()
            self.assertEqual(options.first.inner_text(), "São Paulo, Brazil")
            box.press("Escape")  # closes the suggestions, not Settings
            self.assertEqual(box.get_attribute("aria-expanded"), "false")
            self.assertEqual(self.page.locator(".modal").count(), 1)
        finally:
            self.restore_look()

    def test_coordinates_typed_by_hand_and_the_far_north(self):
        self.at("2026-12-17T12:00:00+01:00")
        try:
            self.open_look()
            field = self.place_field()
            field.get_by_role("button", name="Use coordinates").click()
            self.assertTrue(field.get_by_role("combobox").is_hidden())
            field.get_by_label("Latitude").fill(str(TROMSO["lat"]))
            field.get_by_label("Longitude").fill(str(TROMSO["lon"]))
            field.get_by_label("Longitude").press("Tab")
            self.wait_saved(place={"city": None, **TROMSO})
            self.assertEqual(self.line(), "Today the sun doesn't rise there, so it stays on Dusk.")
            self.wears("dusk")  # noon, but polar night
            field.get_by_label("Latitude").fill("95")
            field.get_by_label("Latitude").press("Tab")
            self.assertEqual(self.line(), "Latitude runs from -90 to 90 and longitude from -180 to 180, north and east positive.")
            self.wait_saved(place={"city": None, **TROMSO})  # nothing out of range was saved
            field.get_by_role("button", name="Pick a city").click()
            self.assertTrue(field.get_by_role("combobox", name="City").is_visible())
        finally:
            self.restore_look()

    def test_the_place_field_always_shows_the_place_in_force(self):
        self.at("2026-12-17T12:00:00+01:00", BELGRADE)
        try:
            self.open_look()
            field = self.place_field()
            box = field.get_by_role("combobox", name="City")
            # A name typed but not picked goes back to the saved city when the field is left.
            box.fill("")
            box.press_sequentially("paris")
            field.get_by_role("option").first.wait_for()
            box.press("Tab")
            self.assertEqual(box.input_value(), "Belgrade, Serbia")
            # The coordinates under "Use coordinates" are the picked city's, not the ones the window opened with.
            box.fill("")
            box.press_sequentially("novi sad")
            field.get_by_role("option").first.wait_for()
            box.press("Enter")
            field.get_by_role("button", name="Use coordinates").click()
            self.assertEqual([field.get_by_label("Latitude").input_value(), field.get_by_label("Longitude").input_value()],
                             ["45.25", "19.84"])
            # And once coordinates are typed, the city field no longer names the city they replaced.
            field.get_by_label("Latitude").fill("60")
            field.get_by_label("Latitude").press("Tab")
            self.wait_saved(place={"city": None, "lat": 60, "lon": 19.84})
            field.get_by_role("button", name="Pick a city").click()
            self.assertEqual(box.input_value(), "")
        finally:
            self.restore_look()

    def test_it_switches_at_sunset_and_sunrise_with_a_cross_fade(self):
        self.at("2026-12-17T15:50:00+01:00", BELGRADE)
        try:
            self.assertEqual(self.page.evaluate("window.__first"), base.first_frame("dawn"))  # before sunset, from the first frame
            self.page.clock.run_for("07:00")  # 15:57, a minute before
            self.assertEqual(self.theme(), "dawn")
            self.page.clock.run_for("02:00")  # 15:59
            self.wears("dusk")
            self.assertIn(["dusk", True], self.page.evaluate("window.__worn"), "the switch cross-fades")
            self.page.clock.run_for("01")
            self.assertFalse(self.page.evaluate("document.documentElement.classList.contains('sun-fade')"))  # off after 800 ms
            # The next sunrise, about 07:11 on 18 Dec: the timer looks again every hour at most, through the night.
            self.page.clock.run_for("15:00:00")  # 06:59
            self.assertEqual(self.theme(), "dusk")
            self.page.clock.run_for("15:00")  # 07:14
            self.wears("dawn")
            # A reload after sunset wears Dusk from the first frame.
            self.page.clock.pause_at("2026-12-18T17:00:00+01:00")
            self.assertEqual(self.reload_and_first_frame(), base.first_frame("dusk"))
        finally:
            self.restore_look()

    def test_an_open_dialog_holds_the_switch_until_it_closes(self):
        self.at("2026-12-17T15:57:00+01:00", BELGRADE)
        try:
            self.open_look()
            self.page.clock.run_for("03:00")  # 16:00, sunset passed while Settings is open
            self.assertEqual(self.theme(), "dawn")
            self.page.keyboard.press("Escape")
            self.page.clock.run_for("06")
            self.wears("dusk")
        finally:
            self.restore_look()

    def test_no_cross_fade_when_the_computer_asks_for_less_motion(self):
        self.page.emulate_media(reduced_motion="reduce")
        self.at("2026-12-17T15:57:00+01:00", BELGRADE)
        try:
            self.page.clock.run_for("02:00")
            self.wears("dusk")
            self.assertNotIn(["dusk", True], self.page.evaluate("window.__worn"))
        finally:
            self.restore_look()


@harness
class FirefoxSunTest(FollowTheSun, base.Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitSunTest(FollowTheSun, base.Dashboard, unittest.TestCase):
    engine = "webkit"
