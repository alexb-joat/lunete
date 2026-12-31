# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the page's moves in real Firefox and WebKit: tab changes and panels, the
Nodes map, the Dashboard and the recap in Replay.

Off by default, like the other browser tests:

    LUNETE_E2E=1 python -m unittest tests.e2e.test_motion_e2e -v

Each move is checked three ways: it runs with motion on, nothing runs with motion off (Settings > Animations, and the
computer's reduced-motion setting), and a click made while it runs is accepted. `window.__hold` stops every move at that
many milliseconds as it starts, so "while it runs" is a fixed picture and not a race.
"""

from __future__ import annotations

import json
import unittest

from tests.e2e.test_dashboard_e2e import WITH_TOOLS, DashboardTab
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
      frames: JSON.stringify(frames), ms: o.duration, easing: o.easing, at: -(o.delay || 0) });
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


def only_own_tests(base):
    """The fixture servers and helpers of `base` for a class, without the tests of `base` (they run in its own file)."""
    def strip(cls):
        for name, value in vars(base).items():
            if name.startswith("test_") and getattr(cls, name) is value:
                setattr(cls, name, None)  # not callable, so unittest leaves it out
        return cls
    return strip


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
        ink = """s => getComputedStyle(document.querySelector('#rp-speed [data-s="' + s + '"]')).color"""
        self.assertNotEqual(pg.evaluate(ink, "3"), pg.evaluate(ink, "1"), "the chosen speed looks chosen")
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

    def test_the_tour_spotlight_is_on_its_control_when_a_step_opens_another_tab(self):
        pg = self.page
        pg.wait_for_selector(".tour-cloud", timeout=10000)
        self.record(hold=0)
        for _ in range(4):
            pg.keyboard.press("Enter")  # focus is on Next
        self.assertEqual(pg.text_content("#tour-title"), "Waiting on you")
        off = pg.evaluate("""() => { document.getAnimations().forEach(a => a.cancel());  // where everything comes to rest
          const h = document.querySelector('.tour-hole').getBoundingClientRect(), t = document.getElementById('gate-slot').getBoundingClientRect();
          return [h.left + h.width / 2 - t.left - t.width / 2, h.top - t.top]; }""")
        self.assertLess(abs(off[0]), 1, "the spotlight's middle is the control's middle")
        self.assertLess(abs(off[1]), 8, off)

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

    def test_closing_a_dialog_opened_from_the_help_menu_gives_the_focus_back_to_help(self):
        pg = self.page
        for item in ("Keyboard shortcuts", "Command decoder"):
            with self.subTest(item):
                pg.focus("#open-help")
                pg.keyboard.press("Enter")
                pg.locator(".help-menu [role=menuitem]", has_text=item).focus()
                pg.keyboard.press("Enter")
                pg.wait_for_selector(".modal")
                pg.keyboard.press("Escape")
                self.assertEqual(pg.evaluate("document.activeElement.id"), "open-help")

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

    def test_a_card_opened_on_the_map_keeps_its_whole_header_in_the_narrow_list(self):
        self.open_nodes()
        self.toggle("trioditis").click()
        self.settle()
        self.page.set_viewport_size({"width": 700, "height": 900})
        self.page.wait_for_selector(".nodes-stage.list")
        self.settle()
        header, words = (self.node("trioditis").locator(s).bounding_box()["width"] for s in (".nd-toggle", ".nd-body"))
        self.assertAlmostEqual(header, words, delta=1, msg="the button that folds the card is as wide as the card")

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


@only_own_tests(NodesPage)
class NodesMovesFirefoxTest(NodesMoves, NodesPage, unittest.TestCase):
    engine = "firefox"


@only_own_tests(NodesPage)
class NodesMovesWebKitTest(NodesMoves, NodesPage, unittest.TestCase):
    engine = "webkit"


class DashboardMoves(Moves):

    def open_with(self, answer: dict) -> None:
        """Lunete on Activity, with a dashboard whose next answer is always self.answer."""
        self.answer = answer
        self.page.route("**/api/dashboard", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(self.answer)))
        self.open_dashboard()
        self.page.wait_for_selector(".db-row")
        self.page.click("#tab-live")

    def show(self) -> list[dict]:
        """Open the tab, wait for its first read, and give the moves of the page's own parts (the tab change is tested above)."""
        with self.page.expect_response("**/api/dashboard"):
            self.page.click("#tab-dashboard")
        self.read_again()
        return [m for m in self.moves() if not m["on"].startswith(("view-", "tab-"))]

    def read_again(self) -> None:
        with self.page.expect_response("**/api/dashboard") as got:
            self.page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        got.value.finished()
        self.page.evaluate("() => new Promise(done => setTimeout(done, 60))")  # the answer is drawn

    def test_the_last_hour_draws_itself_in_when_the_tab_opens_and_only_then(self):
        self.open_with(WITH_TOOLS)
        self.record()
        moves = self.show()
        lines = self.page.locator(".spark:not(.empty)").count()
        self.assertGreater(lines, 3)
        self.assertGreaterEqual(len(moves), lines)
        for m in moves:
            self.assertTrue(m["on"].startswith("spark"), m)
            self.assertIn("inset(-4px 100% -4px -4px)", m["frames"])
            self.assertEqual(m["ms"], 420, m)
        self.page.wait_for_function(AT_REST)
        self.read_again()
        self.assertEqual(self.moves(), [], "a new reading moves nothing")
        self.page.click("#tab-live")
        self.moves()
        self.assertGreaterEqual(len(self.show()), lines, "coming back draws them in again")

    def test_a_read_in_the_middle_does_not_start_the_lines_over(self):
        self.open_with(WITH_TOOLS)
        self.record()
        self.page.click("#tab-dashboard")
        self.page.wait_for_function(AT_REST)
        self.assertEqual(self.page.evaluate(MOVING), 0)
        starts = self.page.evaluate("window.__moves.filter(m => m.on.startsWith('spark')).map(m => m.at)")
        lines = self.page.locator(".spark:not(.empty)").count()
        self.assertEqual(starts[:lines], [0] * lines)
        self.assertTrue(all(t > 0 for t in starts[lines:]), f"the later draws go on from where the first ones were: {starts}")

    def test_a_row_whose_state_changed_springs_its_mark_and_nothing_else_moves(self):
        self.open_with(WITH_TOOLS)
        self.page.click("#tab-dashboard")
        self.record()
        later = json.loads(json.dumps(WITH_TOOLS))
        row = later["lanes"][0]["rows"][1]
        row.update(state="ok", word="ok", reason="")
        later["lanes"][0]["rows"][0]["numbers"][0].update(value=1300, text="1300")  # a new number on another row
        self.answer = later
        self.read_again()
        moves = self.moves()
        self.assertEqual([m["on"] for m in moves], ["mk ok"], moves)
        self.assertIn("scale(0.4)", moves[0]["frames"])
        self.assertTrue(moves[0]["easing"].startswith("linear("), moves)
        self.assertIn("1300", self.page.locator('.db-row[data-id="trioditis"] .nums').inner_text())

    def test_a_row_takes_a_click_while_its_line_comes_in(self):
        self.open_with(WITH_TOOLS)
        self.record(hold=40)
        self.page.click("#tab-dashboard")
        self.assertGreater(self.page.evaluate("document.querySelector('#view-dashboard').getAnimations({subtree: true}).length"), 3)
        self.click_now('.db-row[data-id="trioditis"]')
        self.page.wait_for_selector("#view-nodes:not([hidden])")

    def test_pointing_at_a_row_thickens_its_line_and_fades_the_other_lines(self):
        self.open_with(WITH_TOOLS)
        self.page.click("#tab-dashboard")
        look = """id => { const at = sel => getComputedStyle(document.querySelector(`.db-row[data-id="${id}"] ${sel}`));
            return [+at('.spark').opacity, parseFloat(at('.spark polyline').strokeWidth), +at('.name').opacity]; }"""
        self.assertEqual(self.page.evaluate(look, "ollama"), [1, 1.5, 1])
        for how in ("pointer", "keyboard"):
            with self.subTest(how):
                if how == "pointer":
                    self.page.locator('.db-row[data-id="trioditis"]').hover()
                else:
                    self.page.mouse.move(5, 5)
                    self.page.locator('#tab-dashboard').focus()
                    for _ in range(40):
                        self.page.keyboard.press("Tab")
                        if self.page.evaluate("document.activeElement.dataset.id") == "trioditis":
                            break
                self.page.wait_for_function("""() => +getComputedStyle(document.querySelector('.db-row[data-id="ollama"] .spark')).opacity === 0.3""")
                self.page.wait_for_function(AT_REST)
                self.assertEqual(self.page.evaluate(look, "ollama"), [0.3, 1.5, 1], "its words stay")
                self.assertEqual(self.page.evaluate(look, "trioditis"), [1, 2.5, 1])

    def test_with_motion_off_the_lines_are_simply_there(self):
        for how in ("settings", "system"):
            with self.subTest(how):
                self.open_with(WITH_TOOLS)
                self.record()
                self.motion_off(how)
                self.assertEqual(self.show(), [])
                self.answer = {**WITH_TOOLS, "lanes": [{**WITH_TOOLS["lanes"][0], "rows": [{**r, "state": "ok"} for r in WITH_TOOLS["lanes"][0]["rows"]]}]}
                self.read_again()
                self.assertEqual(self.moves(), [])
                self.assertEqual(self.page.evaluate(MOVING), 0)
                self.page.unroute("**/api/dashboard")


@only_own_tests(DashboardTab)
class DashboardMovesFirefoxTest(DashboardMoves, DashboardTab, unittest.TestCase):
    engine = "firefox"


@only_own_tests(DashboardTab)
class DashboardMovesWebKitTest(DashboardMoves, DashboardTab, unittest.TestCase):
    engine = "webkit"


class RecapMoves(Moves):

    def open_replay(self, events: int = 0) -> int:
        """Replay on the example session, or on a made-up one of `events` edits over eight files; the number of events."""
        pg = self.page
        pg.evaluate("showTab('replay', false)")
        pg.evaluate("openSession('demo')")
        pg.wait_for_function("() => rp.events.length > 20")
        if events:
            pg.evaluate("""n => { const t = rp.snapshot.ts;
                rp.events = Array.from({ length: n }, (_, i) => (
                    { type: 'file_changed', id: 9000 + i, ts: t + i, path: `src/part${i % 8}.py`, added: 1, removed: 0 }));
                document.querySelector('#rp-range').max = n; seek(0); }""", events)
        return pg.evaluate("rp.events.length")

    def test_recap_plays_the_whole_session_in_at_most_ten_seconds(self):
        pg = self.page
        self.assertEqual(pg.locator("#rp-speed button").all_inner_texts(), ["1×", "3×", "Recap"])
        n = self.open_replay(1000)
        pg.evaluate("seek(400)")
        began = pg.evaluate("performance.now()")
        pg.click("#rp-speed >> text=Recap")
        self.assertEqual(pg.locator("#rp-play").inner_text().strip(), "Pause")
        self.assertLess(pg.evaluate("rp.idx"), 400, "a recap is the whole session, from its start")
        pg.wait_for_function("() => !rp.timer", timeout=15000)
        took = pg.evaluate("performance.now()") - began
        self.assertEqual(pg.evaluate("rp.idx"), n)
        self.assertTrue(9000 < took < 11500, took)
        self.assertEqual(pg.locator("#rp-play").inner_text().strip(), "Play")
        self.assertIn(f"{n} / {n}", pg.locator("#rp-clock").inner_text())

    def test_pause_and_the_slider_take_over_from_a_recap(self):
        pg = self.page
        self.open_replay(1000)
        pg.click("#rp-speed >> text=Recap")
        pg.wait_for_function("() => rp.idx > 20")
        pg.click("#rp-play")
        at = pg.evaluate("rp.idx")
        pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("[rp.idx, +document.querySelector('#rp-range').value]"), [at, at])
        pg.click("#rp-play")  # and on from there
        pg.wait_for_function("at => rp.idx > at + 20", arg=at)
        self.assertGreater(pg.evaluate("rp.idx"), at)
        pg.click("#rp-speed >> text=Recap")  # a second press on Recap stops it too
        self.assertFalse(pg.evaluate("!!rp.timer"))
        pg.click("#rp-speed >> text=Recap")
        pg.wait_for_function("() => rp.idx > 5")
        pg.focus("#rp-range")
        pg.keyboard.press("End")
        self.assertEqual(pg.evaluate("[!!rp.timer, rp.idx]"), [False, 1000])
        pg.keyboard.press("ArrowLeft")
        self.assertEqual(pg.evaluate("rp.idx"), 999, "one step is one event again")

    def test_a_changed_file_glides_to_its_new_place_and_takes_a_click_on_the_way(self):
        pg = self.page
        self.open_replay(1000)
        pg.evaluate("seek(16)")
        self.record(hold=40)
        pg.click('#rp-speed [data-s="3"]')
        pg.click("#rp-play")
        pg.wait_for_function("() => rp.idx > 16")
        rows = [m for m in self.moves() if "cfile" in m["on"]]
        self.assertEqual(len(rows), 8, rows)
        self.assertTrue(all("translateY" in m["frames"] and m["easing"].startswith("linear(") for m in rows), rows)
        self.assertFalse(float(pg.evaluate("document.querySelector('#rp-range').value")).is_integer(), "the slider glides between events")
        pg.click("#rp-play")
        self.click_now("#view-replay .cfile >> nth=0")
        pg.wait_for_selector("#view-details:not([hidden])")

    def test_moving_the_slider_by_hand_glides_nothing(self):
        self.open_replay(1000)
        self.record()
        self.page.evaluate("seek(17); seek(18); seek(3)")
        self.assertEqual(self.moves(), [])

    def test_a_recap_started_while_another_session_loads_does_not_run_on_into_it(self):
        pg = self.page
        self.open_replay(1000)
        pg.evaluate("""() => { const own = window.fetch;
            window.fetch = (u, o) => String(u).startsWith('/api/session?')
              ? new Promise(done => { window.__answer = () => done(new Response(JSON.stringify(demoSession()))); }) : own(u, o);
            window.__opened = openSession('another'); }""")
        pg.click("#rp-speed >> text=Recap")
        pg.wait_for_function("() => rp.idx > 100")  # further than the other session is long
        pg.evaluate("async () => { window.__answer(); await window.__opened; }")
        pg.wait_for_timeout(200)
        self.assertEqual(pg.evaluate("[!!rp.timer, rp.idx]"), [False, 0], "the other session waits at its start")
        self.assertEqual(pg.locator("#rp-play").inner_text().strip(), "Play")

    def test_recap_with_no_saved_session_does_nothing(self):
        self.page.evaluate("showTab('replay', false)")
        self.page.evaluate("rp = { events: [], idx: 0, timer: null, speed: 1 }")  # as the page starts, before a session is open
        self.page.click("#rp-speed >> text=Recap")
        self.assertFalse(self.page.evaluate("!!rp.timer"))  # and no page error (tearDown)

    def test_with_motion_off_a_recap_is_its_last_moment(self):
        for how in ("settings", "system"):
            with self.subTest(how):
                n = self.open_replay()
                self.motion_off(how)
                self.record()
                self.page.click("#rp-speed >> text=Recap")
                self.assertEqual(self.page.evaluate("[!!rp.timer, rp.idx]"), [False, n])
                self.page.evaluate("seek(0)")
                self.page.click("#rp-play")  # Play with Recap picked is a recap too
                self.assertEqual(self.page.evaluate("[!!rp.timer, rp.idx]"), [False, n])
                self.page.evaluate("seek(3)")
                self.page.click('#rp-speed [data-s="3"]')
                self.page.click("#rp-play")
                self.page.wait_for_function("() => rp.idx > 4")
                self.assertTrue(float(self.page.evaluate("document.querySelector('#rp-range').value")).is_integer())
                self.page.click("#rp-play")
                self.assertEqual(self.moves(), [])


@harness
class RecapMovesFirefoxTest(RecapMoves, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class RecapMovesWebKitTest(RecapMoves, Dashboard, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
