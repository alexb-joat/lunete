# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""End-to-end: the Log tab in real Firefox and WebKit, on a sample change log.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_log_e2e -v

The sample log is written the one way a log is written, through `ops.apply`, into the throwaway Lunete's personal
store: a change made on the page, a connector's change, an AI's refused attempt, a page change with a reason, and enough
plain changes for a second page. The tests run in name order: the first reads the log before any store exists, then
on an empty store; the next ones read the sample.
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_start_e2e import harness

ROWS = ("[...document.querySelectorAll('#log-slot .logrow')]"
        ".map(r => ({ seq: +r.dataset.seq, actor: r.querySelector('.mark').dataset.actor, text: r.innerText }))")
FOCUS = """() => { const a = document.activeElement, s = getComputedStyle(a);
  return { text: a.textContent.trim(), ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2 }; }"""


def write_sample(data):
    """The sample log, in DATA/graph/personal.db. Returns the seqs of the four named changes."""
    from lunete import graph, ops
    from lunete.ids import item_uuid5, uuid7
    path = data / "graph" / "personal.db"
    store = graph.Store.open(path) if path.exists() else graph.Store.create(path, "personal")

    def apply(kind, target, patch, channel, reason=None):
        return ops.apply(store, ops.make(store, kind, target, patch, reason=reason), channel)

    for i in range(50):  # older changes, so the newest ones fill more than one page
        assert apply("item.create", str(uuid7()), {"kind": "task", "title": f"Old task {i + 1}"}, "cli")["ok"]
    task = str(uuid7())
    named = {"page": apply("item.create", task, {"kind": "task", "title": "Fix the cart total", "status": "todo"}, "page",
                           reason="A customer saw the wrong price")["seq"]}
    named["connector"] = apply("item.create", str(item_uuid5(store.org, "git", "a1b2c3d")),
                               {"kind": "commit", "title": "a1b2c3d", "source": "git", "external_id": "a1b2c3d"},
                               "connector:git")["seq"]
    named["ai"] = apply("item.update", task, {"title": "AI's own title"}, "agent")["seq"]
    named["reason"] = apply("item.status", task, {"from": "todo", "to": "done"}, "page", reason="Tests pass on main")["seq"]
    store.close()
    return named


