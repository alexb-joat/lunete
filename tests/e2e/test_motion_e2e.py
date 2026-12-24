# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the page's moves in real Firefox and WebKit: tab changes and panels, and
the Nodes map.

Off by default, like the other browser tests:

    LUNETE_E2E=1 python -m unittest tests.e2e.test_motion_e2e -v

Each move is checked three ways: it runs with motion on, nothing runs with motion off (Settings > Animations, and the
computer's reduced-motion setting), and a click made while it runs is accepted. `window.__hold` stops every move at that
many milliseconds as it starts, so "while it runs" is a fixed picture and not a race.
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_nodes_e2e import EDGE_CHECK, NodesPage
from tests.e2e.test_start_e2e import harness

# Every move the page starts through Element.animate, as it starts; with __hold set, stopped at that moment.
RECORD = """(() => {
  if (window.__moves) { window.__moves.length = 0; return; }  // once per page load
  window.__moves = []; window.__hold = null;
  const own = Element.prototype.animate;
  Element.prototype.animate = function (frames, o) {
    const a = own.call(this, frames, o);
    window.__moves.push({ on: this.id || String(this.className.baseVal ?? this.className), part: o.pseudoElement || '',
      frames: JSON.stringify(frames), ms: o.duration, easing: o.easing });
    if (window.__hold !== null) { a.pause(); a.currentTime = window.__hold; }
    return a;
  };
})()"""
MOVES = "window.__moves.splice(0)"
MOVING = "document.getAnimations().filter(a => a.playState !== 'finished' && a.effect.getComputedTiming().iterations !== Infinity).length"
SPRING = "getComputedStyle(document.documentElement).getPropertyValue('--spring').trim()"
AT_REST = "() => !document.getAnimations().some(a => a.effect.getComputedTiming().iterations !== Infinity)"

# Every CSS transition that runs on a node of the map, stopped `t` ms in; the map keeps drawing its lines to where the cards are.
HOLD_NODES = """t => new Promise(done => requestAnimationFrame(() => {
  const all = document.getAnimations().filter(a => a instanceof CSSTransition && a.effect.target.matches('.nd'));
  for (const a of all) { a.pause(); a.currentTime = t; }
  requestAnimationFrame(() => requestAnimationFrame(() => done(
    all.map(a => ({ what: a.transitionProperty, ms: a.effect.getTiming().duration, easing: a.effect.getTiming().easing })))));
}))"""
FADED = """() => [...document.querySelectorAll('.nodes-lines path')].filter(p => +getComputedStyle(p).opacity < 0.5).length"""


def nodes_harness(cls):
    """NodesPage's fixture servers and helpers for `cls`, without its own tests (they run in test_nodes_e2e.py)."""
    for name, value in vars(NodesPage).items():
        if name.startswith("test_") and getattr(cls, name) is value:
            setattr(cls, name, None)
    return cls


class Moves:
    """What the motion tests share, for a test case with a `page`."""

    def record(self, hold: int | None = None) -> None:
        self.page.wait_for_function(AT_REST)
        self.page.evaluate(RECORD)
        self.page.evaluate("ms => { window.__hold = ms; }", hold)

    def moves(self) -> list[dict]:
        """The moves started since the last call."""
        return self.page.evaluate(MOVES)

    def click_now(self, selector: str) -> None:
        """A real mouse click where the element is at this moment, without waiting for it to stop."""
        box = self.page.locator(selector).bounding_box()
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    def motion_off(self, how: str) -> None:
        if how == "settings":
            self.page.evaluate("() => { PREFS = deepMerge(PREFS, { look: { animations: false } }); applyLook(PREFS); }")
            self.assertTrue(self.page.evaluate("document.documentElement.classList.contains('no-anim')"))
        else:
            self.page.emulate_media(reduced_motion="reduce")


class TabsAndPanels(Moves):

    def test_a_tab_comes_in_from_its_side_and_the_light_glides_to_it(self):
        pg = self.page
        self.record()
        pg.click("#tab-replay")
        moves = self.moves()
        view = [m for m in moves if m["on"] == "view-replay"]
        light = [m for m in moves if m["on"] == "tab-replay" and m["part"] == "::before"]
        self.assertEqual((len(view), len(light), len(moves)), (1, 1, 2), moves)
        self.assertIn("translateX(15px)", view[0]["frames"], "Replay is right of Activity")
        spring = pg.evaluate(SPRING)
        self.assertTrue(spring.startswith("linear("), spring)
        for m in moves:
            self.assertEqual(m["ms"], 420, m)
            self.assertTrue(m["easing"].startswith("linear("), m)
        pg.wait_for_function(AT_REST)
        self.assertEqual(pg.evaluate("getComputedStyle(document.getElementById('view-replay')).transform"), "none")
        self.assertEqual(pg.evaluate("getComputedStyle(document.getElementById('view-replay')).opacity"), "1")
        pg.click("#tab-live")
        self.assertIn("translateX(-15px)", next(m for m in self.moves() if m["on"] == "view-live")["frames"], "and Activity is left of it")
        pg.click("#tab-live")
        self.assertEqual(self.moves(), [], "the tab that is already open doesn't come in again")

    def test_a_click_lands_while_a_tab_comes_in(self):
        pg = self.page
        self.record(hold=40)
        pg.click("#tab-replay")
        self.assertLess(float(pg.evaluate("getComputedStyle(document.getElementById('view-replay')).opacity")), 1, "still coming in")
        self.click_now('#rp-speed [data-s="3"]')
        self.assertEqual(pg.get_attribute('#rp-speed [data-s="3"]', "aria-pressed"), "true")
        self.click_now("#tab-details")  # and another tab, before the first has settled
        self.assertTrue(pg.is_visible("#view-details"))
        self.assertFalse(pg.is_visible("#view-replay"))

    def test_nothing_scrolls_sideways_while_a_tab_comes_in(self):
        pg = self.page
        for width in (390, 1360):
            pg.set_viewport_size({"width": width, "height": 900})
            pg.evaluate("showTab('live', false)")
            pg.evaluate("document.getAnimations().forEach(a => a.cancel())")  # the moves the width before held
            self.record(hold=0)
            pg.evaluate("showTab('replay')")
            self.assertEqual(len(self.moves()), 2, width)
            over = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            self.assertLessEqual(over, 0, f"{width} px")

    def test_a_dialog_opens_from_the_button_that_opened_it_and_takes_a_click_at_once(self):
        pg = self.page
        self.record(hold=40)
        pg.click("#open-help")
        menu = self.moves()
        self.assertEqual([m["on"] for m in menu], ["help-menu"], menu)
        self.click_now(".help-menu >> text=Command decoder")
        self.assertEqual(sorted(m["on"] for m in self.moves()), ["modal wide", "modal-back"])
        self.assertNotEqual(pg.evaluate("getComputedStyle(document.querySelector('.modal')).transform"), "none", "still opening")
        self.click_now(".modal .examples >> text=ollama pull llama3.2:3b")
        self.assertEqual(pg.input_value("#dec-in"), "ollama pull llama3.2:3b")
        pg.keyboard.press("Escape")
        self.assertEqual(pg.locator(".modal-back").count(), 0, "a dialog closes at once")

    def test_with_motion_off_tabs_and_panels_just_change(self):
        pg = self.page
        for how in ("settings", "system"):
            with self.subTest(how):
                self.record()
                self.motion_off(how)
                pg.click("#tab-replay")
                pg.click("#tab-live")
                pg.click("#open-help")
                pg.click(".help-menu >> text=Command decoder")
                self.assertEqual(pg.evaluate("['.modal', '#view-live'].map(s => getComputedStyle(document.querySelector(s)).transform)"),
                                 ["none", "none"])
                pg.keyboard.press("Escape")
                self.assertEqual(self.moves(), [])
                self.assertEqual(pg.evaluate(MOVING), 0)
                pg.reload()
                pg.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)


