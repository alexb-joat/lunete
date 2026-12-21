# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the Dashboard tab in real Firefox and WebKit, against the Nodes fixture (tests/e2e/fixture_server.py).

Off by default, like the other browser tests:

    LUNETE_E2E=1 python -m unittest tests.e2e.test_dashboard_e2e -v

`systemctl` is a fake, so stopping a unit here changes nothing on this machine. The states the fixture can't make
(slow, no data, an empty lane, a failed read, long names) come from a fixed /api/dashboard answer the test serves.
"""

from __future__ import annotations

import json
import math
import subprocess
import time
import unittest

from tests.e2e.test_e2e import ENABLED, close_first_visit
from tests.e2e.test_nodes_e2e import NodesPage

NOW = int(time.time())  # so "last OK" reads as minutes ago


def row(rid, name, state, word, *, numbers=(), more=(), reason="", last_ok=None, points=0):
    nums = [{"label": lbl, "value": v, "unit": u, "text": f"{v} {u}".strip()} for lbl, v, u in numbers]
    line = [[NOW - 10 * (points - 1 - i), round(40 + 8 * math.sin(i / 25) + (i % 5), 1)] for i in range(points)]
    trend = {"label": nums[0]["label"], "unit": nums[0]["unit"], "points": line} if nums and points else None
    return {"id": rid, "name": name, "role": "a tool", "state": state, "word": word, "reason": reason, "last_ok": last_ok,
            "numbers": nums, "more": [{"label": lbl, "value": v, "unit": u, "text": f"{v} {u}".strip()} for lbl, v, u in more],
            "trend": trend, "open": {"view": "nodes", "id": rid}}


FIXED = {"read_at": NOW, "interval": 10, "window": 3600, "note": "", "age": 0, "error": "", "lanes": [
    {"id": "computer", "title": "On this computer", "empty": "", "rows": [
        row("trioditis", "Trioditis", "down", "down",
            numbers=[("requests, last hour", 1204, ""), ("errors, last hour", 31, ""), ("memory", 45.2, "MB")],
            more=[("restarts", 3, "")], reason="trioditis.service: failed", last_ok=NOW - 240, points=360),
        row("ollama", "Ollama", "slow", "slow", numbers=[("memory", 5120.5, "MB")],
            reason="ollama.service: restarting after a failure", last_ok=NOW - 20, points=30),
        row("euboulia", "Euboulia", "nodata", "no data"),
        row("ninshubur", "Ninshubur with a name long enough to run past its column on any screen", "ok", "ok",
            numbers=[("pages read in the last hour by every recipe", 123456789, ""), ("memory", 99999.9, "MB"), ("CPU", 100.0, "%")], points=1),
    ]},
    {"id": "tools", "title": "Agents' tools", "empty": "Nothing yet: Claude Code's tool calls show here once a session runs.", "rows": []},
]}

TOOL_ROWS = [  # what board.AgentTools gives: no detail page to open, and a server that never answered says so
    {**row("claude-code", "Claude Code tools", "ok", "ok", numbers=[("calls, last hour", 212, ""), ("failed, last hour", 9, ""),
                                                                   ("median wait", 1.4, "s")], last_ok=NOW - 5, points=120), "open": None},
    {**row("mcp:lunete", "lunete (MCP)", "down", "down", numbers=[("calls, last hour", 3, ""), ("failed, last hour", 3, ""),
                                                               ("median wait", 0.2, "s")], reason="its last 3 calls failed", points=6),
     "open": None, "never": "no call has worked in the last hour"},
]
OUTSIDE_ROWS = [  # what board.Outside gives: providers, the Claude plan, then GitHub Actions when runs.remote_repos is set
    {**row("provider:anthropic", "anthropic", "slow", "slow", numbers=[("calls, last hour", 41, ""), ("errors, last hour", 2, ""),
                                                                       ("spent today", 0.43, "USD")], more=[("spent this month", 12.5, "USD")],
           reason="its last call failed (529)", last_ok=NOW - 70, points=90), "open": None},
    {**row("claude-plan", "Claude plan", "ok", "ok", numbers=[("turns, 5-h window", 322, ""), ("resets in", 281, "min"),
                                                             ("turns, this week", 2888, "")], last_ok=NOW, points=200), "open": None},
]
CI_ROWS = [
    {**row("ci:trioditis", "trioditis CI", "down", "down", numbers=[("failed, last 5 runs", 2, ""), ("running now", 1, ""),
                                                                   ("last run on main took", 6, "min")],
           reason="the last run on main failed (CodeQL)", last_ok=NOW - 7200, points=40), "open": None},
]
WITH_TOOLS = {**FIXED, "lanes": [FIXED["lanes"][0], {**FIXED["lanes"][1], "rows": TOOL_ROWS},
                                 {"id": "outside", "title": "Outside services", "empty": "", "rows": OUTSIDE_ROWS + CI_ROWS}]}


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (and install requirements-e2e.txt) to run the browser tests")
class DashboardTab:
    engine = ""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.fx = NodesPage.start_fixture("up")
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, cls.engine).launch()

    @classmethod
    def tearDownClass(cls):
        for close in (lambda: cls.browser.close(), lambda: cls.pw.stop()):
            try:
                close()
            except Exception:  # noqa: S110 -- teardown: the browser may never have started
                pass
        fx = getattr(cls, "fx", None)
        if fx:
            fx["proc"].terminate()
            try:
                fx["proc"].wait(timeout=10)
            except subprocess.TimeoutExpired:
                fx["proc"].kill()
            for stream in (fx["proc"].stdout, fx["proc"].stderr):
                stream.close()

    def setUp(self):
        self.errors, self.offsite, self.expected_errors = [], [], []
        self.open_page(1360)

    def open_page(self, width: int, height: int = 900) -> None:
        self.page = self.browser.new_page(viewport={"width": width, "height": height})
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        self.page.on("request", lambda r: r.url.startswith((self.fx["url"].rstrip("/"), "data:", "blob:")) or self.offsite.append(r.url))
        self.page.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")

    def tearDown(self):
        errors = list(self.errors)
        self.page.close()
        self.assertEqual([e for e in errors if not any(w in e for w in self.expected_errors)], [], "console errors or CSP violations")
        self.assertEqual(self.offsite, [], "requests that left Lunete's own origin")

    def open_dashboard(self, *, paired=False) -> None:
        """Open Lunete on Activity, then press 8: the Dashboard is the eighth tab, so no older key moved."""
        pg = self.page
        pg.goto(self.fx["url"])
        pg.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)
        close_first_visit(pg)
        if paired:
            from lunete.auth import issue_pair_code
            pg.evaluate("async c => OWNER.accept(await OWNER.post('/api/pair', {code: c}))", issue_pair_code(self.fx["home"]))
        pg.evaluate("localStorage.removeItem('lunete.nodes.open')")
        pg.locator("body").press("8")
        pg.wait_for_selector("#view-dashboard:not([hidden])")

    def rows(self) -> list[dict]:
        return self.page.evaluate("""() => [...document.querySelectorAll('#dashboard-slot .db-row')].map(b => ({
            id: b.dataset.id, name: b.querySelector('.name').textContent, word: b.querySelector('.word').textContent,
            state: b.className.replace('db-row', '').trim(), nums: b.querySelectorAll('.n').length,
            why: b.querySelector('.why')?.textContent || '', mark: !!b.querySelector('.mk svg')}))""")

    def serve_fixed(self, answer: dict | None, status: int = 200) -> None:
        body = json.dumps(answer or {})
        self.page.route("**/api/dashboard", lambda route: route.fulfill(status=status, content_type="application/json", body=body))

    # ------------------------------------------------------------- the live fixture

    def test_key_8_opens_the_dashboard_with_a_row_per_program(self):
        self.open_dashboard()
        pg = self.page
        self.assertEqual(pg.locator("#tab-dashboard").get_attribute("aria-selected"), "true")
        self.assertEqual(pg.locator('#nav [role="tab"]').nth(7).get_attribute("id"), "tab-dashboard")
        pg.wait_for_selector("#dashboard-slot .db-row")
        api = json.loads(pg.evaluate("fetch('/api/dashboard').then(r => r.text())"))
        want = [r["name"] for r in api["lanes"][0]["rows"]]
        got = self.rows()
        self.assertEqual([r["name"] for r in got], want)
        self.assertIn("Trioditis", want)
        for r in got:
            self.assertIn(r["word"], ("ok", "slow", "down", "no data"), r)
            self.assertTrue(r["mark"], f"{r['name']}: no status mark")
            self.assertLessEqual(r["nums"], 3)
        self.assertEqual(pg.locator(".db-lane h3").first.inner_text().strip().lower(), "on this computer")
        self.assertRegex(pg.locator("#db-count").inner_text(), r"OK|need")
        self.assertIn("a new reading every 10 s", pg.locator("#db-stamp").inner_text())

    def test_enter_on_a_row_opens_its_card_on_nodes(self):
        self.open_dashboard()
        pg = self.page
        pg.wait_for_selector('.db-row[data-id="trioditis"]')
        for _ in range(40):  # keyboard only: Tab until the Trioditis row has focus
            pg.keyboard.press("Tab")
            if pg.evaluate("document.activeElement.dataset.id") == "trioditis":
                break
        self.assertEqual(pg.evaluate("document.activeElement.dataset.id"), "trioditis")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#view-nodes:not([hidden])")
        pg.wait_for_selector('.nd[data-id="trioditis"].open')
        pg.wait_for_function("() => document.activeElement?.closest('.nd')?.dataset.id === 'trioditis'")

    def test_stopping_a_service_turns_its_row_down_within_about_ten_seconds(self):
        self.open_dashboard(paired=True)
        pg = self.page
        state = lambda: pg.evaluate("document.querySelector('.db-row[data-id=\"trioditis\"]')?.className || ''")  # noqa: E731
        pg.wait_for_function("() => document.querySelector('.db-row[data-id=\"trioditis\"]')?.classList.contains('ok')")
        pg.evaluate("""async () => {
            const ask = {node: 'trioditis', service: 'trioditis-service', action: 'stop'};
            const p = await OWNER.post('/api/nodes/switch', ask);
            await OWNER.post('/api/nodes/switch', {...ask, token: p.token});
        }""")
        stopped = time.monotonic()
        try:
            pg.wait_for_function("() => document.querySelector('.db-row[data-id=\"trioditis\"]')?.classList.contains('down')", timeout=13000)
        finally:
            took = time.monotonic() - stopped
            print(f"\n{self.engine}: row turned down {took:.1f} s after the stop")
        self.assertIn("down", state())
        self.assertLessEqual(took, 11.5, "a reading every 10 s, and the page asks just after each one")
        why = pg.locator('.db-row[data-id="trioditis"] .why').inner_text()
        self.assertIn("last OK", why)
        pg.evaluate("""async () => {
            const ask = {node: 'trioditis', service: 'trioditis-service', action: 'start'};
            const p = await OWNER.post('/api/nodes/switch', ask);
            await OWNER.post('/api/nodes/switch', {...ask, token: p.token});
        }""")

    def test_phone_width_has_no_sideways_scroll(self):
        self.page.close()
        self.open_page(390, 844)
        self.serve_fixed(FIXED)
        self.open_dashboard()
        pg = self.page
        pg.wait_for_selector("#dashboard-slot .db-row")
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), pg.evaluate("document.documentElement.clientWidth"))
        wide = pg.evaluate("[...document.querySelectorAll('.db-row')].filter(b => b.getBoundingClientRect().right > innerWidth).length")
        self.assertEqual(wide, 0)

    # ------------------------------------------------------------- fixed answers: every state

    def test_every_state_reads_in_words_with_its_reason_and_last_ok(self):
        self.serve_fixed(FIXED)
        self.open_dashboard()
        pg = self.page
        pg.wait_for_selector("#dashboard-slot .db-row")
        by = {r["id"]: r for r in self.rows()}
        self.assertEqual({k: (v["word"], v["state"]) for k, v in by.items()},
                         {"trioditis": ("down", "down"), "ollama": ("slow", "slow"), "euboulia": ("no data", "nodata"), "ninshubur": ("ok", "ok")})
        self.assertIn("trioditis.service: failed", by["trioditis"]["why"])
        self.assertIn("last OK", by["trioditis"]["why"])
        self.assertEqual(by["ninshubur"]["why"], "", "an OK row stays quiet")
        texts = pg.locator(".db-row").all_inner_texts()
        self.assertFalse([t for t in texts if "null" in t or "undefined" in t], texts)
        self.assertEqual(by["trioditis"]["nums"], 3, "the fourth number goes to the tooltip")
        self.assertEqual(pg.locator("#db-count").inner_text(), "2 need a look, of 4")
        self.assertEqual(pg.locator(".db-lane-head .sum").first.inner_text(), "2 need a look")
        self.assertIn("Claude Code's tool calls", pg.locator(".db-empty").inner_text())
        # the long name and the big numbers stay inside their row
        over = pg.evaluate("""() => { const b = document.querySelector('.db-row[data-id="ninshubur"]'), r = b.getBoundingClientRect();
            return [...b.querySelectorAll('.name, .n, .spark')].filter(e => e.getBoundingClientRect().right > r.right + 0.5).length; }""")
        self.assertEqual(over, 0)
        label = pg.locator('.db-row[data-id="trioditis"] .spark').get_attribute("aria-label")
        self.assertRegex(label, r"^requests, last hour, last 60 min: from \d+ to \d+")
        pg.locator('.db-row[data-id="trioditis"]').hover()
        pg.wait_for_selector("#tip.on")
        self.assertIn("restarts: 3", pg.locator("#tip").inner_text())

    def test_agents_tools_rows_say_why_and_open_nothing(self):
        self.serve_fixed(WITH_TOOLS)
        self.open_dashboard()
        pg = self.page
        pg.wait_for_selector('.db-row[data-id="mcp:lunete"]')
        by = {r["id"]: r for r in self.rows()}
        self.assertEqual((by["mcp:lunete"]["word"], by["claude-code"]["word"]), ("down", "ok"))
        self.assertIn("its last 3 calls failed", by["mcp:lunete"]["why"])
        self.assertIn("no call has worked in the last hour", by["mcp:lunete"]["why"])
        self.assertEqual(by["claude-code"]["nums"], 3)
        self.assertEqual(pg.locator(".db-lane-head .sum").nth(1).inner_text(), "1 needs a look")
        b = pg.locator('.db-row[data-id="mcp:lunete"]')
        self.assertEqual(b.get_attribute("aria-disabled"), "true")
        b.focus()
        b.press("Enter")
        b.hover()
        pg.wait_for_selector("#tip.on")
        self.assertNotIn("open its card", pg.locator("#tip").inner_text())
        self.assertEqual(pg.locator("#tab-dashboard").get_attribute("aria-selected"), "true", "a tool row has no card to open")
        texts = pg.locator(".db-row").all_inner_texts()
        self.assertFalse([t for t in texts if "null" in t or "undefined" in t], texts)

    def test_outside_services_say_why_a_provider_or_ci_needs_a_look(self):
        self.serve_fixed(WITH_TOOLS)
        self.open_dashboard()
        pg = self.page
        pg.wait_for_selector('.db-row[data-id="ci:trioditis"]')
        by = {r["id"]: r for r in self.rows()}
        self.assertEqual({k: by[k]["word"] for k in ("provider:anthropic", "claude-plan", "ci:trioditis")},
                         {"provider:anthropic": "slow", "claude-plan": "ok", "ci:trioditis": "down"})
        self.assertIn("its last call failed (529)", by["provider:anthropic"]["why"])
        self.assertIn("the last run on main failed (CodeQL)", by["ci:trioditis"]["why"])
        self.assertEqual(by["claude-plan"]["why"], "")
        self.assertEqual(pg.locator(".db-lane-head .sum").nth(2).inner_text(), "2 need a look")
        self.assertIn("281", pg.locator('.db-row[data-id="claude-plan"]').inner_text())

    def test_a_failed_read_says_so_and_recovers(self):
        self.expected_errors = ["500", "Internal Server Error"]
        self.serve_fixed(None, status=500)
        self.open_dashboard()
        pg = self.page
        msg = pg.locator("#dashboard-slot .db-msg.warn")
        msg.wait_for()
        self.assertIn("Couldn't read the dashboard (HTTP 500)", msg.inner_text())
        pg.unroute("**/api/dashboard")
        self.serve_fixed(FIXED)
        msg.get_by_role("button", name="Try now").click()
        pg.wait_for_selector("#dashboard-slot .db-row")
        self.assertEqual(pg.locator("#dashboard-slot .db-msg.warn").count(), 0)


class FirefoxDashboardTest(DashboardTab, unittest.TestCase):
    engine = "firefox"


class WebKitDashboardTest(DashboardTab, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