@harness
class LogTab(Dashboard):
    def open_log(self):
        self.page.click("#tab-log")
        self.page.wait_for_function("() => !document.querySelector('#log-slot [role=status]')?.textContent.startsWith('Reading')",
                                    timeout=10000)

    def test_1_empty_without_a_store_and_on_an_empty_store(self):
        self.open_log()
        self.shows("Nothing has changed yet.")
        from lunete import graph
        graph.Store.create(self.data / "graph" / "personal.db", "personal").close()
        self.page.click("#log-slot .seg button[data-v='ai']")
        self.shows("No changes by an AI.")
        self.page.click("#log-slot .seg button[data-v='']")
        self.shows("Nothing has changed yet.")
        self.assertEqual(self.page.evaluate(ROWS), [])

    def test_2_rows_render_newest_first_with_who_what_why_and_when(self):
        named = write_sample(self.data)
        self.open_log()
        rows = self.page.evaluate(ROWS)
        self.assertEqual(len(rows), 50)
        self.assertEqual([r["seq"] for r in rows], sorted((r["seq"] for r in rows), reverse=True))
        by = {r["seq"]: r for r in rows}
        self.assertEqual(by[named["page"]]["actor"], "person")
        self.assertIn("Created task “Fix the cart total”", by[named["page"]]["text"])
        self.assertIn("Why: A customer saw the wrong price", by[named["page"]]["text"])
        self.assertEqual(by[named["connector"]]["actor"], "connector")
        ai = by[named["ai"]]
        self.assertEqual(ai["actor"], "ai")
        self.assertIn("Refused: an AI can't change items on its own yet", ai["text"])
        self.assertIn("Tried to change “Fix the cart total”", ai["text"])  # in words, not the operation's name
        self.assertNotIn("AI's own title", self.page.inner_text("#log-slot"))
        self.assertRegex(self.page.inner_text(f"#log-slot .logrow[data-seq='{named['reason']}'] time"), r"^\d\d:\d\d$")
        # the second page
        self.page.click("text=Show older changes")
        self.page.wait_for_function("() => document.querySelectorAll('#log-slot .logrow').length > 50", timeout=10000)
        rows = self.page.evaluate(ROWS)
        self.assertEqual([r["seq"] for r in rows], list(range(max(named.values()), 0, -1)))
        self.assertFalse(self.page.is_visible("text=Show older changes"))

    def test_3_filters_by_person_ai_and_connector(self):
        write_sample(self.data)
        self.open_log()
        for v, actor in (("ai", "ai"), ("connector", "connector"), ("person", "person")):
            self.page.click(f"#log-slot .seg button[data-v='{v}']")
            self.page.wait_for_function("a => { const r = [...document.querySelectorAll('#log-slot .logrow')];"
                                        " return r.length && r.every(x => x.querySelector('.mark').dataset.actor === a); }",
                                        arg=actor, timeout=10000)
            self.assertEqual(self.page.get_attribute(f"#log-slot .seg button[data-v='{v}']", "aria-pressed"), "true")
        self.page.click("#log-slot .seg button[data-v='']")
        self.page.wait_for_function("() => new Set([...document.querySelectorAll('#log-slot .mark')].map(m => m.dataset.actor)).size === 3",
                                    timeout=10000)

    def test_4_the_keyboard_reaches_every_control_with_a_visible_ring(self):
        write_sample(self.data)
        self.open_log()
        self.page.focus("#tab-log")
        want = ["Everyone", "People", "AI", "Connectors", "Show older changes"]
        seen = []
        for _ in range(80):
            self.page.keyboard.press("Tab")
            f = self.page.evaluate(FOCUS)
            if f["text"] in want and f["text"] not in [s["text"] for s in seen]:
                seen.append(f)
            if len(seen) == len(want):
                break
        self.assertEqual([s["text"] for s in seen], want)
        self.assertTrue(all(s["ring"] for s in seen), seen)
        # a filter picked with the keyboard keeps the focus on it after the list redraws
        self.page.focus("#log-slot .seg button[data-v='ai']")
        self.page.keyboard.press("Enter")
        self.page.wait_for_function("() => document.querySelector('#log-slot .logrow .mark')?.dataset.actor === 'ai'", timeout=10000)
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.v"), "ai")


    def test_5_show_older_hands_focus_to_the_new_rows_and_a_failed_page_keeps_the_rows(self):
        write_sample(self.data)
        self.open_log()
        self.page.focus("#log-slot .log-more button")
        self.page.keyboard.press("Enter")
        self.page.wait_for_function("() => document.querySelectorAll('#log-slot .logrow').length > 50", timeout=10000)
        first_older = self.page.evaluate(ROWS)[50]["seq"]
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.seq"), str(first_older))
        # the next older page fails: the rows stay, the error sits under them, and its retry asks for that page again
        fail = lambda url: "/api/log" in url and "before=" in url
        self.page.route(fail, lambda route: route.fulfill(status=500, content_type="application/json",
                                                          body='{"error": "the disk is full"}'))
        self.page.evaluate("loadLog(false)")
        self.page.wait_for_function("() => document.querySelectorAll('#log-slot .logrow').length === 50", timeout=10000)
        self.page.focus("#log-slot .log-more button")
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector("#log-slot [role=alert]", timeout=10000)
        self.assertIn("Couldn't read older changes: the disk is full", self.page.inner_text("#log-slot [role=alert]"))
        self.assertEqual(len(self.page.evaluate(ROWS)), 50)
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "Try again")
        self.page.unroute(fail)
        self.page.keyboard.press("Enter")
        self.page.wait_for_function("() => document.querySelectorAll('#log-slot .logrow').length > 50", timeout=10000)
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.seq"), str(first_older))
        # WebKit logs the 500 this test made up; that one line is expected, any other error still fails the test
        self.errors[:] = [e for e in self.errors if "status of 500" not in e]

    def test_6_a_long_ai_name_wraps_inside_a_320_px_phone(self):
        self.page.set_viewport_size({"width": 320, "height": 640})
        self.open_log()
        self.page.evaluate("""() => {
          LOG.rows = [{ seq: 1, at: Date.now(), kind: "refusal", refused: true, what: "tried to change “Fix the cart total”",
            who: { kind: "ai", name: "Claude Code (subagent)", model: "claude-sonnet-5-5-with-a-very-long-deployment-name-x" },
            refused_because: "an AI can't change items on its own yet" }];
          LOG.next = null; LOG.state = "ready"; renderLog(); }""")
        wide = self.page.evaluate("() => ({ page: document.documentElement.scrollWidth, view: innerWidth,"
                                  " chip: document.querySelector('#log-slot .logrow .mark').getBoundingClientRect().right })")
        self.assertLessEqual(wide["page"], wide["view"], wide)
        self.assertLessEqual(wide["chip"], wide["view"], wide)


class FirefoxLogTest(LogTab, unittest.TestCase):
    engine = "firefox"


class WebKitLogTest(LogTab, unittest.TestCase):
    engine = "webkit"
