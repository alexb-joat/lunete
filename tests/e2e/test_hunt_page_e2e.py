# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the page shows what is true and leaves alone what the reader opened, in real Firefox and WebKit.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_hunt_page_e2e -v

Every name, path and command here is made up.
"""

from __future__ import annotations

import time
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
        self.assertEqual(pg.inner_text("#world-title"), "Your project")  # nothing has answered yet, so not "live"
        pg.wait_for_timeout(33000)
        self.assertEqual(pg.locator("#mode").text_content(), "Connecting")
        self.assertNotIn("(example)", pg.inner_text("body"))
        self.assertIn("Lunete isn't answering", pg.inner_text("#away"))
        self.assertEqual(pg.inner_text("#world-title"), "Your project, not connected")
        self.assertFalse(pg.locator("#world-slot").is_visible())  # two boxes with nothing in them
        pg.evaluate("showTab('alerts')")
        self.assertNotIn("Nothing to", pg.locator("#view-alerts").text_content())  # an all-clear that nobody checked
        pg.unroute("**/api/**")
        pg.wait_for_function("() => document.querySelector('#mode').textContent === 'Live'", timeout=20000)
        pg.wait_for_function("() => document.querySelector('#view-alerts').textContent.includes('Nothing to look at.')", timeout=10000)
        pg.evaluate("showTab('live')")
        self.assertEqual(pg.locator("#away").count(), 0)
        self.assertEqual(pg.inner_text("#world-title"), "Your project, live")
        self.assertTrue(pg.locator("#world-slot").is_visible())


@harness
class FirefoxAwayTest(Away, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitAwayTest(Away, Dashboard, unittest.TestCase):
    engine = "webkit"


class Pairing:
    """A tab that still holds an old key leaves a newer pairing alone."""

    def test_an_old_tab_does_not_unpair_the_browser(self):
        ctx = self.browser.new_context()  # two tabs of one browser share what it stores
        self.addCleanup(ctx.close)
        ctx.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
        old, new = ctx.new_page(), ctx.new_page()
        for tab in (old, new):
            tab.goto(self.url)
            tab.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'")
        self.page = old
        self.pair()
        new.reload()
        new.wait_for_function("() => OWNER.paired")
        stale = old.evaluate("OWNER.key")
        new.evaluate("OWNER.logout()")
        self.page = new
        self.pair()
        fresh = new.evaluate("localStorage.getItem('lunete.session')")
        self.assertNotIn(stale, fresh)
        self.expected_errors += ["401"]
        old.evaluate("OWNER.post('/api/ping').catch(() => {})")
        self.assertEqual(new.evaluate("localStorage.getItem('lunete.session')"), fresh)
        self.assertEqual(old.evaluate("OWNER.post('/api/ping').then(() => 'ok', e => e.message)"), "ok")

    def test_a_key_that_ended_is_still_forgotten(self):
        self.pair()
        self.expected_errors += ["401"]
        self.page.evaluate("async () => { const k = OWNER.key; await OWNER.post('/api/logout'); OWNER.key = k; "
                           "await OWNER.post('/api/ping').catch(() => {}); }")
        self.assertEqual(self.page.evaluate("[OWNER.key, localStorage.getItem('lunete.session')]"), [None, "null"])


@harness
class FirefoxPairingTest(Pairing, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitPairingTest(Pairing, Dashboard, unittest.TestCase):
    engine = "webkit"


STOPPED = """() => { window.STALL = { session: 'sess-stop', title: 'Invented session', reason: 'usage limit', detail: 'Invented words.',
  cwd: '/work/shop', open: 'claude --resume sess-stop', at: Date.now() / 1000 - 600 };
  window.answer = () => { GATE.state = 'ready'; GATE.stalls = [{ ...window.STALL }]; paintGate(); };
  window.loadGate = async () => window.answer(); window.answer(); }"""


class ReviewStays:
    """What you opened in Review stays open while nothing changed."""

    def test_an_unchanged_row_is_not_redrawn(self):
        pg = self.page
        self.pair("review")
        pg.wait_for_function("() => GATE.state === 'ready'")
        pg.evaluate(STOPPED)
        pg.click(".gate-stall details summary")
        pg.focus(".gate-reopen button")
        pg.evaluate("window.answer()")  # what the 20 second look does
        self.assertTrue(pg.evaluate("document.querySelector('.gate-stall details').open"))
        self.assertEqual(pg.evaluate("document.activeElement.textContent"), "Copy the command to reopen it")

    def test_a_changed_row_is_redrawn_and_keeps_what_was_open(self):
        pg = self.page
        self.pair("review")
        pg.wait_for_function("() => GATE.state === 'ready'")
        pg.evaluate(STOPPED)
        pg.click(".gate-stall details summary")
        pg.focus(".gate-reopen button")
        pg.evaluate("window.STALL.reason = 'API error'; window.answer()")
        self.assertIn("API error", pg.inner_text(".gate-stall"))
        self.assertTrue(pg.evaluate("document.querySelector('.gate-stall details').open"))
        self.assertEqual(pg.evaluate("document.activeElement.textContent"), "Copy the command to reopen it")


@harness
class FirefoxReviewStaysTest(ReviewStays, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitReviewStaysTest(ReviewStays, Dashboard, unittest.TestCase):
    engine = "webkit"


ROWS = "document.querySelectorAll('#details-main .trow').length"


class DetailsStays:
    """A new event updates Details around what the reader is using."""

    def arrive(self, model: str) -> None:
        before = self.page.evaluate(ROWS)
        self.trioditis(model=model, status=200, ts=time.time())
        self.page.wait_for_function(f"n => {ROWS} > n", arg=before, timeout=15000)
        self.page.wait_for_timeout(600)  # past the 400 ms the page gathers events for

    def test_the_search_box_keeps_focus_and_an_open_event_stays_open(self):
        pg = self.page
        pg.evaluate("showTab('details')")
        self.arrive("qwen3:8b")
        pg.click("#details-main .trow")
        pg.click("#details-main details > summary")
        pg.click("input[aria-label='Search events']")
        pg.keyboard.type("qw")
        self.arrive("qwen3:14b")
        pg.keyboard.type("en t")
        self.assertEqual(pg.evaluate("[currentTab, document.activeElement.value, detail.filter]"), ["details", "qwen t", "qwen t"])
        self.assertTrue(pg.evaluate("document.querySelector('#details-main details').open"))

    def test_the_count_and_the_totals_follow_the_events(self):
        pg = self.page
        pg.evaluate("detail.item = null; showTab('details')")
        self.arrive("llama3:8b")
        self.arrive("mistral:7b")
        n = pg.evaluate("liveEvents.length")
        self.assertIn(f"{n} events", pg.inner_text("#details-main"))
        self.assertIn("mistral:7b", pg.inner_text("#details-side"))
        self.assertIn("mistral:7b", pg.inner_text("#details-main .timeline"))


@harness
class FirefoxDetailsStaysTest(DetailsStays, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitDetailsStaysTest(DetailsStays, Dashboard, unittest.TestCase):
    engine = "webkit"


ARRIVE = """n => addAlert({ uid: 'u' + n, ts: Date.now() / 1000, severity: 'medium', source: 'refused_access',
  title: 'Invented alert ' + n, detail: 'Made up.' }, true)"""
BOX = "input[aria-label='Search alerts']"


class AlertSearch:
    """The alert filters stay where they are while the list under them changes."""

    def open_alerts(self) -> None:
        pg = self.page
        pg.evaluate("showTab('alerts')")
        pg.evaluate(ARRIVE, 1)
        pg.click("details.all-alerts > summary")
        pg.click(BOX)

    def test_typing_goes_on_after_a_pause_and_when_an_alert_arrives(self):
        pg = self.page
        self.open_alerts()
        pg.keyboard.type("Inv")
        pg.wait_for_timeout(500)
        pg.keyboard.type("ented")
        pg.evaluate(ARRIVE, 2)
        pg.keyboard.type(" st 3")
        pg.wait_for_timeout(500)
        self.assertEqual(pg.evaluate("[currentTab, document.activeElement.value, AL.filter.q]"), ["alerts", "Invented st 3", "Invented st 3"])

    def test_the_list_follows_the_filters(self):
        pg = self.page
        self.open_alerts()
        pg.evaluate(ARRIVE, 2)
        pg.keyboard.type("alert 2")
        pg.wait_for_timeout(500)
        self.assertEqual(pg.locator("details.all-alerts .alert .t").all_inner_texts(), ["Invented alert 2"])
        pg.select_option("select[aria-label='Lowest severity']", "high")
        self.assertIn("Nothing matches these filters.", pg.inner_text("details.all-alerts"))
        self.assertTrue(pg.evaluate("document.querySelector('details.all-alerts').open"))


@harness
class FirefoxAlertSearchTest(AlertSearch, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitAlertSearchTest(AlertSearch, Dashboard, unittest.TestCase):
    engine = "webkit"


EARLIER = """days => {
  const file = { type: 'file_created', id: 9999, ts: world.snapshot.ts - days * 86400, path: 'old/from_before.py', lines: 1, added: 1, removed: 0 };
  liveEvent(file); }"""


class EarlierSessions:
    """History from before this Lunete started is not called this session."""

    def test_what_is_from_before_is_said_to_be_from_the_last_7_days(self):
        pg = self.page
        tip = "[...document.querySelectorAll('.stat')].map(s => TIPS.get(s).body).join(' ')"
        self.assertIn("Files created this session.", pg.evaluate(tip))
        pg.evaluate(EARLIER, 3)
        self.assertIn("Files created in the last 7 days.", pg.evaluate(tip))
        pg.evaluate("openDetails({ kind: 'file', path: 'old/from_before.py', src: 'live' })")
        text = pg.inner_text("#details-main").lower()
        self.assertIn("in the last 7 days", text)
        self.assertNotIn("this session", text)


@harness
class FirefoxEarlierSessionsTest(EarlierSessions, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitEarlierSessionsTest(EarlierSessions, Dashboard, unittest.TestCase):
    engine = "webkit"


UNREAD = "unread().length"


class SeenEverywhere:
    """Mark seen in one tab, and the others stop asking."""

    def two_tabs(self, together: bool):
        uid = "seen-together" if together else "seen-apart"  # the class's Lunete keeps what was seen
        first = self.browser.new_context()
        self.addCleanup(first.close)
        second = first if together else self.browser.new_context()
        if not together:
            self.addCleanup(second.close)
        tabs = []
        for ctx in (first, second):
            tab = ctx.new_page()
            tab.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
            tab.goto(self.url)
            tab.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'")
            tabs.append(tab)
        self.page = tabs[0]
        self.pair()
        tabs[0].wait_for_function("() => OWNER.paired")
        for tab in tabs:
            tab.evaluate("""u => addAlert({ uid: u, ts: 1, severity: 'high', source: 'persistence',
              title: 'Invented item', detail: 'Made up.' }, true)""", uid)
            self.assertEqual(tab.evaluate(UNREAD), 1)
        return tabs

    def test_the_other_tab_of_this_browser_follows_at_once(self):
        a, b = self.two_tabs(together=True)
        a.evaluate("async () => ackAlerts(['seen-together'])")
        b.wait_for_function("() => unread().length === 0 && document.querySelector('#alerts-n').hidden", timeout=5000)

    def test_another_browser_follows_when_you_return_to_it(self):
        a, b = self.two_tabs(together=False)
        a.evaluate("async () => ackAlerts(['seen-apart'])")
        b.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        b.wait_for_function("() => unread().length === 0 && document.querySelector('#alerts-n').hidden", timeout=5000)


@harness
class FirefoxSeenTest(SeenEverywhere, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitSeenTest(SeenEverywhere, Dashboard, unittest.TestCase):
    engine = "webkit"


LOG_ROWS = "document.querySelectorAll('#log-slot .gate-row').length"


class OpenLog:
    """The Log follows what happens while it is open."""

    def open_log(self):
        self.pair("log")
        self.page.wait_for_function("() => LOG.state === 'ready'", timeout=15000)

    def deny(self, session: str) -> None:
        hook = FakeHook(self, session=session)
        self.wait_until(lambda: self.api("GET", "/api/gate")[1]["pending"])
        self.api("POST", "/api/gate/decide", {"id": self.api("GET", "/api/gate")[1]["pending"][0]["id"], "decision": "deny"})
        hook.wait()

    def wait_until(self, ready):
        end = time.time() + 15
        while not ready():
            self.assertLess(time.time(), end)
            time.sleep(0.1)

    def test_an_answered_command_appears_without_leaving_the_tab(self):
        self.open_log()
        before = self.page.evaluate(LOG_ROWS)
        self.deny("log-a")
        self.page.wait_for_function(f"n => {LOG_ROWS} === n + 1", arg=before, timeout=10000)

    def test_a_row_already_there_stays_and_its_day_is_named_after_midnight(self):
        self.deny("log-b")
        self.open_log()
        pg = self.page
        pg.evaluate("""() => { const t = document.querySelector('#log-slot time[datetime]'); window.first = t.closest('li');
          t.setAttribute('datetime', new Date(Date.now() - 86400e3).toISOString()); }""")
        self.deny("log-c")
        pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        pg.wait_for_function("() => window.first.querySelector('time').textContent.includes(',')", timeout=10000)
        self.assertTrue(pg.evaluate("window.first.isConnected"))


@harness
class FirefoxOpenLogTest(OpenLog, GateHarness, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitOpenLogTest(OpenLog, GateHarness, unittest.TestCase):
    engine = "webkit"


class TimelineDays:
    """A time from another day says which day."""

    def test_an_event_from_two_days_ago_names_the_day(self):
        pg = self.page
        pg.evaluate("""() => { detail.item = null; liveEvent({ type: 'file_created', id: 9998, ts: Date.now() / 1000 - 2 * 86400, path: 'old.py', lines: 1 });
          showTab('details'); }""")
        day = pg.evaluate("new Date(Date.now() - 2 * 86400e3).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })")
        self.assertIn(day, pg.inner_text("#details-main .trow time"))


@harness
class FirefoxTimelineDaysTest(TimelineDays, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitTimelineDaysTest(TimelineDays, Dashboard, unittest.TestCase):
    engine = "webkit"


class NodesOld:
    """Nodes says when what it shows could not be read again."""

    def test_states_that_could_not_be_read_again_are_called_old(self):
        pg = self.page
        pg.evaluate("showTab('nodes')")
        pg.wait_for_function("() => document.querySelector('#nodes-stamp').textContent.startsWith('services read')", timeout=15000)
        colour = "getComputedStyle(document.querySelector('#nodes-stamp')).color"
        usual = pg.evaluate(colour)
        self.expected_errors += ["503"]
        pg.route("**/api/nodes", lambda route: route.fulfill(status=503, body=""))
        pg.wait_for_function("() => document.querySelector('#nodes-stamp').textContent.includes(\"Couldn't refresh the nodes\")", timeout=20000)
        self.assertRegex(pg.inner_text("#nodes-stamp"), r"^Couldn't refresh the nodes\. What you see is from \d\d:\d\d( [AP]M)?\.$")
        self.assertNotEqual(pg.evaluate(colour), usual)  # it reads as a warning, not as the usual grey line
        pg.unroute("**/api/nodes")
        pg.wait_for_function("() => !document.querySelector('#nodes-stamp').textContent.includes(\"Couldn't\")", timeout=20000)


@harness
class FirefoxNodesOldTest(NodesOld, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitNodesOldTest(NodesOld, Dashboard, unittest.TestCase):
    engine = "webkit"


HERE = "[document.activeElement.textContent, document.activeElement.getAttribute('aria-current')]"


class SettingsFocus:
    """Choosing a section of Settings leaves the keyboard on its button."""

    def test_enter_on_a_section_keeps_the_focus_there(self):
        pg = self.page
        pg.evaluate("openSettings()")
        pg.wait_for_selector(".set-nav button")
        name = pg.locator(".set-nav button").nth(2).text_content()
        pg.locator(".set-nav button").nth(2).focus()
        pg.keyboard.press("Enter")
        self.assertEqual(pg.evaluate(HERE), [name, "true"])


@harness
class FirefoxSettingsFocusTest(SettingsFocus, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitSettingsFocusTest(SettingsFocus, Dashboard, unittest.TestCase):
    engine = "webkit"
