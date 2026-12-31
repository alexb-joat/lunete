# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the first visit. A fresh Lunete opens on the working page with one window in the middle: the department,
then the look, then "You're set, enjoy your work session!".

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_first_visit_e2e -v
"""

from __future__ import annotations

import re
import unittest

from lunete.settings import DEPARTMENTS
from tests.e2e.test_e2e import Dashboard, close_first_visit
from tests.e2e.test_start_e2e import BAR, harness

LABEL = {"live": "Activity", "replay": "Replay", "details": "Details", "terminal": "Terminal", "alerts": "Review", "nodes": "Nodes",
         "log": "Log", "dashboard": "Dashboard"}
# The departments as the window lists them, and the seven with a start of their own (the board's DEPTS2).
NAMES = {"engineering": "Engineering", "data": "Data and analytics", "security": "IT and security", "operations": "Operations",
         "finance": "Finance", "legal": "Legal and compliance", "learning": "Learning and development", "product": "Product",
         "design": "Design", "research": "Research", "sales": "Sales", "marketing": "Marketing", "support": "Customer support",
         "people": "People and HR", "leadership": "Leadership", "other": "Something else"}
OWN = {"engineering": ["live", "details", "alerts", "replay", "nodes", "log", "dashboard"], "data": ["live", "details", "replay", "log", "alerts"],
       "security": ["alerts", "log", "nodes", "live", "details"], "operations": ["nodes", "alerts", "log", "live", "details", "dashboard"],
       "finance": ["details", "log", "alerts"], "legal": ["log", "alerts", "details"], "learning": ["replay", "live", "details"]}
DONE = re.compile(r"^You[’']re set, enjoy your work session!$")

STATE = """() => {
  const s = SETUP.el, $ = id => document.getElementById(id), a = document.activeElement;
  const on = k => { const o = s.querySelector(`.opt[data-kind="${k}"][aria-pressed="true"]`); return o ? o.dataset.v : null; };
  const w = $('setup-win').getBoundingClientRect();
  return { open: !s.hidden, win: !$('setup-win').hidden, done: !$('setup-done').hidden, busy: s.hasAttribute('aria-busy'),
    step: [...s.querySelectorAll('.step')].findIndex(x => !x.hidden), n: $('setup-n').textContent, dept: on('dept'), look: on('look'),
    theme: document.documentElement.dataset.theme, focus: a.id || (a.dataset && a.dataset.v) || a.tagName,
    tabs: [...document.querySelectorAll('#nav [role="tab"]')].map(t => t.getAttribute('aria-label')),
    selected: document.querySelector('#nav [aria-selected="true"]')?.getAttribute('aria-label') || null,
    note: ($('dept-note') && !$('dept-note').hidden) ? $('dept-note').textContent : '',
    inert: [...document.body.children].some(e => e.inert), modal: !!document.querySelector('.modal-back'),
    centre: [Math.round(w.left + w.width / 2 - innerWidth / 2), Math.round(w.top + w.height / 2 - innerHeight / 2)] };
}"""
# Until the window has finished moving: not busy, and nothing finite animating, for three frames in a row.
QUIET = """async () => {
  const finite = a => a.playState === 'running' && a.effect && a.effect.getTiming().iterations !== Infinity;
  const moving = () => SETUP.el.hasAttribute('aria-busy') || document.getAnimations().some(finite);
  const t0 = performance.now();
  for (let calm = 0; calm < 3 && performance.now() - t0 < 5000;) { await new Promise(r => requestAnimationFrame(r)); calm = moving() ? 0 : calm + 1; }
}"""
# Where focus is, and whether it shows: a 2 px ring on the control (on a theme card, on its face), inside the window.
STOP = """() => {
  const e = document.activeElement, t = e.matches('.theme-card') ? e.querySelector('.theme-face') : e, c = getComputedStyle(t);
  return { what: e.dataset.v || e.getAttribute('aria-label') || e.textContent.trim(), inWin: !!e.closest('#setup-win, #setup-done'),
           ring: c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) >= 2 };
}"""
# One step timed with the page's own clock, from the click to the window dropping aria-busy (the board's theme-check).
TIMED = """sel => new Promise(res => {
  const s = SETUP.el; let t0 = 0;
  const mo = new MutationObserver(() => { if (t0 && !s.hasAttribute('aria-busy')) { mo.disconnect(); res(Math.round(performance.now() - t0)); } });
  mo.observe(s, { attributes: true, attributeFilter: ['aria-busy'] });
  document.addEventListener('click', () => { t0 = performance.now(); }, { capture: true, once: true });
  document.querySelector(sel).click();
})"""
# What one step asks for, whatever the computer is busy with: each pause (setTimeout) and each animation of the window's
# own content, in ms, from the click to the window dropping aria-busy, plus the longest animation anywhere on the page.
ASKED = """async sel => {
  const s = SETUP.el, out = { pauses: [], window: [], longest: 0 }, later = window.setTimeout, play = Element.prototype.animate;
  const all = o => typeof o === 'number' ? o : (o.duration || 0) + Math.max(0, o.delay || 0) + (o.endDelay || 0);
  const done = new Promise(res => { const mo = new MutationObserver(() => { if (!s.hasAttribute('aria-busy')) { mo.disconnect(); res(); } });
    mo.observe(s, { attributes: true, attributeFilter: ['aria-busy'] }); });
  window.setTimeout = function (f, t, ...a) { out.pauses.push(t || 0); return later.call(window, f, t, ...a); };
  Element.prototype.animate = function (kf, o) { const t = all(o); out.longest = Math.max(out.longest, t);
    if (s.contains(this)) out.window.push(t); return play.call(this, kf, o); };
  try { document.querySelector(sel).click(); await done; } finally { window.setTimeout = later; Element.prototype.animate = play; }
  return out;
}"""
TOKENS = "['--t-hold', '--t-win-out', '--t-win'].map(v => parseFloat(getComputedStyle(document.documentElement).getPropertyValue(v)))"


def start_of(dept: str) -> list[str]:
    return [LABEL[v] for v in OWN[dept]] if dept in OWN else BAR


class FirstVisit:
    settings_file = {"version": 1}  # a fresh Lunete: no setup_done
    first_visit = True

    # ------------------------------------------------------------- helpers

    def state(self) -> dict:
        return self.page.evaluate(STATE)

    def quiet(self) -> dict:
        self.page.evaluate(QUIET)
        return self.state()

    def opened(self) -> dict:
        self.page.wait_for_function("() => SETUP.el && !SETUP.el.hidden", timeout=15000)
        return self.quiet()

    def fresh(self) -> dict:
        """Open the page again: nothing was saved (this page isn't paired), so the window opens again."""
        self.page.reload()
        return self.opened()

    def pick(self, kind: str, value: str) -> dict:
        self.page.click(f'#setup .opt[data-kind="{kind}"][data-v="{value}"]')
        return self.quiet()

    def assert_working(self, s: dict, why: str) -> None:
        """Closed, nothing inert, focus on the page, and the page answers: the next tab opens on a click."""
        self.assertFalse(s["open"], why)
        self.assertFalse(s["inert"], why)
        self.assertNotIn(s["focus"], ("h-dept", "h-look", "done-h"), why)
        other = next(t for t in s["tabs"] if t != s["selected"])
        self.page.click(f'#nav [role="tab"][aria-label="{other}"]')
        self.assertEqual(self.state()["selected"], other, why)

    # ------------------------------------------------------------- tests

    def test_the_window_opens_over_the_working_page(self):
        s = self.opened()
        self.assertTrue(s["open"] and s["win"] and not s["done"], s)
        self.assertEqual((s["step"], s["n"], s["focus"], s["dept"]), (0, "Step 1 of 2", "h-dept", None))
        self.assertEqual(s["tabs"], BAR)
        self.assertTrue(s["inert"], "the page behind waits while the window is open")
        self.assertTrue(self.page.is_visible("#view-live #world-eyebrow"), "the working page is behind the window, not a page of its own")
        self.assertLessEqual(max(map(abs, s["centre"])), 1, s["centre"])
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('#setup .dept')].map(b => b.dataset.v)"), DEPARTMENTS)
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('#setup .dept b')].map(b => b.textContent)"), [NAMES[d] for d in DEPARTMENTS])

    def test_each_department_puts_its_start_behind_and_moves_on_to_the_look(self):
        self.opened()
        heights = set()
        for dept in DEPARTMENTS:
            s = self.pick("dept", dept)
            self.assertEqual((s["step"], s["n"], s["dept"], s["focus"]), (1, "Step 2 of 2", dept, "h-look"), dept)
            self.assertEqual(s["tabs"], start_of(dept), dept)
            self.assertEqual(s["selected"], start_of(dept)[0], dept)
            if dept in OWN:
                self.assertTrue(s["note"].startswith(f"Opened for {NAMES[dept]}: "), s["note"])
            elif dept != "other":
                self.assertIn(f"No start is made for {NAMES[dept]} yet", s["note"])
            heights.add(self.page.evaluate("document.getElementById('setup-win').getBoundingClientRect().height"))
            self.page.click("#setup-back")
            s = self.quiet()
            self.assertEqual((s["step"], s["dept"], s["focus"]), (0, dept, "h-dept"), f"Back after {dept} keeps the pick")
            heights.add(self.page.evaluate("document.getElementById('setup-win').getBoundingClientRect().height"))
        self.assertEqual(len(heights), 1, f"the window keeps one height: {heights}")
        self.assertIn("General start: every tab is on.", self.state()["note"])

    def test_the_look_cards_preview_and_the_last_pick_says_youre_set(self):
        self.opened()
        self.pick("dept", "engineering")
        faces = self.page.evaluate("[...document.querySelectorAll('#setup .theme-card')].map(c => [c.dataset.v, c.querySelector('.theme-face').dataset.theme])")
        # Dawn, Dusk and Follow the sun, each drawn in its own half (Follow the sun's small page is half and half).
        self.assertEqual(faces, [["light", "dawn"], ["dark", "dusk"], ["sun", "dawn"]])
        self.assertEqual(self.page.evaluate("[...document.querySelectorAll('#setup .theme-card .tm-half')].map(x => x.dataset.theme)"), ["dawn", "dusk"])
        s = self.pick("look", "dark")
        self.assertEqual(s["theme"], "dusk", "the page behind wears the look")
        self.assertTrue(s["done"] and not s["win"], s)
        self.assertRegex(self.page.text_content("#done-h"), DONE)
        self.assertEqual(self.page.text_content("#done-sum"), "Engineering start, Dusk. Change either in Settings, under Department and look.")
        self.assertEqual(s["focus"], "setup-start")
        self.assertLessEqual(max(map(abs, self.page.evaluate("""() => { const r = document.getElementById('setup-done').getBoundingClientRect();
          return [r.left + r.width / 2 - innerWidth / 2, r.top + r.height / 2 - innerHeight / 2]; }"""))), 1)
        self.page.click("#setup-done .back")
        s = self.quiet()
        self.assertEqual((s["win"], s["done"], s["step"], s["look"], s["focus"]), (True, False, 1, "dark", "h-look"))
        s = self.pick("look", "light")
        self.assertEqual((s["theme"], s["done"]), ("dawn", True))
        self.page.click("#setup-start")
        self.assert_working(self.quiet(), "Start working")
        # a department without a start of its own says so in the summary too
        self.fresh()
        self.pick("dept", "sales")
        self.pick("look", "dark")
        self.assertEqual(self.page.text_content("#done-sum"), "The general start, Dusk. Change either in Settings, under Department and look.")

    def test_close_and_escape_at_each_step_leave_a_working_page(self):
        cases = [("department", "close"), ("department", "Escape"), ("look", "close"), ("look", "Escape"), ("done", "close"), ("done", "Escape")]
        for where, how in cases:
            with self.subTest(where=where, how=how):
                self.fresh()
                if where != "department":
                    self.pick("dept", "finance")
                if where == "done":
                    self.pick("look", "dark")
                if how == "Escape":
                    self.page.keyboard.press("Escape")
                else:
                    self.page.click("#setup-start" if where == "done" else "#setup-win .x")
                s = self.quiet()
                self.assertEqual(s["tabs"], BAR if where == "department" else start_of("finance"), "the picks so far are kept")
                self.assert_working(s, f"{how} on the {where} step")
        # the scrim closes it too
        self.fresh()
        self.page.mouse.click(4, 400)
        self.assert_working(self.quiet(), "a click beside the window")

    def test_settings_opens_the_window_again_with_the_picks_kept(self):
        self.opened()
        self.pick("dept", "finance")
        self.pick("look", "dark")
        self.page.click("#setup-start")
        self.quiet()
        self.page.click("#open-settings")
        self.page.click("#reopen-setup")
        s = self.quiet()
        self.assertTrue(s["open"] and s["win"] and not s["modal"], s)
        self.assertEqual((s["step"], s["dept"], s["look"], s["focus"]), (0, "finance", "dark", "h-dept"))
        self.page.keyboard.press("Escape")
        s = self.quiet()
        self.assertEqual((s["open"], s["focus"]), (False, "open-settings"), "focus goes back to where the window was opened from")

    def test_the_keyboard_alone_completes_it_with_a_ring_at_each_stop(self):
        pg = self.page
        self.opened()

        def stops(n):
            out = []
            for _ in range(n):
                pg.keyboard.press("Tab")
                out.append(pg.evaluate(STOP))
            return out

        first = stops(3)
        self.assertEqual([x["what"] for x in first], ["Close", "engineering", "Close"])
        self.assertTrue(all(x["ring"] and x["inWin"] for x in first), first)
        pg.keyboard.press("Tab")
        pg.keyboard.press("ArrowRight")
        right = pg.evaluate(STOP)
        self.assertEqual((right["what"], right["ring"], self.state()["dept"]), ("data", True, None), "an arrow moves without picking")
        pg.keyboard.press("ArrowDown")
        down = pg.evaluate(STOP)
        self.assertTrue(down["ring"] and down["what"] != "data", down)
        pg.keyboard.press("Enter")
        s = self.quiet()
        self.assertEqual((s["step"], s["dept"], s["focus"]), (1, down["what"], "h-look"))
        look = stops(4)
        self.assertEqual([x["what"] for x in look], ["Back", "Close", "light", "Back"])
        self.assertTrue(all(x["ring"] and x["inWin"] for x in look), look)
        pg.keyboard.press("Tab")
        pg.keyboard.press("Tab")
        pg.keyboard.press("ArrowRight")
        card = pg.evaluate(STOP)
        self.assertEqual((card["what"], card["ring"]), ("dark", True))
        pg.keyboard.press("Enter")
        s = self.quiet()
        self.assertTrue(s["done"] and s["theme"] == "dusk", s)
        last = [pg.evaluate(STOP)] + stops(2)
        self.assertEqual([x["what"] for x in last], ["Start working", "Back", "Start working"])
        self.assertTrue(all(x["ring"] and x["inWin"] for x in last), last)
        pg.keyboard.press("Enter")
        s = self.quiet()
        self.assertFalse(s["open"])
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('role')"), "tab", "focus lands on the bar")
        self.assert_working(s, "the keyboard path")

    def test_reduced_motion_has_no_travel(self):
        pg = self.page
        pg.emulate_media(reduced_motion="reduce")
        self.fresh()
        pg.evaluate("""() => { window.__kf = []; const play = Element.prototype.animate;
          Element.prototype.animate = function (kf, o) { window.__kf.push(JSON.stringify(kf)); return play.call(this, kf, o); }; }""")
        self.assertEqual(pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--travel').trim()"), "0px")
        # Counted from what the step asks for, not with a clock: on a busy laptop frames came up to 420 ms apart, and a step
        # that asks for 121 ms took 274 to 1,094 ms (25 Dec 2026).
        asked = pg.evaluate(ASKED, '#setup .opt[data-v="design"]')
        s = self.quiet()
        self.assertEqual((s["step"], s["dept"]), (1, "design"))
        self.assertEqual([t for t in asked["pauses"] if t > 0], [], "no hold")
        self.assertEqual(len(asked["window"]), 2, f"one fade out, one in: {asked}")
        self.assertLess(sum(asked["window"]), 150, f"no long fade: {asked}")
        self.assertLess(asked["longest"], 150, f"no long fade on the page behind: {asked}")
        moved = [k for k in pg.evaluate("window.__kf") if re.search(r"translate[XY]?\((?!0px)-?[\d.]+px", k)]
        self.assertEqual(moved, [], "nothing travels")

    def test_a_second_click_during_a_step_is_ignored(self):
        self.opened()
        self.page.evaluate("""() => { const q = v => document.querySelector(`#setup .dept[data-v="${v}"]`);
          q('legal').click(); setTimeout(() => q('marketing').click(), 60); }""")
        self.page.wait_for_timeout(120)
        s = self.quiet()
        self.assertEqual((s["step"], s["dept"], s["tabs"]), (1, "legal", start_of("legal")))

    def test_one_step_takes_800_ms_of_tokens(self):
        self.opened()
        tokens = self.page.evaluate(TOKENS)
        self.assertEqual(sum(tokens), 800, tokens)
        took = self.page.evaluate(TIMED, '#setup .opt[data-v="design"]')
        self.quiet()
        self.assertGreaterEqual(took, 800)
        self.assertLessEqual(took, 1000, f"one step took {took} ms")


class FirstVisitSaved:
    """Paired, as `python3 -m lunete` pairs the browser it opens: the picks are saved, and Settings brings back every tab."""
    settings_file = {"version": 1}
    first_visit = True

    def test_the_picks_are_saved_and_every_hidden_tab_comes_back_from_settings(self):
        pg = self.page
        self.pair()
        pg.wait_for_function("() => SETUP.el && !SETUP.el.hidden", timeout=15000)
        pg.evaluate(QUIET)
        try:
            pg.click('#setup .opt[data-v="security"]')
            pg.evaluate(QUIET)
            pg.click('#setup .opt[data-v="light"]')
            pg.evaluate(QUIET)
            pg.click("#setup-start")
            pg.wait_for_function("() => PREFS.setup_done && PREFS.profile.department === 'security'", timeout=10000)
            pg.reload()
            close_first_visit(pg)
            self.assertFalse(pg.evaluate("!!(SETUP.el && !SETUP.el.hidden)"), "the window stays closed once it was used")
            tabs = "[...document.querySelectorAll('#nav [role=\"tab\"]')].map(t => t.getAttribute('aria-label'))"
            self.assertEqual(pg.evaluate(tabs), start_of("security"))
            pg.wait_for_function("() => document.documentElement.dataset.theme === 'dawn'", timeout=5000)
            # Settings shows the department and what applying another start would switch, before it does
            pg.click("#open-settings")
            self.assertEqual(pg.eval_on_selector('select[aria-label="Department"]', "s => s.value"), "security")
            self.assertEqual(pg.text_content(".start-diff"), "Your tabs already match this start.")
            pg.select_option('select[aria-label="Department"]', "engineering")
            pg.wait_for_function("() => document.querySelector('.start-diff').textContent.includes('Replay')")
            self.assertEqual(pg.text_content(".start-diff"), "Applying it shows Replay and Dashboard; opens on Activity (now Review).")
            self.assertEqual(pg.evaluate(tabs), start_of("security"), "picking a department alone changes no tab")
            pg.click("text=Apply this start")
            pg.wait_for_function(f"want => JSON.stringify({tabs}) === JSON.stringify(want)", arg=start_of("engineering"), timeout=5000)
            # every tab a start hid comes back from the Layout switches
            while pg.evaluate("document.querySelectorAll('.order input[type=checkbox]:not(:checked)').length"):
                pg.click(".order input[type=checkbox]:not(:checked)")
            pg.wait_for_function(f"() => {tabs}.length === {len(BAR)}", timeout=5000)
            self.assertEqual(sorted(pg.evaluate(tabs)), sorted(BAR))
            pg.wait_for_function("() => PREFS.layout.hidden.length === 0", timeout=5000)
        finally:
            pg.evaluate("OWNER.post('/api/settings', {reset: true})")


@harness
class FirefoxFirstVisitTest(FirstVisit, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitFirstVisitTest(FirstVisit, Dashboard, unittest.TestCase):
    engine = "webkit"


@harness
class FirefoxFirstVisitSavedTest(FirstVisitSaved, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitFirstVisitSavedTest(FirstVisitSaved, Dashboard, unittest.TestCase):
    engine = "webkit"
