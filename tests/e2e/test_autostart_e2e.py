# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: Settings › This computer in real Firefox and WebKit, on a computer that still has Lunete 0.5's login item.

Off by default, like the other browser tests:

    LUNETE_E2E=1 python -m unittest discover -s tests/e2e -t . -v

The fixture server's login items come from a fake systemd with a scratch unit file (`--autostart old`), so nothing here
reads or changes this machine's units. Each test fails on a console error or a request that leaves Lunete's own origin.
Set LUNETE_E2E_SHOTS to a folder to keep a picture of each state.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.e2e.test_e2e import ENABLED, ROOT, free_port


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (and install requirements-e2e.txt) to run the browser tests")
class ThisComputer:
    engine = ""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.home = Path(tempfile.mkdtemp(prefix="lunete-autostart-"))
        port = free_port()
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "tests.e2e.fixture_server", "--home", str(cls.home), "--port", str(port),
             "--ninshubur-port", str(free_port()), "--ninshubur", "down", "--autostart", "old"],
            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        first = cls.proc.stdout.readline()
        info = json.loads(first) if first.strip() else {}
        if not info.get("ready"):
            cls.proc.kill()
            raise RuntimeError("the fixture server did not start: " + cls.proc.stderr.read()[-500:])
        cls.url = info["url"]
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, cls.engine).launch()

    @classmethod
    def tearDownClass(cls):
        for close in (lambda: cls.browser.close(), lambda: cls.pw.stop()):
            try:
                close()
            except Exception:  # noqa: S110 -- teardown: the browser may never have started
                pass
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
        for stream in (cls.proc.stdout, cls.proc.stderr):
            stream.close()

    def open_computer(self, width=1100, height=900, scheme="light", app=False):
        from lunete.auth import issue_pair_code
        self.errors, self.offsite = [], []
        pg = self.page = self.browser.new_page(viewport={"width": width, "height": height}, color_scheme=scheme)
        self.addCleanup(pg.close)
        pg.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        pg.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        pg.on("request", lambda r: r.url.startswith((self.url.rstrip("/"), "data:", "blob:")) or self.offsite.append(r.url))
        pg.add_init_script("localStorage.setItem('lunete.tour', JSON.stringify({done: true}))")
        if app:  # what the Linux app's window adds to the page (app/src/main.rs); there the link is one the app takes
            pg.add_init_script("window.luneteApp = {pick: '#picked-by-the-app'}")
        pg.goto(self.url)
        pg.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)
        if pg.evaluate("!!document.querySelector('.modal-back')"):
            pg.keyboard.press("Escape")
        pg.evaluate("async c => OWNER.accept(await OWNER.post('/api/pair', {code: c}))", issue_pair_code(self.home))
        pg.evaluate("openSettings('computer')")
        pg.wait_for_selector(".svc-move")
        return pg

    def shot(self, name):
        folder = os.environ.get("LUNETE_E2E_SHOTS")
        if folder:
            box = self.page.locator(".svc").first
            box.screenshot(path=str(Path(folder) / f"{self.engine}-{name}.png"))

    def check_clean(self):
        self.assertEqual(self.errors, [], "console errors")
        self.assertEqual(self.offsite, [], "requests that left Lunete's own origin")

    def test_the_old_item_shows_as_it_is_with_the_command_that_moves_it(self):
        pg = self.open_computer()
        svc = pg.locator(".svc").first
        text = svc.inner_text()
        self.assertIn("running", text)  # what runs at login today, read from it
        self.assertIn("systemd user unit hlidskjalv.service", text)
        self.assertIn("Lunete 0.5's name: hlidskjalv.service", pg.locator(".svc-move b").inner_text())
        codes = pg.locator(".svc-move code").all_inner_texts()
        self.assertEqual(codes, ["python3 -m lunete autostart enable", "python3 -m lunete autostart enable --dry-run"])
        self.assertIn("to lunete.service", pg.locator(".svc-move p").inner_text())
        self.assertEqual(pg.locator(".svc-move").get_attribute("role"), "note")
        self.shot("wide-light")
        self.check_clean()

    def test_dark_and_phone_width(self):
        pg = self.open_computer(scheme="dark")
        self.shot("wide-dark")
        self.check_clean()
        pg = self.open_computer(width=390, height=844)
        over = pg.evaluate("""() => { const box = document.querySelector('.svc-move').getBoundingClientRect();
            return [...document.querySelectorAll('.svc-move *')].flatMap(e => [...e.getClientRects()].map(r => [e.tagName, r.right]))
              .filter(([, right]) => right > box.right + 0.5).map(([tag, right]) => `${tag} ends at ${Math.round(right)} > ${Math.round(box.right)}`); }""")
        self.assertEqual(over, [], "text that runs out of the notice at phone width")
        right = pg.evaluate("() => document.querySelector('.svc-move').getBoundingClientRect().right")
        self.assertLessEqual(right, 390, "the notice runs past the screen")
        split = pg.evaluate("""() => [...document.querySelectorAll('.svc code')].filter(c => !c.textContent.includes('/'))
            .flatMap(c => { const out = [], walk = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
              for (let n; (n = walk.nextNode());) for (const m of n.data.matchAll(/\\S+/g)) {
                const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
                if (new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1) out.push(m[0]); }
              return out; })""")
        self.assertEqual(split, [], "a command word split across lines at phone width")
        self.shot("phone")
        self.check_clean()

    def test_only_the_apps_own_window_offers_another_project(self):
        pg = self.open_computer()
        self.assertEqual(pg.get_by_role("button", name="Pick another folder").count(), 0, "a browser can't open the app's folder question")
        for width, height, scheme in ((1100, 900, "light"), (390, 844, "dark")):
            pg = self.open_computer(width, height, scheme, app=True)
            row = pg.locator(".field", has=pg.get_by_role("button", name="Pick another folder"))
            self.assertIn(f"lunete watches {pg.locator('#project').inner_text().lower()}", row.inner_text().lower())
            self.assertLessEqual(row.evaluate("e => e.getBoundingClientRect().right"), width)
            if folder := os.environ.get("LUNETE_E2E_SHOTS"):
                pg.screenshot(path=str(Path(folder) / f"{self.engine}-project-{width}.png"))
            row.get_by_role("button").click()
            pg.wait_for_function("() => location.hash === '#picked-by-the-app'")
            self.check_clean()


class FirefoxThisComputerTest(ThisComputer, unittest.TestCase):
    engine = "firefox"


class WebKitThisComputerTest(ThisComputer, unittest.TestCase):
    engine = "webkit"
