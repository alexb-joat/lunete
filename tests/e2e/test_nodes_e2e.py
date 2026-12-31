# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the Nodes page in real Firefox and WebKit, against a Lunete with fixed state (tests/e2e/fixture_server.py).

Off by default, like the other browser tests:

    LUNETE_E2E=1 python -m unittest discover -s tests/e2e -t . -v

`systemctl` is a fake and the ports are a table, so nothing here reads or changes this machine. The one real server besides
Lunete is a stub Ninshubur that allows framing by Lunete only. Each test fails on a console error, a CSP violation, or a
request that leaves Lunete's own origin (the stub's origin is allowed only in the tests that frame it).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from tests.e2e.test_e2e import ENABLED, ROOT, close_first_visit, free_port

EDGE_CHECK = """() => {
  const st = document.querySelector('.nodes-stage').getBoundingClientRect();
  const boxes = [...document.querySelectorAll('.nd')].map(n => { const r = n.getBoundingClientRect();
    return { id: n.dataset.id, x: r.left - st.left, y: r.top - st.top, w: r.width, h: r.height, circle: !n.classList.contains('open') }; });
  const away = (p, b) => {
    if (b.circle) return Math.abs(Math.hypot(p[0] - (b.x + b.w / 2), p[1] - (b.y + b.h / 2)) - b.w / 2);
    const dx = Math.max(b.x - p[0], 0, p[0] - (b.x + b.w)), dy = Math.max(b.y - p[1], 0, p[1] - (b.y + b.h));
    return dx || dy ? Math.hypot(dx, dy) : Math.min(p[0] - b.x, b.x + b.w - p[0], p[1] - b.y, b.y + b.h - p[1]);
  };
  const out = [];
  for (const path of document.querySelectorAll('.nodes-lines path:not(.fillit)')) {
    const n = path.getAttribute('d').match(/-?\\d+(\\.\\d+)?/g).map(Number);
    for (const p of [[n[0], n[1]], [n[n.length - 2], n[n.length - 1]]]) {
      const best = boxes.map(b => [away(p, b), b.id]).sort((a, b) => a[0] - b[0])[0];
      out.push({ end: p.map(Math.round), node: best[1], off: Math.round(best[0] * 10) / 10 });
    }
  }
  return out;
}"""


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (and install requirements-e2e.txt) to run the browser tests")
class NodesPage:
    """Mixin: a browser per class and two fixture servers (Ninshubur's stub up, and Ninshubur's page not running)."""
    engine = ""

    @classmethod
    def start_fixture(cls, ninshubur: str) -> dict:
        tmp = Path(tempfile.mkdtemp(prefix=f"lunete-nodes-{ninshubur}-"))
        port = free_port()
        proc = subprocess.Popen(
            [sys.executable, "-m", "tests.e2e.fixture_server", "--home", str(tmp), "--port", str(port),
             "--ninshubur-port", str(free_port()), "--ninshubur", ninshubur],
            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        first = proc.stdout.readline()
        info = json.loads(first) if first.strip() else {}
        if not info.get("ready"):
            proc.kill()
            raise RuntimeError("the fixture server did not start: " + proc.stderr.read()[-500:])
        deadline = time.time() + 15
        while True:
            try:
                urllib.request.urlopen(info["url"] + "api/nodes", timeout=2).read()
                break
            except OSError:
                if time.time() > deadline:
                    proc.kill()
                    raise RuntimeError("the fixture server did not answer") from None
                time.sleep(0.2)
        return {"proc": proc, "home": tmp, "url": info["url"], "ninshubur": info["ninshubur"], "log": tmp / "systemctl-changes.log"}

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.up, cls.down = cls.start_fixture("up"), cls.start_fixture("down")
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, cls.engine).launch()

    @classmethod
    def tearDownClass(cls):
        for close in (lambda: cls.browser.close(), lambda: cls.pw.stop()):
            try:
                close()
            except Exception:  # noqa: S110 -- teardown: the browser may never have started
                pass
        for fx in (getattr(cls, "up", None), getattr(cls, "down", None)):
            if fx:
                fx["proc"].terminate()
                try:
                    fx["proc"].wait(timeout=10)
                except subprocess.TimeoutExpired:
                    fx["proc"].kill()
                for stream in (fx["proc"].stdout, fx["proc"].stderr):
                    stream.close()

    # ------------------------------------------------------------- per test

    def setUp(self):
        self.errors, self.offsite, self.expected_errors, self.fx = [], [], [], self.up
        self.allowed = []
        self.page = self.browser.new_page(viewport={"width": 1360, "height": 1000})
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        self.page.on("request", lambda r: r.url.startswith((self.fx["url"].rstrip("/"), "data:", "blob:", *self.allowed)) or self.offsite.append(r.url))
        self.page.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")

    def tearDown(self):
        errors = list(self.errors)  # what the page said while the test ran: closing it cuts a poll short, and WebKit words that as an error
        self.page.close()
        self.errors = errors
        self.errors = [e for e in self.errors if not any(want in e for want in self.expected_errors)]
        self.assertEqual(self.errors, [], "console errors or CSP violations")
        self.assertEqual(self.offsite, [], "requests that left the dashboard's own origin")

    def changes(self) -> list[str]:
        """Every start or stop the fake systemctl was asked for, in order."""
        log = self.fx["log"]
        return log.read_text().splitlines() if log.exists() else []

    def open_nodes(self, fx=None, *, paired=True, hash="nodes") -> None:
        """Open the Nodes view the way a person arrives: the page's own #nodes address, paired like `lunete pair` does."""
        from lunete.auth import issue_pair_code
        self.fx = fx or self.up
        pg = self.page
        pg.goto(self.fx["url"])
        pg.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)
        close_first_visit(pg)  # returns once the settings are in: the start of the page may still run
        if paired:
            pg.evaluate("async c => OWNER.accept(await OWNER.post('/api/pair', {code: c}))", issue_pair_code(self.fx["home"]))
        pg.evaluate("localStorage.removeItem('lunete.tab'); localStorage.removeItem('lunete.nodes.open')")
        pg.goto(f"{self.fx['url']}#{hash}")
        pg.wait_for_selector(".nd .nd-toggle, .nodes-down, iframe.nodes-frame")  # the first read has answered, so the reload doesn't cut it off
        pg.reload()
        pg.wait_for_function("() => localStorage.getItem('lunete.tab') !== null", timeout=15000)
        if hash == "nodes":
            pg.wait_for_selector(".nd .nd-toggle")
            self.settle()

    def settle(self) -> None:
        """Wait until nothing on the map is moving (three frames with every card and circle where it was, and no move left to run)."""
        self.page.evaluate("""() => new Promise(done => {
            const snap = () => [...document.querySelectorAll('.nd')].map(n => {
                const r = n.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].join(); }).join('|');
            const going = () => document.getAnimations().some(a => a.playState === 'running' && a.effect.target.closest('.nodes-stage'));
            let last = snap(), still = 0;
            const tick = () => { const now = snap(); still = now === last && !going() ? still + 1 : 0; last = now;
                still >= 3 ? done() : requestAnimationFrame(tick); };
            requestAnimationFrame(tick);
        })""")

    def wait_checked(self, key: str, want: str) -> None:
        self.page.wait_for_function("([k, w]) => document.querySelector(`.sw[data-key='${k}']`)?.getAttribute('aria-checked') === w", arg=[key, want])

    def node(self, node_id: str):
        return self.page.locator(f'.nd[data-id="{node_id}"]')

    def toggle(self, node_id: str):
        return self.node(node_id).locator(".nd-toggle")

    def is_open(self, node_id: str) -> bool:
        return self.toggle(node_id).get_attribute("aria-expanded") == "true"

    def pair_and_switch(self, node_id: str, key: str):
        self.open_nodes()
        self.toggle(node_id).click()
        self.settle()
        return self.node(node_id).locator(f'.sw[data-key="{key}"]')

    # ------------------------------------------------------------- the circles

    def test_every_node_is_a_circle_with_its_state_and_every_link_is_drawn(self):
        self.open_nodes()
        names = self.page.locator(".nd .nd-toggle .nm").all_inner_texts()
        self.assertEqual(sorted(names), sorted(["Ninshubur", "Euboulia", "Lunete", "Trioditis", "Ollama", "Public web", "Claude Code", "Cloud models"]))
        for node_id in ("ninshubur", "euboulia", "lunete", "trioditis", "ollama", "web", "claude-code", "cloud"):
            toggle = self.toggle(node_id)
            self.assertEqual(toggle.get_attribute("aria-expanded"), "false", node_id)
            self.assertEqual(toggle.evaluate("b => b.tagName"), "BUTTON")
            self.assertTrue(toggle.locator(".state .mk").count(), f"{node_id}: no state mark")
            self.assertTrue(toggle.locator(".state").inner_text().strip(), f"{node_id}: no state word")
        self.assertEqual(self.node("ninshubur").locator(".state").inner_text().strip(), "needs a look")  # its explorer timer failed
        self.assertEqual(self.node("ollama").locator(".state").inner_text().strip(), "on")
        circle = self.node("ninshubur").bounding_box()
        self.assertAlmostEqual(circle["width"], circle["height"], delta=1)
        self.assertGreater(circle["width"], self.node("ollama").bounding_box()["width"], "Ninshubur is the larger circle in the middle")
        self.assertEqual(self.page.locator(".ln-label").count(), 9)
        self.assertEqual(self.page.locator(".nodes-lines path:not(.fillit)").count(), 9)
        shapes = self.page.evaluate("[...new Set([...document.querySelectorAll('.nodes-stage .nd .state .mk')].map(m => m.className))]")
        for want in ("on", "attention", "unknown"):
            self.assertTrue(any(want in s.split() for s in shapes), f"no {want} mark on the map: {shapes}")
        self.assertEqual(self.page.locator(".nd").count(), 8)

    def test_no_two_line_labels_cover_each_other_at_any_width_the_map_is_drawn(self):
        # From the circles layout's narrowest width (LIST_BELOW in nodes.js) up to a wide desktop, with circles and with every card open
        overlaps = """() => {
            const boxes = [...document.querySelectorAll('.ln-label')].map(el => { const r = el.getBoundingClientRect();
                return { t: el.textContent, l: r.left, t0: r.top, r: r.right, b: r.bottom }; });
            const out = [];
            for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
                const a = boxes[i], c = boxes[j];
                if (a.l < c.r && c.l < a.r && a.t0 < c.b && c.t0 < a.b) out.push(`"${a.t}" and "${c.t}"`);
            }
            return out;
        }"""
        self.open_nodes()
        gutter = 1360 - self.page.evaluate("document.querySelector('.nodes-stage').clientWidth")  # the page's padding around the map
        narrowest = 1120 + gutter
        for width in (narrowest, narrowest + 40, 1240 + gutter, 1280, 1366, 1440, 1600, 1920):
            self.page.set_viewport_size({"width": width, "height": 800})
            self.settle()
            self.assertFalse(self.page.evaluate("document.querySelector('.nodes-stage').classList.contains('list')"), f"{width} px is a map width")
            self.assertEqual(self.page.locator(".ln-label").count(), 9, width)
            self.assertEqual(self.page.evaluate(overlaps), [], f"labels that cover each other at {width} px with circles")
        for width in (narrowest, 1280, 1920):
            self.page.set_viewport_size({"width": width, "height": 800})
            self.page.get_by_role("button", name="Open all").click()
            self.settle()
            self.assertEqual(self.page.evaluate(overlaps), [], f"labels that cover each other at {width} px with every card open")
            self.page.get_by_role("button", name="Fold all").click()
            self.settle()

    def test_a_label_shows_where_its_link_was_found(self):
        self.open_nodes()
        label = self.page.locator('.ln-label[data-id="trioditis-lunete"]')
        label.hover()
        self.page.wait_for_selector("#tip.on")
        tip = self.page.locator("#tip").inner_text()
        self.assertIn("Found in", tip)
        self.assertIn("lunete/sources.py", tip)
        self.assertNotIn("/home/", tip)
        self.page.mouse.move(5, 5)
        self.page.wait_for_selector("#tip:not(.on)")
        label.focus()  # a keyboard visitor gets the same words
        self.page.wait_for_selector("#tip.on")
        self.assertIn("Found in", self.page.locator("#tip").inner_text())

    def test_a_click_opens_a_circle_into_its_card_and_a_second_click_folds_it(self):
        self.open_nodes()
        body = self.node("trioditis").locator(".nd-body")
        self.assertFalse(body.is_visible())
        self.toggle("trioditis").click()
        self.settle()
        self.assertTrue(self.is_open("trioditis"))
        self.assertTrue(body.is_visible())
        # a screen reader hears name and role as separate words, not "TrioditisLLM router"
        self.assertIn('button "Trioditis LLM router', self.toggle("trioditis").aria_snapshot())
        text = body.inner_text()
        self.assertIn("trioditis.service", text)
        self.assertIn("trioditis-refit.timer", text)
        self.assertEqual(self.node("trioditis").locator(".sw").count(), 2)  # a switch each
        self.toggle("trioditis").click()
        self.settle()
        self.assertFalse(self.is_open("trioditis"))
        self.assertFalse(body.is_visible())

    def test_enter_and_space_open_a_circle_and_escape_folds_it_with_focus_staying_on_the_node(self):
        self.open_nodes()
        pg = self.page
        self.toggle("ollama").focus()
        pg.keyboard.press("Enter")
        self.settle()
        self.assertTrue(self.is_open("ollama"))
        self.assertEqual(pg.evaluate("document.activeElement.closest('.nd')?.dataset.id"), "ollama", "focus stays on the node")
        pg.keyboard.press("Escape")
        self.settle()
        self.assertFalse(self.is_open("ollama"))
        self.assertEqual(pg.evaluate("document.activeElement === document.querySelector('.nd[data-id=ollama] .nd-toggle')"), True)
        pg.keyboard.press("Space")
        self.settle()
        self.assertTrue(self.is_open("ollama"))
        # from inside the card, Escape also folds it, and puts focus back on the node
        self.node("ollama").locator(".sw").focus()
        pg.keyboard.press("Escape")
        self.settle()
        self.assertFalse(self.is_open("ollama"))
        self.assertEqual(pg.evaluate("document.activeElement.closest('.nd')?.dataset.id"), "ollama")

    def test_a_new_reading_leaves_the_focus_where_it_is(self):
        self.open_nodes()
        pg, reads = self.page, []

        def later(route) -> None:
            answer = route.fetch().json()
            reads.append(1)
            for s in (s for n in answer["nodes"] for s in n["services"]):
                s["detail"] = f"running {len(reads)} min"
            route.fulfill(status=200, content_type="application/json", body=json.dumps(answer))

        pg.route("**/api/nodes", later)
        self.toggle("trioditis").click()
        self.settle()
        for part in (".nd-toggle", ".sw >> nth=0"):
            with self.subTest(part):
                self.node("trioditis").locator(part).focus()
                pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                pg.wait_for_function("n => document.querySelector('.nd[data-id=trioditis] .nd-svc').textContent.includes(`running ${n} min`)",
                                     arg=len(reads) + 1)
                self.assertTrue(self.node("trioditis").locator(part).evaluate("e => e === document.activeElement"))
        pg.unroute("**/api/nodes")

    def test_several_cards_can_be_open_and_open_all_and_fold_all_work(self):
        self.open_nodes()
        self.toggle("euboulia").click()
        self.toggle("lunete").click()
        self.settle()
        self.assertTrue(self.is_open("euboulia") and self.is_open("lunete"))
        self.assertFalse(self.is_open("ninshubur"))
        all_btn = self.page.locator("#nodes-all")
        self.assertEqual(all_btn.inner_text(), "Open all")
        all_btn.click()
        self.settle()
        self.assertEqual(self.page.locator('.nd-toggle[aria-expanded="true"]').count(), 8)
        self.assertEqual(all_btn.inner_text(), "Fold all")
        all_btn.click()
        self.settle()
        self.assertEqual(self.page.locator('.nd-toggle[aria-expanded="true"]').count(), 0)
        self.assertEqual(all_btn.inner_text(), "Open all")

    def test_the_lines_stay_attached_to_the_circle_or_card_edge_as_it_grows(self):
        self.open_nodes()
        for stage in ("folded", "one open", "all open", "folded again"):
            if stage == "one open":
                self.toggle("trioditis").click()
            elif stage == "all open":
                self.page.locator("#nodes-all").click()
            elif stage == "folded again":
                self.page.locator("#nodes-all").click()
                if self.page.locator("#nodes-all").inner_text() == "Fold all":
                    self.page.locator("#nodes-all").click()
            self.settle()
            self.page.wait_for_timeout(100)  # the lines are redrawn a frame after the last size change
            ends = self.page.evaluate(EDGE_CHECK)
            self.assertEqual(len(ends), 18, stage)
            for e in ends:
                self.assertLessEqual(e["off"], 2.5, f"{stage}: a line ends {e['off']} px from {e['node']}'s edge at {e['end']}")

    def test_the_opening_is_instant_when_motion_is_reduced(self):
        self.page.emulate_media(reduced_motion="reduce")
        self.open_nodes()
        before = self.node("ollama").bounding_box()
        self.toggle("ollama").click()
        after = self.page.evaluate("""() => new Promise(done => requestAnimationFrame(() => {
            const r = document.querySelector('.nd[data-id=ollama]').getBoundingClientRect(); done({w: r.width, h: r.height}); }))""")
        self.assertLess(before["width"], 130)
        self.assertGreaterEqual(after["w"], 290, "the card is already its full width on the next frame")
        self.settle()
        self.assertEqual(round(self.node("ollama").bounding_box()["width"]), round(after["w"]))

    # ------------------------------------------------------------- switches

    def test_a_switch_asks_first_and_keep_on_changes_nothing(self):
        switch = self.pair_and_switch("trioditis", "trioditis/trioditis-service")
        self.assertEqual(switch.get_attribute("aria-checked"), "true")
        before = self.changes()
        switch.click()
        preview = self.node("trioditis").locator(".preview")
        preview.wait_for()
        text = preview.inner_text()
        self.assertIn("Off stops trioditis.service", text)
        self.assertIn("Chats that route through :8787 fail until it is back.", text)
        self.assertIn("Also touches", text)
        self.assertEqual(self.changes(), before, "a preview changes nothing")
        keep = preview.get_by_role("button", name="Keep on")
        self.assertTrue(preview.get_by_role("button", name="Turn off").is_visible())
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "Keep on", "the safe answer has focus")
        keep.click()
        self.settle()
        self.assertEqual(self.node("trioditis").locator(".preview").count(), 0)
        self.assertEqual(self.changes(), before, "Keep on changes nothing")
        self.assertEqual(switch.get_attribute("aria-checked"), "true")
        self.assertEqual(self.page.evaluate("document.activeElement.dataset.key"), "trioditis/trioditis-service", "focus goes back to the switch")
        # on the map the question takes the place of the service list, so the card doesn't grow into the lines and labels around it
        switch.click()
        preview.wait_for()
        self.assertFalse(switch.is_visible(), "the question stands where the switch was until it is answered")
        self.page.keyboard.press("Escape")
        preview.wait_for(state="detached")
        self.assertTrue(switch.is_visible(), "and the switch is back")
        self.assertEqual(self.changes(), before)

    def test_a_question_on_the_map_covers_no_other_circle_and_no_line_label(self):
        self.open_nodes()
        for node_id, key in (("trioditis", "trioditis/trioditis-service"), ("ninshubur", "ninshubur/ninshubur-service")):
            self.toggle(node_id).click()
            self.settle()
            self.node(node_id).locator(f'.sw[data-key="{key}"]').click()
            self.node(node_id).locator(".preview").wait_for()
            self.settle()
            hits = self.page.evaluate("""id => {
                const rect = el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map(Math.round); };
                const [l, t, r, b] = rect(document.querySelector(`.nd[data-id="${id}"]`));
                // 2 px of give: a label's box may touch an edge
                const over = ([a, c, d, e]) => a < r - 2 && d > l + 2 && c < b - 2 && e > t + 2;
                return [...document.querySelectorAll('.nd, .ln-label')].filter(el => el.dataset.id !== id).filter(el => over(rect(el)))
                    .map(el => `${el.dataset.id || el.textContent} [${rect(el)}] vs card [${l},${t},${r},${b}]`);
            }""", node_id)
            self.assertEqual(hits, [], f"{node_id}'s open question covers these")
            self.node(node_id).get_by_role("button", name="Keep on").click()
            self.toggle(node_id).click()
            self.settle()

    def test_in_the_phone_list_the_switch_stays_and_a_second_press_closes_the_question(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        switch = self.pair_and_switch("trioditis", "trioditis/trioditis-service")
        before = self.changes()
        switch.click()
        preview = self.node("trioditis").locator(".preview")
        preview.wait_for()
        self.assertTrue(switch.is_visible(), "in the list there is room: the switch and the question show together")
        switch.click()
        preview.wait_for(state="detached")
        self.assertEqual(self.changes(), before)

    def test_escape_closes_a_preview_before_it_folds_the_card(self):
        switch = self.pair_and_switch("euboulia", "euboulia/euboulia-catalog")
        before = self.changes()
        switch.click()
        self.node("euboulia").locator(".preview").wait_for()
        self.page.keyboard.press("Escape")
        self.node("euboulia").locator(".preview").wait_for(state="detached")
        self.assertTrue(self.is_open("euboulia"), "the first Escape closed only the question")
        self.assertEqual(self.changes(), before)

    def test_turning_a_unit_off_and_on_runs_exactly_that_unit_and_reads_the_result_back(self):
        switch = self.pair_and_switch("euboulia", "euboulia/euboulia-catalog")
        before = self.changes()
        switch.click()
        preview = self.node("euboulia").locator(".preview")
        preview.wait_for()
        self.assertIn("euboulia-catalog.timer", preview.inner_text())
        preview.get_by_role("button", name="Turn off").click()
        self.node("euboulia").locator(".said").wait_for()
        self.assertIn("euboulia-catalog.timer is off", self.node("euboulia").locator(".said").inner_text())
        self.assertEqual(self.changes()[len(before):], ["--user stop euboulia-catalog.timer"])
        self.wait_checked("euboulia/euboulia-catalog", "false")
        self.assertIn("stopped", self.node("euboulia").locator(".nd-svc li", has_text="euboulia-catalog.timer").inner_text())
        switch.click()  # and back on, so the next test sees the state it expects
        preview.wait_for()
        self.assertIn("On starts euboulia-catalog.timer", preview.inner_text())
        preview.get_by_role("button", name="Turn on").click()
        self.wait_checked("euboulia/euboulia-catalog", "true")
        self.assertEqual(self.changes()[len(before):], ["--user stop euboulia-catalog.timer", "--user start euboulia-catalog.timer"])

    def test_a_locked_switch_says_why_and_does_nothing(self):
        self.open_nodes()
        self.toggle("lunete").click()
        self.toggle("ollama").click()
        self.settle()
        before = self.changes()
        for node_id, key, why in (("lunete", "lunete/lunete-unit", "off closes this page"), ("ollama", "ollama/ollama-service", "system service, needs sudo")):
            switch = self.node(node_id).locator(f'.sw[data-key="{key}"]')
            self.assertEqual(switch.get_attribute("aria-disabled"), "true")
            self.assertIn("locked", switch.get_attribute("aria-label"))
            self.assertIn(why, switch.get_attribute("aria-label"))
            self.assertIn(why, self.node(node_id).locator(".nd-svc").inner_text(), "the reason is written beside the switch")
            self.assertIn("locked", switch.get_attribute("class"))
            switch.click(force=True)  # Playwright treats aria-disabled as not clickable; a person can still press it
            self.assertEqual(self.node(node_id).locator(".preview").count(), 0)
        self.assertEqual(self.changes(), before)

    def test_a_page_that_is_not_paired_is_refused_and_told_how_to_pair(self):
        self.open_nodes(paired=False)
        self.toggle("trioditis").click()
        self.settle()
        before = self.changes()
        self.node("trioditis").locator('.sw[data-key="trioditis/trioditis-service"]').click()
        said = self.node("trioditis").locator(".said")
        said.wait_for()
        self.assertIn("Pair", said.inner_text())
        self.assertEqual(self.node("trioditis").locator(".preview").count(), 0)
        self.assertEqual(self.changes(), before)
        self.expected_errors.append("401")  # the browser logs the refused request itself

    # ------------------------------------------------------------- phone width, themes

    def test_a_phone_gets_a_stacked_list_with_each_link_as_a_sentence(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        for scheme in ("light", "dark"):
            self.page.emulate_media(color_scheme=scheme)
            self.open_nodes()
            self.assertTrue(self.page.evaluate("document.querySelector('.nodes-stage').classList.contains('list')"))
            fit = self.page.evaluate("({scroll: document.documentElement.scrollWidth, inner: innerWidth})")
            self.assertLessEqual(fit["scroll"], fit["inner"], f"{scheme}: the page scrolls sideways at 390 px")
            self.assertEqual(self.page.locator(".nodes-lines").evaluate("e => getComputedStyle(e).display"), "none")
            sentence = self.node("euboulia").locator(".nd-links")
            self.assertIn("Gets provider-docs export from Ninshubur.", sentence.inner_text())
            self.assertIn("Sends prices file to Trioditis.", sentence.inner_text())
            self.assertIn("By hand, when you ask.", self.node("ninshubur").locator(".nd-links").inner_text())
            tops = [self.node(i).bounding_box()["y"] for i in ("ninshubur", "euboulia", "lunete")]
            self.assertEqual(tops, sorted(tops), "stacked top to bottom")
            self.toggle("trioditis").click()  # opens downward, in place
            self.settle()
            card = self.node("trioditis").bounding_box()
            self.assertGreater(card["height"], 150)
            self.assertLessEqual(card["x"] + card["width"], 390)
            self.assertTrue(self.node("trioditis").locator(".nd-body").is_visible())
            self.assertGreaterEqual(self.node("trioditis").locator(".sw").first.bounding_box()["height"], 28, "a switch is a finger-sized target")
            self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)
            self.toggle("trioditis").click()  # a second click folds it again
            self.settle()
            self.assertFalse(self.node("trioditis").locator(".nd-body").is_visible())
            self.page.evaluate("localStorage.removeItem('lunete.nodes.open')")

    def test_both_themes_draw_the_page_and_the_state_marks_differ_by_shape(self):
        backgrounds = {}
        for scheme in ("light", "dark"):
            self.page.emulate_media(color_scheme=scheme)
            self.open_nodes()
            self.assertTrue(self.page.evaluate(f"matchMedia('(prefers-color-scheme: {scheme})').matches"))
            backgrounds[scheme] = self.page.evaluate("getComputedStyle(document.body).backgroundColor")
            marks = self.page.evaluate("""() => Object.fromEntries(['on', 'stopped', 'attention', 'unknown'].map(s => {
                const svg = document.querySelector('.nodes-legend .mk.' + s + ' svg.ic');
                return [s, svg ? [svg.innerHTML, Math.round(svg.getBoundingClientRect().width)] : null]; }))""")
            self.assertTrue(all(m and m[1] == 16 for m in marks.values()), f"{scheme}: each state wears its 16 px status mark: {marks}")
            self.assertEqual(len({m[0] for m in marks.values()}), 4, f"{scheme}: the four marks must differ in shape, not only colour: {marks}")
        self.assertNotEqual(backgrounds["light"], backgrounds["dark"], "both schemes looked the same, so one was not tested")

    def test_the_open_cards_are_remembered_when_you_come_back(self):
        self.open_nodes()
        self.toggle("ollama").click()
        self.settle()
        self.page.reload()
        self.page.wait_for_selector(".nd .nd-toggle")
        self.settle()
        self.assertTrue(self.is_open("ollama"))
        self.assertFalse(self.is_open("trioditis"))

    # ------------------------------------------------------------- Nodes > Ninshubur

    def test_ninshubur_open_shows_its_page_inside_lunete_and_its_crumb_comes_back_to_the_same_circles(self):
        self.allowed = [self.up["ninshubur"].rstrip("/")]
        self.open_nodes()
        self.toggle("ninshubur").click()
        self.toggle("euboulia").click()
        self.settle()
        card = self.node("ninshubur")
        self.assertIn("177 new suggestions", card.inner_text())
        self.assertIn("22.7 of 200 MB", card.inner_text())
        card.locator("a.nd-open").click()
        self.page.wait_for_selector("iframe.nodes-frame")
        self.assertEqual(self.page.evaluate("location.hash"), "#nodes/ninshubur")
        self.assertFalse(self.page.locator(".nodes-stage").count(), "the circles make way for the page")
        self.assertFalse(self.page.locator("#nodes-intro").is_visible(), "the map's heading and Open all button make way for the page too")
        self.assertTrue(self.page.locator("nav#nav, #nav").first.is_visible(), "Lunete's own header and nav stay")
        src = self.page.locator("iframe.nodes-frame").get_attribute("src")
        self.assertTrue(src.startswith(self.up["ninshubur"]), src)
        self.assertIn("parent=", src)
        self.assertIn("theme=", src)
        frame = self.page.frame_locator("iframe.nodes-frame")
        frame.locator("#crumb").wait_for()
        self.assertIn("Nodes ›", frame.locator("#crumb").inner_text())
        self.assertGreaterEqual(self.page.locator("iframe.nodes-frame").bounding_box()["height"], 420)
        frame.locator("#crumb").click()
        self.page.wait_for_selector(".nodes-stage .nd")
        self.settle()
        self.assertEqual(self.page.evaluate("location.hash"), "#nodes")
        self.assertTrue(self.page.locator("#nodes-intro").is_visible(), "the map's heading is back")
        self.assertTrue(self.is_open("ninshubur") and self.is_open("euboulia"), "the same circles are open as before")
        self.assertFalse(self.is_open("trioditis"))

    def test_the_framed_page_follows_the_theme(self):
        self.allowed = [self.up["ninshubur"].rstrip("/")]
        self.page.emulate_media(color_scheme="light")
        self.open_nodes(hash="nodes/ninshubur")
        frame = self.page.frame_locator("iframe.nodes-frame")
        frame.locator("#theme").wait_for()
        self.assertIn("light", frame.locator("#theme").inner_text())
        self.page.evaluate("document.documentElement.dataset.theme = 'dusk'")
        self.page.wait_for_function("document.querySelector('iframe.nodes-frame').src.includes('theme=dark')")
        deadline = time.time() + 8
        while "dark" not in (self.page.frame_locator("iframe.nodes-frame").locator("#theme").text_content() or ""):
            self.assertLess(time.time(), deadline, "the framed page never reloaded with the dark theme")
            self.page.wait_for_timeout(100)

    def test_an_address_that_is_not_a_page_here_goes_back_to_nodes(self):
        self.open_nodes(hash="nodes/nowhere")
        self.page.wait_for_selector(".nodes-stage .nd")
        self.assertEqual(self.page.evaluate("location.hash"), "#nodes")

    def test_when_ninshubur_is_not_running_the_page_says_how_to_start_it(self):
        self.open_nodes(self.down, hash="nodes/ninshubur")
        self.page.wait_for_selector(".nodes-down")
        text = self.page.locator(".nodes-down").inner_text()
        self.assertIn("Ninshubur's page isn't running", text)
        self.assertIn("ninshubur serve", text)
        self.assertEqual(self.page.locator("iframe").count(), 0, "an empty state, not a broken frame")
        self.assertFalse(self.page.locator("#nodes-intro").is_visible(), "the map's heading and Open all button are not shown over an empty state")
        self.page.get_by_role("link", name="Back to Nodes").click()
        self.page.wait_for_selector(".nodes-stage .nd")
        self.assertEqual(self.page.evaluate("location.hash"), "#nodes")
        # and its card on the map says the same in plain words, with no invented numbers
        self.toggle("ninshubur").click()
        self.settle()
        card = self.node("ninshubur").inner_text()
        self.assertIn("not answering", card)
        self.assertNotIn("new suggestions", card)
        self.assertNotIn("MB", card)

    def test_the_servers_own_csp_names_only_the_ninshubur_origin_for_frames(self):
        self.open_nodes()
        policy = self.page.evaluate("fetch('/').then(r => r.headers.get('content-security-policy'))")
        self.assertIn(f"frame-src {self.up['ninshubur'].rstrip('/')}", policy)
        self.assertNotIn("frame-src *", policy)
        self.assertIn("frame-ancestors 'none'", policy)


class FirefoxNodesTest(NodesPage, unittest.TestCase):
    engine = "firefox"


class WebKitNodesTest(NodesPage, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