@harness
class TabsAndPanelsFirefoxTest(TabsAndPanels, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class TabsAndPanelsWebKitTest(TabsAndPanels, Dashboard, unittest.TestCase):
    engine = "webkit"


class NodesMoves(Moves):

    def test_a_circle_springs_open_into_its_card_with_its_lines_on_and_its_words_in_place(self):
        self.open_nodes()
        pg = self.page
        self.record()
        self.toggle("trioditis").click()
        going = pg.evaluate(HOLD_NODES, 60)
        size = [g for g in going if g["what"] in ("left", "top", "width", "height")]
        self.assertEqual(len(size), 4, going)
        for g in size:
            self.assertEqual(g["ms"], 420, g)
            self.assertTrue(g["easing"].startswith("linear("), g)
        self.assertEqual([m["on"] for m in self.moves()], ["nd-body-trioditis"], "the card's words come in once, and nothing else")
        width = self.node("trioditis").bounding_box()["width"]
        self.assertTrue(140 < width < 290, f"still opening: {width}")
        for end in pg.evaluate(EDGE_CHECK):
            self.assertLess(end["off"], 2, f"a line that let go of its card on the way: {end}")
        row = "document.querySelector('.nd[data-id=trioditis] .nd-svc li').getBoundingClientRect()"
        on_the_way = pg.evaluate(f"[{row}.width, {row}.height]")
        pg.evaluate("document.getAnimations().forEach(a => a.effect.getComputedTiming().iterations !== Infinity && a.finish())")
        self.settle()
        at_rest = pg.evaluate(f"[{row}.width, {row}.height]")
        for a, b in zip(on_the_way, at_rest, strict=True):
            self.assertAlmostEqual(a, b, delta=1, msg="the words wrap as in the open card from the start")
        self.assertEqual(self.node("trioditis").bounding_box()["width"], 300)

    def test_the_lines_follow_the_card_until_it_rests(self):
        self.open_nodes()
        self.page.get_by_role("button", name="Open all").click()
        self.settle()
        for end in self.page.evaluate(EDGE_CHECK):
            self.assertLess(end["off"], 2, end)

    def test_a_click_folds_a_card_that_is_still_opening(self):
        self.open_nodes()
        self.toggle("trioditis").click()
        self.page.evaluate(HOLD_NODES, 60)
        self.click_now('.nd[data-id="trioditis"] .nd-toggle')
        self.assertFalse(self.is_open("trioditis"))
        self.toggle("ollama").click()
        self.page.evaluate(HOLD_NODES, 60)
        self.click_now('.nd[data-id="lunete"] .nd-toggle')  # and another one while the first is on its way
        self.assertTrue(self.is_open("ollama"))
        self.assertTrue(self.is_open("lunete"))

    def test_pointing_at_a_node_keeps_its_lines_and_fades_the_others(self):
        self.open_nodes()
        pg = self.page

        def faded(want: str) -> None:
            """Only the lines of node `want` stay (all of them for "")."""
            pg.wait_for_function("id => [...document.querySelectorAll('.nodes-lines path')].every(p => "
                                 "(+getComputedStyle(p).opacity < 0.5) === !!(id && !(p.dataset.link || '').includes(id)))", arg=want)

        self.assertEqual(pg.evaluate(FADED), 0)
        self.node("ollama").hover()
        faded("ollama")
        self.assertEqual({pg.evaluate("e => getComputedStyle(e).opacity", e) for e in pg.query_selector_all(".ln-label")}, {"1"}, "the words stay as they are")
        self.toggle("ollama").click()  # opening it redraws the lines, and they stay as they were
        self.settle()
        faded("ollama")
        pg.mouse.move(5, 5)
        faded("")
        pg.keyboard.press("Tab")  # a keyboard visitor gets the same: from Ollama's button on into its card
        faded("ollama")

    def test_in_the_narrow_list_only_the_words_come_in(self):
        self.page.set_viewport_size({"width": 700, "height": 900})
        self.open_nodes()
        self.record()
        self.toggle("trioditis").click()
        self.assertEqual([m["on"] for m in self.moves()], ["nd-body-trioditis"])
        self.assertEqual(self.page.evaluate(HOLD_NODES, 60), [])

    def test_with_motion_off_a_circle_is_a_card_at_once(self):
        for how in ("settings", "system"):
            with self.subTest(how):
                self.open_nodes()
                self.record()
                self.motion_off(how)
                self.toggle("trioditis").click()
                self.assertEqual(self.node("trioditis").bounding_box()["width"], 300)
                self.assertEqual(self.page.evaluate(MOVING), 0)
                self.assertEqual(self.moves(), [])


@nodes_harness
class NodesMovesFirefoxTest(NodesMoves, NodesPage, unittest.TestCase):
    engine = "firefox"


@nodes_harness
class NodesMovesWebKitTest(NodesMoves, NodesPage, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
