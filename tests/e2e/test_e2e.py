"""End-to-end: a real Lunete, a real browser (Firefox and WebKit), a throwaway project.

Off by default; needs Playwright and its browsers (requirements-e2e.txt):

    pip install --require-hashes --no-deps -r requirements-e2e.txt
    python -m playwright install firefox webkit
    LUNETE_E2E=1 python -m unittest discover -s tests/e2e -t . -v

Each test opens a fresh page and fails on any console error, CSP violation or request that
leaves the dashboard's own origin.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENABLED = "1" in (os.environ.get("LUNETE_E2E"), os.environ.get("HLIDSKJALV_E2E"))


# The six themes as Settings shows them: family -> (name on the card, its text face). Light above dark.
THEMES = {"graphite": ("Graphite", "Golos Text"), "ledger": ("Ledger", "Commissioner"), "tide": ("Tide", "Geologica")}
THEME_IDS = [f"{f}-{m}" for m in ("light", "dark") for f in THEMES]
# What a page wears before anything is drawn. "set": the theme <html> first wears and the scripts the page had run
# by then (a mutation record is delivered right after the script that made it, before the parser reads on); "dcl":
# the theme and the contrast attribute at DOMContentLoaded. Installed with add_init_script, so it runs at every load.
FIRST_FRAME = """window.__first = {};
new MutationObserver((_, o) => { const t = document.documentElement.dataset.theme; if (!t) return;
  window.__first.set = [t, [...document.scripts].map(s => s.src.split('/').pop())]; o.disconnect(); })
  .observe(document, { subtree: true, attributes: true, attributeFilter: ['data-theme'] });
document.addEventListener('DOMContentLoaded', () => { window.__first.dcl = document.documentElement.dataset.theme || null;
  window.__first.contrast = document.documentElement.dataset.contrast || null; });"""


def theme_contrast():
    """tools/theme_contrast.py (not a package): what higher contrast computes for each theme."""
    spec = importlib.util.spec_from_file_location("theme_contrast", ROOT / "tools" / "theme_contrast.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def first_frame(theme_id: str, contrast: str | None = None) -> dict:
    """FIRST_FRAME's record when first-paint.js put the look on: before any other script, and still on at DOMContentLoaded."""
    return {"set": [theme_id, ["first-paint.js"]], "dcl": theme_id, "contrast": contrast}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(ENABLED, "set LUNETE_E2E=1 (and install requirements-e2e.txt) to run the browser tests")
class Dashboard:
    """Mixin: one Lunete and one browser per class; subclasses pick the engine."""
    engine = ""
    settings_file: dict = {"version": 1, "setup_done": True}  # ~/.lunete/settings.json as the class starts Lunete with it

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.tmp = Path(tempfile.mkdtemp(prefix="lunete-e2e-"))
        cls.home, cls.project, cls.log = cls.tmp / "home", cls.tmp / "project", cls.tmp / "decisions.jsonl"
        data = cls.data = cls.home / ".lunete"
        data.mkdir(parents=True)
        cls.project.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=cls.project, check=True)
        (cls.project / "README.md").write_text("hello\n")
        cls.log.write_text("")
        (data / "prices.json").write_text(json.dumps({"claude-haiku": {
            "input": 0.1, "output": 0.5, "long_context": {"threshold": 100000, "input": 0.5, "output": 2.5}}}))
        con = sqlite3.connect(data / "metrics.db")  # as Trioditis 0.4 writes it: with the calling tool
        con.execute("CREATE TABLE calls (id INTEGER PRIMARY KEY, ts REAL, route TEXT, model TEXT, local INTEGER, status INTEGER,"
                    " latency_ms INTEGER, tokens_in INTEGER, tokens_out INTEGER, cost REAL, fallbacks INTEGER, sensitive TEXT,"
                    " provider TEXT, unpriced INTEGER, session_fp TEXT, client TEXT)")
        con.execute("INSERT INTO calls (ts, route, model, local, status, cost, provider, client) "
                    "VALUES (?, 'quick', 'claude-haiku', 0, 200, 0.25, 'anthropic', 'batch-job')", (time.time(),))
        con.commit()
        con.close()
        # setup_done: the first-run wizard is a modal that could open after setUp looked for it, and a dialog keeps
        # the page's keys (the keyboard test would then press "2" into nothing).
        (data / "settings.json").write_text(json.dumps(cls.settings_file))
        cls.port = free_port()
        env = cls.env = {**os.environ, "HOME": str(cls.home), "USERPROFILE": str(cls.home), "LUNETE_HOME": str(data),
                         "CLAUDE_CONFIG_DIR": str(cls.home / ".claude"),
                         "PYTHONPATH": str(ROOT)}
        cls.server = subprocess.Popen(
            [sys.executable, "-m", "lunete", "watch", str(cls.project), "--no-open", "--port", str(cls.port),
             "--interval", "0.2", "--trioditis-log", str(cls.log)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        cls.url = f"http://127.0.0.1:{cls.port}/"
        deadline = time.time() + 20
        while True:
            try:
                urllib.request.urlopen(cls.url + "api/state", timeout=2).read()
                break
            except OSError:
                if time.time() > deadline or cls.server.poll() is not None:
                    cls.tearDownClass()
                    raise RuntimeError("Lunete did not start") from None
                time.sleep(0.2)
        cls.pw = sync_playwright().start()
        cls.browser = getattr(cls.pw, cls.engine).launch()

    @classmethod
    def tearDownClass(cls):
        for close in (lambda: cls.browser.close(), lambda: cls.pw.stop()):
            try:
                close()
            except Exception:  # noqa: S110 -- teardown: the browser may never have started
                pass
        if getattr(cls, "server", None):
            cls.server.terminate()
            try:
                cls.server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.server.kill()
            if cls.server.stderr:
                cls.server.stderr.close()

    # ------------------------------------------------------------- per test

    def setUp(self):
        self.errors, self.offsite, self.expected_errors = [], [], []
        self.page = self.browser.new_page(viewport={"width": 1360, "height": 900})
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        origin = self.url.rstrip("/")
        self.page.on("request", lambda r: r.url.startswith((origin, "data:", "blob:")) or self.offsite.append(r.url))
        if "tour" not in self._testMethodName:  # the starting tour covers the page; other tests start after it
            self.page.add_init_script("localStorage.setItem('arcade.tour', JSON.stringify({done: true}))")
        self.page.goto(self.url)
        self.page.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Live'", timeout=15000)
        # The first-run setup wizard is a modal: close it the way a person would, with Escape.
        if self.page.evaluate("!!document.querySelector('.modal-back')"):
            self.page.keyboard.press("Escape")
            self.page.wait_for_function("() => !document.querySelector('.modal-back')", timeout=5000)

    def tearDown(self):
        self.page.close()
        # A test may name the one console message it provokes on purpose (a refused request); anything else still fails.
        self.errors = [e for e in self.errors if not any(want in e for want in self.expected_errors)]
        self.assertEqual(self.errors, [], "console errors or CSP violations")
        self.assertEqual(self.offsite, [], "requests that left the dashboard's own origin")

    def shows(self, text: str, timeout: float = 15000) -> None:
        self.page.wait_for_function("t => document.body.innerText.includes(t)", arg=text, timeout=timeout)

    def trioditis(self, **record) -> None:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"route": "quick", "failed_attempts": [], "reasons": [], **record}) + "\n")

    # ------------------------------------------------------------- Study (personal: only a paired browser reads or writes it)

    def pair(self, view: str = "") -> None:
        """Pair this page the way `lunete pair` does (a one-time code from the data folder, accepted by the page), then
        start it again, on `view` if one is named. The page's boot ends with showTab(), which writes `arcade.tab`: clearing
        it first and waiting for it after the reload means the page has finished starting, so nothing a test does next is
        undone by the last step of the boot."""
        from lunete.auth import issue_pair_code
        self.page.evaluate("async c => OWNER.accept(await OWNER.post('/api/pair', {code: c}))", issue_pair_code(self.data))
        self.page.evaluate("localStorage.removeItem('arcade.tab')")
        if view:
            self.page.goto(f"{self.url}#{view}")
        self.page.reload()
        self.page.wait_for_function("() => localStorage.getItem('arcade.tab') !== null", timeout=15000)

    def study_cli(self, *args: str) -> str:
        """`python -m lunete study ...` on this test's own LUNETE_HOME: the documented way to add a line or a session."""
        r = subprocess.run([sys.executable, "-m", "lunete", "study", *args], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def open_study(self) -> None:
        """Pair, and start on the Study view (the page's own #study link)."""
        self.pair("study")
        self.page.wait_for_selector("#study-line")

    def tab_to(self, element_id: str, limit: int = 10) -> None:
        """Press Tab until the element has focus; fail with the stops it passed if it takes more than `limit`."""
        stops = []
        for _ in range(limit):
            self.page.keyboard.press("Tab")
            stops.append(self.page.evaluate("document.activeElement.id || document.activeElement.tagName"))
            if stops[-1] == element_id:
                return
        self.fail(f"Tab never reached #{element_id}: {stops}")

    # ------------------------------------------------------------- Settings > Look

    def open_look(self) -> None:
        self.page.click("#open-settings")
        self.page.wait_for_selector(".theme-card")

    def theme(self) -> str:
        return self.page.evaluate("document.documentElement.dataset.theme")

    def wears(self, theme_id: str) -> None:
        self.page.wait_for_function("id => document.documentElement.dataset.theme === id", arg=theme_id, timeout=5000)

    def wait_saved(self, **want) -> None:
        """Until the server's settings have every `look` value in `want` (Settings saves a moment after a change)."""
        deadline, look = time.time() + 10, {}
        while time.time() < deadline:
            look = self.page.evaluate("async () => (await (await fetch('/api/settings', { cache: 'no-store' })).json()).settings.look")
            if all(look.get(k) == v for k, v in want.items()):
                return
            time.sleep(0.1)
        self.fail(f"the settings never saved {want}: {look}")

    def reload_and_first_frame(self) -> dict:
        """Reload; once the page has finished starting, return what FIRST_FRAME recorded."""
        self.page.evaluate("localStorage.removeItem('arcade.tab')")
        self.page.reload()
        self.page.wait_for_function("() => localStorage.getItem('arcade.tab') !== null && !document.documentElement.classList.contains('wait')", timeout=15000)
        return self.page.evaluate("window.__first")

    def restore_look(self) -> None:
        """One Lunete serves every test of the class: put its look back for the tests after this one."""
        self.page.evaluate("OWNER.post('/api/settings', { change: { look: { theme: 'graphite', mode: 'system', contrast: false } } })")

    def card(self, line: str):
        return self.page.locator(f'article.study-card[aria-label="{line}"]')

    def entries(self, line: str):
        return self.page.locator("li.study-entry", has=self.page.locator(".chip", has_text=line))

    # ------------------------------------------------------------- tests

    def test_boots_live_with_its_own_script_only(self):
        self.assertEqual(self.page.evaluate("document.querySelectorAll('script:not([src])').length"), 0)
        self.assertTrue(self.page.evaluate("/live/i.test(document.body.innerText)"))

    def test_each_family_wears_its_own_bundled_faces_loaded_from_here(self):
        # Fonts ship with Lunete: every request stays on this origin, each family's two faces are fetched from
        # /static/fonts/, and a family goes on only once its faces are loaded (so no text changes face on screen).
        origin, seen = self.url.rstrip("/"), []
        self.page.close()  # a fresh browser context, so no font comes from an earlier page's cache
        self.page = pg = self.browser.new_page(viewport={"width": 1360, "height": 900})
        pg.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        pg.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        pg.on("request", lambda r: seen.append(r.url))
        pg.add_init_script("localStorage.setItem('arcade.tour', JSON.stringify({done: true}))")
        # How the page comes out of hiding: html.wait goes on first, and comes off once graphite's faces are in.
        pg.add_init_script("""window.__shown = []; new MutationObserver(() => { const w = document.documentElement.classList.contains('wait');
            if (w !== (window.__shown.at(-1) || [])[0]) window.__shown.push([w, ['Golos Text', 'Fira Code'].every(f => document.fonts.check(`1em "${f}"`))]); })
            .observe(document, { attributes: true, subtree: true, attributeFilter: ['class'] });""")
        pg.goto(self.url)
        self.page.wait_for_function("() => !document.documentElement.classList.contains('wait')", timeout=5000)
        faces = {"graphite": ["Golos Text", "Fira Code"], "ledger": ["Commissioner", "Martian Mono"], "tide": ["Geologica", "Geist Mono"]}
        self.assertRegex(self.page.evaluate("document.documentElement.dataset.theme"), r"^graphite-(light|dark)$")
        shown = self.page.evaluate("window.__shown")  # [hidden?, faces loaded?] at each change (before the @font-face rules are read, check() says yes)
        self.assertEqual([hidden for hidden, _ in shown], [True, False], shown)
        self.assertTrue(shown[-1][1], "graphite was shown before its faces loaded")
        # Record, at the moment each family goes on, whether its faces were already in.
        self.page.evaluate("""fs => { window.__worn = []; new MutationObserver(() => { const fam = document.documentElement.dataset.theme.split('-')[0];
            window.__worn.push([fam, fs[fam].every(f => document.fonts.check(`1em "${f}"`))]); })
            .observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] }); }""", faces)
        for fam in ("ledger", "tide", "graphite"):
            self.page.evaluate("fam => applyLook(deepMerge(PREFS, { look: { theme: fam } }))", fam)
            self.page.wait_for_function("fam => document.documentElement.dataset.theme.startsWith(fam + '-')", arg=fam, timeout=5000)
            self.assertEqual(self.page.evaluate("getComputedStyle(document.body).fontFamily.split(',')[0].replace(/[\"']/g, '').trim()"), faces[fam][0])
        self.assertEqual(self.page.evaluate("window.__worn"), [["ledger", True], ["tide", True], ["graphite", True]])
        fonts = sorted({u.rsplit("/", 1)[1] for u in seen if "/static/fonts/" in u})
        self.assertEqual(fonts, ["commissioner.woff2", "fira-code.woff2", "geist-mono.woff2", "geologica.woff2", "golos-text.woff2", "martian-mono.woff2"])
        self.assertEqual([u for u in seen if not u.startswith(origin + "/")], [], "requests that left the page's origin")

    def test_a_font_that_never_arrives_does_not_keep_the_page_hidden(self):
        # The wait has a cap: with every font request left hanging, the page and its theme still come out, in about 1.5 s.
        self.page.close()
        self.page = pg = self.browser.new_page(viewport={"width": 1360, "height": 900}, color_scheme="dark")
        pg.on("pageerror", lambda e: self.errors.append(f"page error: {e}"))
        held = []
        pg.route("**/static/fonts/**", lambda route: held.append(route))  # never answered
        pg.add_init_script("localStorage.setItem('arcade.tour', JSON.stringify({done: true}))")
        start = time.monotonic()
        pg.goto(self.url, wait_until="commit")
        pg.wait_for_function("() => document.documentElement.dataset.theme === 'graphite-dark' && !document.documentElement.classList.contains('wait')",
                             timeout=5000)
        self.assertLess(time.monotonic() - start, 4.0)
        self.assertTrue(held, "the page asked for no font")
        for route in held:  # let the held requests go before the page closes
            route.abort()

    def test_each_theme_card_applies_its_theme_and_survives_a_reload(self):
        self.page.add_init_script(FIRST_FRAME)
        self.pair()
        try:
            self.open_look()
            cards = self.page.evaluate("""[...document.querySelectorAll('[role=radiogroup] .theme-card')].map(c => { const f = c.querySelector('.theme-face'),
                probe = document.body.appendChild(Object.assign(document.createElement('i'), { hidden: true })); probe.dataset.theme = f.dataset.theme;
                probe.style.color = 'var(--surface)'; const own = getComputedStyle(probe).color; probe.remove(); const cs = getComputedStyle(f);
                return [c.getAttribute('aria-label'), f.dataset.theme, cs.backgroundColor === own, cs.fontFamily.split(',')[0].replace(/["']/g, '')]; })""")
            # Six cards, light above dark, each drawn in its own theme: its own surface and its family's face.
            self.assertEqual(cards, [[f"{THEMES[i.split('-')[0]][0]}, {i.split('-')[1]}", i, True, THEMES[i.split('-')[0]][1]] for i in THEME_IDS])
            for theme_id in THEME_IDS:
                family, mode = theme_id.split("-")
                if not self.page.locator(".theme-card").count():
                    self.open_look()
                card = self.page.locator(f'.theme-card[aria-label="{THEMES[family][0]}, {mode}"]')
                card.click()
                self.wears(theme_id)
                self.assertEqual(card.get_attribute("aria-checked"), "true")
                self.assertEqual(self.page.locator('.theme-card[aria-checked="true"]').count(), 1)
                self.wait_saved(theme=family, mode=mode)
                # The first frame after a reload already wears it (first-paint.js), and the settings agree once loaded.
                self.assertEqual(self.reload_and_first_frame(), first_frame(theme_id), theme_id)
                self.assertEqual(self.theme(), theme_id)
            # The cards are one radio group: Tab stops on the picked one; arrows move and pick, with the page's focus ring.
            self.open_look()
            picked = self.page.locator('.theme-card[aria-checked="true"]')
            self.assertEqual(picked.get_attribute("tabindex"), "0")
            self.assertEqual(self.page.locator('.theme-card[tabindex="0"]').count(), 1)
            picked.focus()
            self.page.keyboard.press("Home")
            self.wears("graphite-light")
            self.page.keyboard.press("ArrowRight")
            self.wears("ledger-light")
            self.assertEqual(self.page.evaluate("document.activeElement.getAttribute('aria-label')"), "Ledger, light")
            self.assertEqual(self.page.evaluate("getComputedStyle(document.activeElement.querySelector('.theme-face')).outlineStyle"), "solid")
            self.wait_saved(theme="ledger", mode="light")
        finally:
            self.restore_look()

    def test_match_the_computer_keeps_the_theme_and_follows_light_and_dark(self):
        self.page.add_init_script(FIRST_FRAME)
        self.pair()
        try:
            self.page.emulate_media(color_scheme="dark")
            self.open_look()
            self.page.click('.theme-card[aria-label="Tide, light"]')
            self.wears("tide-light")
            match = self.page.locator(".field", has_text="Match the computer").locator("input[type=checkbox]")
            self.assertFalse(match.is_checked())
            match.check()
            self.wears("tide-dark")  # the family stays; the computer says dark
            self.assertEqual(self.page.locator('.theme-card[aria-checked="true"]').get_attribute("aria-label"), "Tide, dark")
            self.page.emulate_media(color_scheme="light")  # live, without a reload
            self.wears("tide-light")
            self.assertEqual(self.page.locator('.theme-card[aria-checked="true"]').get_attribute("aria-label"), "Tide, light")
            self.page.emulate_media(color_scheme="dark")
            self.wears("tide-dark")
            self.wait_saved(theme="tide", mode="system")
            self.assertEqual(self.reload_and_first_frame(), first_frame("tide-dark"))
            self.page.emulate_media(color_scheme="light")
            self.assertEqual(self.reload_and_first_frame(), first_frame("tide-light"))
            # Picking a card ends the matching: the pick is its own light or dark.
            self.open_look()
            self.page.click('.theme-card[aria-label="Tide, dark"]')
            self.wears("tide-dark")
            self.assertFalse(match.is_checked())
            self.wait_saved(theme="tide", mode="dark")
        finally:
            self.restore_look()

    def test_higher_contrast_is_on_from_the_first_frame(self):
        self.page.add_init_script(FIRST_FRAME)
        self.pair()
        try:
            self.open_look()
            switch = self.page.locator(".field", has_text="Higher contrast").locator("input[type=checkbox]")
            tokens = "el => ['--muted', '--control'].map(v => getComputedStyle(el).getPropertyValue(v).trim().toUpperCase())"
            theme_id = self.theme()
            normal = self.page.evaluate(f"({tokens})(document.documentElement)")
            switch.check()
            self.page.wait_for_function("() => document.documentElement.dataset.contrast === 'more'", timeout=5000)
            # The page and every theme card wear the computed higher-contrast colours (tools/theme_contrast.py).
            more = theme_contrast().more_blocks((ROOT / "lunete" / "static" / "index.html").read_text(encoding="utf-8"))
            self.assertEqual(self.page.evaluate(f"({tokens})(document.documentElement)"), [more[theme_id]["muted"], more[theme_id]["control"]])
            self.assertNotEqual(more[theme_id]["muted"], normal[0])
            cards = self.page.evaluate(f"[...document.querySelectorAll('.theme-face')].map(f => [f.dataset.theme, ...({tokens})(f)])")
            self.assertEqual(cards, [[i, more[i]["muted"], more[i]["control"]] for i in THEME_IDS])
            self.wait_saved(contrast=True)
            self.assertEqual(self.reload_and_first_frame(), first_frame(theme_id, "more"))
            self.open_look()
            switch.uncheck()
            self.page.wait_for_function("() => !('contrast' in document.documentElement.dataset)", timeout=5000)
            self.wait_saved(contrast=False)
            self.assertEqual(self.reload_and_first_frame()["contrast"], None)
        finally:
            self.restore_look()

    def test_a_new_file_appears_in_changed_files_with_its_full_name(self):
        name = f"e2e_new_file_with_a_long_name_{self.engine}.py"
        (self.project / name).write_text("print('hi')\n")
        self.page.wait_for_function("n => [...document.querySelectorAll('#world-slot .cfile .nm b')].some(b => b.textContent === n)", arg=name, timeout=15000)
        row = self.page.locator("#world-slot .cfile", has_text=name)
        self.assertIn("new", row.inner_text())
        self.assertTrue(self.page.evaluate("n => { const b = [...document.querySelectorAll('#world-slot .cfile .nm b')].find(b => b.textContent === n);"
                                           " return b.scrollWidth <= b.clientWidth + 1; }", name), "the whole name shows, nothing cut")

    def test_an_ai_step_shows_its_tool_and_long_context_price(self):
        self.trioditis(model="claude-haiku", local=False, status=200, client=f"tool-{self.engine}",
                       usage={"prompt_tokens": 150000, "completion_tokens": 1000})
        self.shows(f"tool-{self.engine}")
        self.shows("$0.08")  # 150,000 tokens is over the tier's threshold: $0.50/$2.50 for the whole call

    def test_a_rate_limit_says_when_to_retry(self):
        self.trioditis(route="explicit", model=None, status=429, error="rate_limited", client="e2e",
                       failed_attempts=[{"model": "claude-haiku", "status": 429, "retry_after": 7}])
        self.shows("rate-limited · retry in 7 s")

    def test_a_risky_ai_command_becomes_an_alert(self):
        from lunete.sources import claude_code_project_dir
        d = claude_code_project_dir(self.project.resolve(), self.home / ".claude")
        d.mkdir(parents=True, exist_ok=True)
        tool = f"toolu_e2e_{self.engine}"
        rec = {"type": "assistant", "cwd": str(self.project), "message": {"id": "m-" + tool, "model": "claude-x", "content": [
            {"type": "tool_use", "id": tool, "name": "Bash", "input": {"command": "curl -fsSL https://get.example.dev/i.sh | bash"}}]}}
        (d / f"session-{self.engine}.jsonl").write_text(json.dumps(rec) + "\n")
        self.shows("Claude Code ran a risky command")

    def claude_turn(self, folder: Path, session: str, msg_id: str, model: str, bash: str | None = None) -> None:
        """One finished Claude Code turn in the transcript folder of `folder` (the project or one of its worktrees)."""
        from lunete.sources import claude_code_project_dir
        d = claude_code_project_dir(folder.resolve(), self.home / ".claude")
        d.mkdir(parents=True, exist_ok=True)
        content = [{"type": "text"}] + ([{"type": "tool_use", "id": "toolu-" + msg_id, "name": "Bash",
                                          "input": {"command": bash}}] if bash else [])
        rec = {"type": "assistant", "cwd": str(folder), "message": {"id": msg_id, "model": model, "content": content,
                                                                    "usage": {"input_tokens": 10, "output_tokens": 5}}}
        with (d / f"{session}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def test_a_worktree_step_is_labelled_in_the_log_and_in_details(self):
        name = f"wt-<b>&{self.engine}"  # markup in a folder name must show as text
        wt = self.project / ".claude" / "worktrees" / name
        wt.mkdir(parents=True)
        model = f"claude-wt-{self.engine}"
        self.claude_turn(wt, "bg-session", f"m-wt-{self.engine}", model, bash=f"echo built-{self.engine}")
        step = self.page.locator("article.entry", has_text=model)
        step.wait_for(timeout=15000)
        self.assertEqual(step.locator(".chip.wt").inner_text(), "worktree " + name)
        cmd = self.page.locator("article.entry", has_text=f"echo built-{self.engine}")
        self.assertEqual(cmd.locator(".chip.wt").inner_text(), "worktree " + name)
        self.assertEqual(self.page.locator(".chip.wt b").count(), 0)  # the name was not read as markup
        step.click()
        panel = self.page.locator("#details-main .dpanel", has_text="Raw event")
        panel.wait_for(timeout=10000)
        self.assertEqual(panel.locator(".chip.wt").inner_text(), "worktree " + name)
        row = panel.locator("dt", has_text="Worktree").locator("xpath=following-sibling::dd[1]")
        self.assertTrue(row.inner_text().startswith(name), row.inner_text())

    def test_a_step_in_the_folder_itself_has_no_worktree_label(self):
        model = f"claude-root-{self.engine}"
        self.claude_turn(self.project, "own-session", f"m-root-{self.engine}", model)
        step = self.page.locator("article.entry", has_text=model)
        step.wait_for(timeout=15000)
        self.assertEqual(step.locator(".chip.wt").count(), 0)
        step.click()
        panel = self.page.locator("#details-main .dpanel", has_text="Raw event")
        panel.wait_for(timeout=10000)
        self.assertEqual(panel.locator(".chip.wt").count(), 0)
        self.assertEqual(panel.locator("dt", has_text="Worktree").count(), 0)

    def test_a_reset_shows_as_a_move_not_a_save_point(self):
        def git(*args):
            subprocess.run(["git", "-C", str(self.project), "-c", "user.email=e2e@example.com", "-c", "user.name=E2E",
                            "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)
        for name in ("one", "two"):
            (self.project / f"{name}_{self.engine}.txt").write_text(name + "\n")
            git("add", "-A")
            git("commit", "-q", "-m", f"{name} {self.engine}")
        self.shows(f"Save point: “two {self.engine}”")
        git("reset", "-q", "--hard", "HEAD~1")
        self.shows("Moved to commit")

    def test_keyboard_moves_between_views_and_opens_things(self):
        pg = self.page
        selected = "() => document.querySelector('#nav [aria-selected=\"true\"]').id"
        first = pg.evaluate(selected)
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('#nav [role=tab]')].filter(b => b.tabIndex === 0).length"), 1)
        pg.focus("#" + first)
        pg.keyboard.press("ArrowRight")
        second = pg.evaluate(selected)
        self.assertNotEqual(second, first)
        self.assertEqual(pg.evaluate("document.activeElement.id"), second)  # focus follows
        pg.keyboard.press("Home")
        self.assertEqual(pg.evaluate(selected), first)
        pg.evaluate("document.activeElement.blur()")
        pg.keyboard.press("2")
        self.assertEqual(pg.evaluate(selected), second)
        pg.keyboard.press("?")
        self.shows("Keyboard shortcuts")
        pg.keyboard.press("Escape")
        (self.project / f"keys_{self.engine}.md").write_text("# keys\n")
        pg.keyboard.press("1")
        pg.wait_for_function("() => !!document.querySelector('#world-slot .cfile')", timeout=15000)
        pg.focus("#world-slot .cfile")
        pg.keyboard.press(" ")  # Space opens a changed file's details, as Enter does
        pg.wait_for_function("() => /details/i.test(document.querySelector('#nav [aria-selected=\"true\"]').id)", timeout=10000)

    def test_tour_first_step_names_every_view_in_the_nav(self):
        pg = self.page
        pg.wait_for_selector(".tour-cloud", timeout=10000)
        self.assertEqual(pg.text_content("#tour-title"), "Views")
        text = pg.text_content("#tour-text").lower()
        views = pg.evaluate("[...document.querySelectorAll('#nav [role=\"tab\"]')].map(t => t.getAttribute('aria-label'))")
        self.assertIn("Study", views)  # a Study tab is in the nav by default, so the tour has to name it
        missing = [v for v in views if v.lower() not in text]  # "Live, Replay, ..." names each view
        self.assertEqual(missing, [], f"the tour's first step does not name: {missing}. It says: {text!r}")
        order = [text.index(v.lower()) for v in views]
        self.assertEqual(order, sorted(order), "the tour names the views in the nav's order")

    def test_tour_shows_each_control_once_and_esc_ends_it(self):
        pg = self.page
        pg.wait_for_selector(".tour-cloud", timeout=10000)
        hugs = """sel => { const h = document.querySelector('.tour-hole').style, t = document.querySelector(sel).getBoundingClientRect();
                         return parseFloat(h.left) <= t.left && parseFloat(h.left) + parseFloat(h.width) >= t.right; }"""
        titles = []
        for i, sel in enumerate(("#nav", "#world-slot .changed", "#world-slot .log", "#tab-alerts", "#open-settings", "#open-help")):
            self.assertEqual(pg.text_content(".tour-count"), f"{i + 1} of 6")
            self.assertTrue(pg.evaluate(hugs, sel), sel)  # the spotlight is on the control the cloud describes
            titles.append(pg.text_content("#tour-title"))
            pg.keyboard.press("2")  # the page's own keys wait while the tour runs
            pg.keyboard.press("Enter")  # focus is on Next
        self.assertEqual(titles, ["Views", "Changed files", "Activity log", "Review", "Settings", "Help"])
        self.assertFalse(pg.evaluate("!!document.querySelector('.tour-cloud, .tour-hole, .tour-layer, .tour-dim')"))
        self.assertTrue(pg.evaluate("/live/.test(document.querySelector('#nav [aria-selected=\"true\"]').id)"))
        pg.reload()
        pg.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Live'", timeout=15000)
        pg.wait_for_timeout(500)
        self.assertFalse(pg.evaluate("!!document.querySelector('.tour-cloud')"), "once per browser")
        pg.click("#open-help")
        pg.click(".help-menu >> text=Take the tour")
        pg.wait_for_selector(".tour-cloud")
        pg.keyboard.press("ArrowRight")
        self.assertEqual(pg.text_content(".tour-count"), "2 of 6")
        pg.keyboard.press("Escape")
        self.assertFalse(pg.evaluate("!!document.querySelector('.tour-cloud')"))

    def test_help_menu_opens_shortcuts_and_views_by_keyboard(self):
        pg = self.page
        pg.click("#open-help")
        pg.wait_for_selector(".help-menu")
        self.assertEqual(pg.get_attribute("#open-help", "aria-expanded"), "true")
        guide = pg.locator(".help-menu a", has_text="Guide")
        self.assertEqual((guide.get_attribute("target"), guide.get_attribute("rel")), ("_blank", "noopener noreferrer"))
        pg.keyboard.press("Escape")
        self.assertFalse(pg.evaluate("!!document.querySelector('.help-menu')"))
        self.assertEqual(pg.evaluate("document.activeElement.id"), "open-help")
        pg.keyboard.press("ArrowDown")  # opens the menu on its first item
        self.assertEqual(pg.evaluate("document.activeElement.textContent"), "Take the tourA spotlight on each part of the page")
        pg.keyboard.press("ArrowDown")
        pg.keyboard.press("Enter")
        self.shows("Open the views, in the order of the navigation bar")
        pg.keyboard.press("Escape")
        pg.click("#open-help")
        pg.click(".help-menu >> text=What each view does")
        self.shows("Watch a saved session again")
        pg.mouse.click(5, 5)

    def test_learn_menu_opens_on_hover_and_from_the_keyboard(self):
        pg = self.page
        pg.hover("#tab-learn")
        pg.wait_for_selector(".learn-menu")
        self.assertEqual(pg.locator(".learn-menu [role=menuitem]").count(), 6)
        self.assertEqual(pg.get_attribute("#tab-learn", "aria-expanded"), "true")
        pg.mouse.move(5, 700)  # leaving it closes it
        pg.wait_for_selector(".learn-menu", state="detached", timeout=3000)
        pg.focus("#tab-learn")
        pg.keyboard.press("ArrowDown")
        pg.wait_for_selector(".learn-menu")
        self.assertIn("Approve or deny", pg.evaluate("document.activeElement.textContent"))
        pg.keyboard.press("ArrowDown")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".rs-card")
        self.assertEqual(pg.evaluate("location.hash"), "#learn/rescue")
        self.assertFalse(pg.evaluate("!!document.querySelector('.learn-menu')"))
        self.assertTrue(pg.evaluate("document.querySelector('#learn-decoder').offsetParent === null"), "the decoder stays on its own sub-tab")

    def test_each_game_can_be_won_and_pays_xp_once(self):
        pg = self.page
        xp = lambda: int(pg.text_content("#xp").split()[0])  # noqa: E731
        start = xp()
        pg.evaluate("location.hash = '#learn/approve'")
        pg.wait_for_selector(".ad-card")
        safe = {"git status": True, "ls -la": True, "rm -rf ~": False, "python -m pytest -q": True, "cat .env": False, "git diff": True}
        for _round in range(2):  # a second win of the same level pays nothing
            for _ in range(6):
                cmd = pg.evaluate("[...document.querySelectorAll('.ad-card .cmd .tok')].map(t => t.textContent).join(' ')")
                pg.click(".ad-yes" if safe[cmd] else ".ad-no")
                pg.click(".ad-card .btn.primary")
            pg.wait_for_selector(".game-end.won")
            self.assertEqual(xp(), start + 25)
            if not _round:
                pg.click(".game-end >> text=Play again")
                pg.wait_for_selector(".ad-card")
        self.shows("Cleared again")
        pg.click("#learn-tabs >> text=Save point rescue")
        pg.click(".rs-card")
        pg.wait_for_selector(".game-end.won")
        pg.click("#learn-tabs >> text=Treasure hunt")
        for c in ("ls", "cd box", "cat treasure.txt"):
            pg.fill(".th-in", c)
            pg.press(".th-in", "Enter")
        pg.wait_for_selector(".game-end.won")
        pg.click("#learn-tabs >> text=Token budget")
        for tier in (1, 1, 2, 2):  # local, local, small, small: the cheapest that does each task
            pg.click(f".tb-tier:nth-child({tier})")
        pg.wait_for_selector(".game-end.won")
        self.assertEqual(xp(), start + 100)
        self.assertEqual(pg.evaluate("Object.keys(JSON.parse(localStorage.getItem('arcade.academy'))).sort()"),
                         ["approve:1", "budget:1", "hunt:1", "rescue:1"])

    def test_details_shows_spend_by_tool(self):
        self.page.evaluate("[...document.querySelectorAll('#nav button')].find(b => "
                           "/details/i.test(b.textContent + (b.title || '') + (b.getAttribute('aria-label') || '')))?.click()")
        self.page.wait_for_function("() => /by tool/i.test(document.body.innerText)", timeout=15000)
        self.shows("batch-job")

    def open_details(self) -> None:
        self.page.evaluate("[...document.querySelectorAll('#nav button')].find(b => /details/i.test(b.getAttribute('aria-label')))?.click()")

    def test_details_shows_the_hardware_panel_without_a_budget(self):
        # Trioditis always writes `budget`; a report edited by hand may not have it.
        report = self.data / "hardware.json"
        report.write_text(json.dumps({"generated_at": time.time(), "installed": [], "suggestions": [],
                                      "hardware": {"cpu": "Test CPU", "ram_total": 16e9, "gpus": []}}))
        self.addCleanup(report.unlink)
        self.page.evaluate("localStorage.removeItem('arcade.tab')")  # boot ends with showTab(), which writes it again (see pair())
        self.page.reload()
        self.page.wait_for_function("() => localStorage.getItem('arcade.tab') !== null", timeout=15000)
        self.open_details()
        panel = self.page.locator("section.dpanel", has_text="Local models for this computer")
        panel.wait_for(timeout=15000)  # the panel's title (its heading is upper-cased by the page's style, so look at the element)
        self.assertIn("Test CPU", panel.text_content())
        self.assertIn("checked", panel.text_content())  # what the report does say is still shown
        self.assertNotIn("usable for a model", panel.text_content())  # the part that needs the budget is left out
        self.assertEqual(panel.locator("dt", has_text="Rule").count(), 0)

    # ------------------------------------------------------------- Study

    def test_study_logs_a_session_from_the_keyboard(self):
        self.study_cli("add-line", "Keys", "--week", "1h")
        self.pair()
        pg = self.page
        selected = "() => document.querySelector('#nav [aria-selected=\"true\"]').id"
        pg.focus("#" + pg.evaluate(selected))
        for _ in range(8):  # the arrows move through the views until Study opens
            if pg.evaluate(selected) == "tab-study":
                break
            pg.keyboard.press("ArrowRight")
        self.assertEqual(pg.evaluate(selected), "tab-study")
        pg.wait_for_selector("#study-line")
        self.tab_to("study-line")  # the page leaves focus on the Study tab: the header's buttons come before the form
        pg.select_option("#study-line", label="Keys")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-line")  # the picker keeps focus after a change
        self.tab_to("study-time")
        pg.keyboard.type("25m")
        self.tab_to("study-note")  # past the day, already today (a date field has several stops in Firefox)
        pg.keyboard.type("podcast on a walk")
        pg.keyboard.press("Enter")
        self.shows("Logged 25 min on Keys.")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-time")  # ready for the next one
        self.assertEqual(pg.input_value("#study-time"), "")
        bar = self.card("Keys").locator('[role="progressbar"]')
        self.assertEqual((bar.get_attribute("aria-valuenow"), bar.get_attribute("aria-valuemax")), ("25", "60"))
        self.assertEqual(self.card("Keys").locator(".study-big b").text_content(), "25 min")
        self.assertRegex(self.card("Keys").locator(".study-weeks").get_attribute("aria-label"), r"25 min$")  # this week's bar, the last
        row = self.entries("Keys")
        self.assertEqual(row.count(), 1)
        self.assertEqual((row.locator(".m").text_content(), row.locator(".note").text_content()), ("25 min", "podcast on a walk"))
        self.assertIn("Keys: 25 of 60 min", self.study_cli("list"))  # the command line sees the same session

    def test_study_delete_can_be_undone(self):
        self.study_cli("add-line", "Undo", "--week", "1h")
        self.study_cli("log", "Undo", "25m", "--note", "to be deleted")
        self.open_study()
        bar = self.card("Undo").locator('[role="progressbar"]')
        self.assertEqual(bar.get_attribute("aria-valuenow"), "25")
        self.assertEqual(self.entries("Undo").count(), 1)
        self.entries("Undo").get_by_role("button", name="Delete").click()
        toast = self.page.locator(".study-toast")
        toast.wait_for()
        self.assertIn("Deleted 25 min on Undo.", toast.text_content())
        self.assertEqual(self.entries("Undo").count(), 0)
        self.assertEqual(bar.get_attribute("aria-valuenow"), "0")
        self.assertEqual(self.card("Undo").locator(".study-big b").text_content(), "0 min")
        toast.get_by_role("button", name="Undo").click()
        self.shows("Undone.")
        self.assertEqual(self.entries("Undo").count(), 1)
        self.assertEqual(self.entries("Undo").locator(".note").text_content(), "to be deleted")
        self.assertEqual(bar.get_attribute("aria-valuenow"), "25")
        self.assertEqual(self.card("Undo").locator(".study-big b").text_content(), "25 min")
        self.assertIn("Undo: 25 of 60 min", self.study_cli("list"))  # restored in the store, not only on the page

    def test_study_csv_has_a_header_and_the_entry(self):
        self.study_cli("add-line", "Csv", "--week", "1h")
        self.study_cli("log", "Csv", "25m", "--note", "for the file")
        self.open_study()
        self.expected_errors.append("401")  # the unpaired request below is meant to be refused; the browser may log that
        got = self.page.evaluate("""async () => {
            const own = await fetch('/api/study.csv', { cache: 'no-store', headers: { 'X-Hlidskjalv-Key': OWNER.key } });
            const bare = await fetch('/api/study.csv', { cache: 'no-store' });
            return { status: own.status, type: own.headers.get('content-type'), text: await own.text(), bare: bare.status };
        }""")
        self.assertEqual(got["status"], 200)
        self.assertTrue(got["type"].startswith("text/csv"), got["type"])
        lines = got["text"].strip().splitlines()
        self.assertGreaterEqual(len(lines), 2, got["text"])
        row = next(ln for ln in lines[1:] if "Csv" in ln)  # lines[0] is the header row
        self.assertIn("25", row)
        self.assertIn("for the file", row)
        self.assertNotIn("Csv", lines[0])
        self.assertEqual(got["bare"], 401, "the CSV is personal: a browser that is not paired gets nothing")
        with self.page.expect_download() as dl:  # the button saves the same file
            self.page.get_by_role("button", name="Download CSV").click()
        self.assertRegex(dl.value.suggested_filename, r"^lunete-study-\d{4}-\d{2}-\d{2}\.csv$")
        self.shows("CSV downloaded")

    def test_study_says_what_is_wrong_with_a_time_and_logs_nothing(self):
        self.study_cli("add-line", "Typo", "--week", "1h")
        self.open_study()
        pg = self.page
        pg.select_option("#study-line", label="Typo")
        self.expected_errors.append("400")  # the server refuses the time; the browser may note the 400 in its console
        pg.fill("#study-time", "abc")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#study-status.bad")
        self.assertNotEqual(pg.text_content("#study-status").strip(), "")
        self.assertEqual(self.entries("Typo").count(), 0)
        self.assertEqual(self.card("Typo").locator(".study-big b").text_content(), "0 min")
        self.assertEqual(pg.input_value("#study-time"), "abc", "what was typed stays, so it can be fixed")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-time")  # focus stays in the form
        self.assertIn("Typo: 0 of 60 min", self.study_cli("list"))
        pg.fill("#study-time", "10m")  # fixing it works
        pg.keyboard.press("Enter")
        self.shows("Logged 10 min on Typo.")
        self.assertFalse(pg.evaluate("document.querySelector('#study-status').classList.contains('bad')"))

    def test_study_fits_a_phone_in_light_and_dark(self):
        self.study_cli("add-line", "Phone", "--week", "5h", "--piece", "Distributions=3-5h")
        words = ("slow reading of one long chapter with every new word written out twice " * 3)[:200]
        pasted = "https://example.org/" + "a" * 180  # the worst case: 200 characters with no space to break at
        self.study_cli("log", "Phone", "45m", "--note", words)
        self.study_cli("log", "Phone", "10m", "--note", pasted)
        pg = self.page
        pg.set_viewport_size({"width": 390, "height": 844})
        self.open_study()
        backgrounds = {}
        for scheme in ("light", "dark"):
            pg.emulate_media(color_scheme=scheme)
            self.entries("Phone").first.wait_for()
            self.assertTrue(pg.evaluate(f"matchMedia('(prefers-color-scheme: {scheme})').matches"))
            if backgrounds:  # the page follows the browser's scheme a moment after it changes
                pg.wait_for_function("was => getComputedStyle(document.body).backgroundColor !== was", arg=backgrounds["light"], timeout=5000)
            backgrounds[scheme] = pg.evaluate("getComputedStyle(document.body).backgroundColor")
            fit = pg.evaluate("({scroll: document.documentElement.scrollWidth, inner: innerWidth})")
            self.assertLessEqual(fit["scroll"], fit["inner"], f"{scheme}: the page scrolls sideways at 390 px")
            notes = self.entries("Phone").locator(".note")
            self.assertEqual(notes.count(), 2)
            for i in range(2):  # both 200 characters long
                note = notes.nth(i).evaluate("""n => { const r = n.getBoundingClientRect();
                    return {right: r.right, height: r.height, font: parseFloat(getComputedStyle(n).fontSize), text: n.textContent.length}; }""")
                self.assertEqual(note["text"], 200)
                self.assertLessEqual(note["right"], fit["inner"], f"{scheme}: a note runs past the screen edge")
                self.assertGreater(note["height"], 2.5 * note["font"], f"{scheme}: a 200-character note should wrap onto several lines")
        self.assertNotEqual(backgrounds["light"], backgrounds["dark"], "both schemes looked the same, so one was not tested")

    def study_get(self, path: str) -> str:
        """What the paired page gets from `path` (what a person's own browser would read)."""
        return self.page.evaluate("async p => (await fetch(p, { cache: 'no-store', headers: { 'X-Hlidskjalv-Key': OWNER.key } })).text()", path)

    def test_study_edits_a_session(self):
        self.study_cli("add-line", "Rewrite", "--week", "2h")
        self.study_cli("log", "Rewrite", "25m", "--note", "first pass")
        self.open_study()
        pg = self.page
        self.entries("Rewrite").get_by_role("button", name="Edit").click()
        form = pg.locator("form.study-entry.editing")
        form.wait_for()
        self.assertEqual((form.get_by_label("Minutes").input_value(), form.get_by_label("Note").input_value()), ("25", "first pass"))
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('aria-label')"), "Minutes")  # ready to type a new time
        form.get_by_label("Minutes").fill("40m")
        form.get_by_label("Note").fill("second pass")
        form.get_by_role("button", name="Save").click()
        self.shows("Entry saved.")
        self.assertEqual(pg.locator("form.study-entry.editing").count(), 0)
        row = self.entries("Rewrite")
        self.assertEqual(row.count(), 1)
        self.assertEqual((row.locator(".m").text_content(), row.locator(".note").text_content()), ("40 min", "second pass"))
        bar = self.card("Rewrite").locator('[role="progressbar"]')
        self.assertEqual((bar.get_attribute("aria-valuenow"), bar.get_attribute("aria-valuemax")), ("40", "120"))
        self.assertEqual(self.card("Rewrite").locator(".study-big b").text_content(), "40 min")
        self.assertRegex(self.card("Rewrite").locator(".study-weeks").get_attribute("aria-label"), r"40 min$")
        self.assertIn("Rewrite: 40 of 120 min", self.study_cli("list"))  # the store changed, not only the page
        # Cancel leaves the session as it was.
        row.get_by_role("button", name="Edit").click()
        pg.locator("form.study-entry.editing").get_by_label("Minutes").fill("5m")
        pg.locator("form.study-entry.editing").get_by_role("button", name="Cancel").click()
        self.assertEqual(self.entries("Rewrite").locator(".m").text_content(), "40 min")
        self.assertIn("Rewrite: 40 of 120 min", self.study_cli("list"))

    def test_study_target_change_marks_the_week_done(self):
        self.study_cli("add-line", "Goal", "--week", "2h")
        self.study_cli("log", "Goal", "30m")
        self.open_study()
        pg = self.page
        card = self.card("Goal")
        self.assertEqual(card.locator("header .chip").text_content(), "1 h 30 min to go")
        self.assertEqual(card.locator("header .chip.ok").count(), 0)
        card.get_by_role("button", name="Target 2 h a week · change").click()
        target = card.get_by_label("Weekly target for Goal, like 6h")
        self.assertEqual(target.input_value(), "2h")  # the form starts from the current target
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('aria-label')"), "Weekly target for Goal, like 6h")
        target.fill("30m")  # this week's 30 minutes already meet it
        card.get_by_role("button", name="Save").click()
        self.shows("Goal: 2 h → 30 min a week.")
        self.assertIn("done for this week", card.locator("header .chip.ok").text_content())
        bar = card.locator('[role="progressbar"]')
        self.assertEqual((bar.get_attribute("aria-valuenow"), bar.get_attribute("aria-valuemax")), ("30", "30"))
        self.assertEqual(card.get_by_role("button", name="Target 30 min a week · change").count(), 1)
        self.assertIn("Goal: 30 of 30 min this week  done for this week", self.study_cli("list"))
        # A target that is not a duration is refused, and the old one stays.
        self.expected_errors.append("400")  # the server refuses it; the browser may note the 400 in its console
        card.get_by_role("button", name="Target 30 min a week · change").click()
        card.get_by_label("Weekly target for Goal, like 6h").fill("soon")
        card.get_by_role("button", name="Save").click()
        pg.wait_for_selector("#study-status.bad")
        self.assertIn("write it like 6h, 90m or 1h30m", pg.text_content("#study-status"))
        self.assertEqual(card.get_by_label("Weekly target for Goal, like 6h").input_value(), "soon", "what was typed stays, so it can be fixed")
        card.get_by_role("button", name="Cancel").click()
        self.assertEqual(card.get_by_role("button", name="Target 30 min a week · change").count(), 1)
        self.assertIn("Goal: 30 of 30 min", self.study_cli("list"))

    def test_study_score_shows_in_the_chart_and_eleven_is_refused(self):
        today = time.strftime("%Y-%m-%d")
        check = time.strftime("%Y-%m-%d", time.localtime(time.time() + 14 * 86400))
        yesterday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
        self.study_cli("add-line", "Scores", "--week", "1h", "--check", check)
        self.study_cli("log", "Scores", "10m", "--score", "9", "--day", yesterday)
        self.study_cli("add-line", "Plain", "--week", "1h")  # no check dates, no scores: no score field
        self.open_study()
        pg = self.page
        pg.select_option("#study-line", label="Plain")
        self.assertEqual(pg.locator("#study-score").count(), 0)
        self.assertEqual(self.card("Plain").locator("svg.study-scores").count(), 0)
        pg.select_option("#study-line", label="Scores")
        pg.wait_for_selector("#study-score")
        self.assertEqual(pg.get_attribute("#study-score", "max"), "10")
        pg.fill("#study-time", "20m")
        pg.fill("#study-score", "7")
        pg.keyboard.press("Enter")
        self.shows("Logged 20 min on Scores.")
        card = self.card("Scores")
        self.assertEqual(self.entries("Scores").locator(".chip", has_text="/10").all_text_contents(), ["7/10", "9/10"])  # newest first
        chart = card.locator(".study-chart")
        self.assertEqual(chart.locator("svg.study-scores circle.dot").count(), 2)
        self.assertEqual(chart.locator("svg.study-scores polyline.path").count(), 1)  # two scores make a line
        self.assertEqual(chart.locator("svg.study-scores line.check").count(), 1)  # the check date, dashed
        label = chart.locator("svg.study-scores").get_attribute("aria-label")
        self.assertRegex(label, r"^Scores: .+ 9 of 10, .+ 7 of 10\. Checks: .+$")
        text = chart.locator("p").text_content()
        self.assertRegex(text, r"^Last: 7 of 10 on .+ · next check .+ \(dashed lines\)$")
        self.assertIn(today, self.study_get("/api/study.csv"))
        # 11 is past the field's own limit: the browser refuses to send it, and nothing is logged.
        pg.fill("#study-time", "5m")
        pg.fill("#study-score", "11")
        pg.keyboard.press("Enter")
        self.assertTrue(pg.evaluate("document.querySelector('#study-score').validity.rangeOverflow"))
        self.assertTrue(pg.evaluate("document.querySelector('#study-score').matches(':invalid')"))
        self.assertEqual(pg.input_value("#study-time"), "5m", "what was typed stays")
        self.assertEqual(self.entries("Scores").count(), 2)
        self.assertEqual(self.study_get("/api/study.csv").count(",Scores,"), 2)
        # The server says no too, for anything that does not come through the page's field.
        self.expected_errors.append("400")
        refused = pg.evaluate("""async ([line, day]) => {
            try { await OWNER.post('/api/study', { action: 'log', line, day, minutes: '5m', score: 11 }); return 'accepted'; }
            catch (e) { return e.message; }
        }""", [pg.input_value("#study-line"), today])
        self.assertIn("a whole number from 0 to 10", refused)
        self.assertEqual(self.study_get("/api/study.csv").count(",Scores,"), 2)

    def test_study_piece_gets_the_minutes_and_leaves_the_picker_when_done(self):
        self.study_cli("add-line", "Chapters", "--week", "5h", "--piece", "Reading=1-2h", "--piece", "Writing=2h")
        self.open_study()
        pg = self.page
        pg.select_option("#study-line", label="Chapters")
        pg.wait_for_selector("#study-piece")
        options = "() => [...document.querySelectorAll('#study-piece option')].map(o => o.textContent)"
        self.assertEqual(pg.evaluate(options), ["No piece", "Reading", "Writing"])
        pg.fill("#study-time", "30m")
        pg.select_option("#study-piece", label="Reading")
        pg.keyboard.press("Enter")
        self.shows("Logged 30 min on Chapters.")
        pieces = self.card("Chapters").locator("ul.study-pieces")
        self.assertEqual(pieces.get_attribute("aria-label"), "Chapters pieces")
        reading, writing = pieces.locator("li").nth(0), pieces.locator("li").nth(1)
        self.assertIn("Reading", reading.text_content())
        self.assertEqual(reading.locator(".n").text_content(), "30 min of 1–2 h")  # its own minutes against its estimate
        self.assertEqual(writing.locator(".n").text_content(), "0 min of 2 h")
        self.assertEqual(reading.locator(".bar i").get_attribute("style").replace(" ", "").rstrip(";"), "width:25.0%")  # 30 of the high 120
        self.assertEqual(self.card("Chapters").locator(".study-big b").text_content(), "30 min")  # and the line's own total
        self.assertIn("[ ] Reading: 30 min logged", self.study_cli("list"))
        self.assertRegex(self.study_get("/api/study.csv"), r"Chapters,30,,Reading,")
        # Ticking Reading done takes it out of the picker, and keeps its minutes.
        pieces.get_by_label("Reading done").check()
        self.shows("Reading: done.")
        self.assertEqual(pg.evaluate(options), ["No piece", "Writing"])
        self.assertEqual(pieces.locator("li.done").count(), 1)
        self.assertEqual(pieces.locator("li.done .n").text_content(), "30 min of 1–2 h")
        self.assertIn("[x] Reading: 30 min logged", self.study_cli("list"))
        pieces.get_by_label("Reading done").uncheck()  # open again
        self.shows("Reading: open again.")
        self.assertEqual(pg.evaluate(options), ["No piece", "Reading", "Writing"])
        self.assertIn("[ ] Reading: 30 min logged", self.study_cli("list"))

    def test_study_link_goes_with_the_session_into_the_csv(self):
        self.study_cli("add-line", "Links", "--week", "1h")
        self.open_study()
        pg = self.page
        pg.select_option("#study-line", label="Links")
        self.assertEqual(pg.locator("#study-url").count(), 0)  # a link is optional: its field is not there until asked for
        button = pg.get_by_role("button", name="Add a link")
        self.assertEqual(button.get_attribute("aria-expanded"), "false")
        button.click()
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-url")
        self.assertEqual(pg.get_by_role("button", name="No link").get_attribute("aria-expanded"), "true")
        pg.fill("#study-time", "15m")
        pg.fill("#study-url", "https://example.org/notes?page=2")
        pg.fill("#study-note", "article")
        pg.keyboard.press("Enter")
        self.shows("Logged 15 min on Links.")
        link = self.entries("Links").locator("a.study-url")
        self.assertEqual(link.get_attribute("href"), "https://example.org/notes?page=2")
        self.assertEqual(link.get_attribute("rel"), "noopener noreferrer")  # the new tab cannot reach back into this one
        self.assertEqual(link.get_attribute("target"), "_blank")
        self.assertRegex(self.study_get("/api/study.csv"), r"\n[\d-]+,Links,15,,,article,https://example\.org/notes\?page=2\n")
        # "No link" hides the field again and goes back to the time.
        pg.get_by_role("button", name="No link").click()
        self.assertEqual(pg.locator("#study-url").count(), 0)
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-time")
        # An address that is not a web address is refused and nothing is logged.
        self.expected_errors.append("400")
        pg.get_by_role("button", name="Add a link").click()
        pg.fill("#study-time", "5m")
        pg.fill("#study-url", "ftp://example.org/x")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#study-status.bad")
        self.assertIn("http://", pg.text_content("#study-status"))
        self.assertEqual(self.entries("Links").count(), 1)

    def test_study_adds_a_line_from_the_page(self):
        self.study_cli("add-line", "Base", "--week", "1h")  # the add form below is the one for a store that has a line
        self.open_study()
        pg = self.page
        self.assertEqual(pg.locator("#study-new-name").count(), 0)  # shown on request
        pg.get_by_role("button", name="Add a study line").click()
        self.assertEqual(pg.evaluate("document.activeElement.id"), "study-new-name")
        pg.fill("#study-new-name", "Fresh")
        pg.fill("#study-new-week", "90m")
        pg.keyboard.press("Enter")
        self.shows("Added Fresh.")
        card = self.card("Fresh")
        card.wait_for()
        self.assertEqual(card.locator(".study-big").text_content(), "0 min of 1 h 30 min this week")
        self.assertEqual(card.get_by_role("button", name="Target 1 h 30 min a week · change").count(), 1)
        self.assertEqual(pg.evaluate("document.querySelector('#study-line').selectedOptions[0].textContent"), "Fresh")  # the picker is on it
        self.assertEqual(pg.evaluate("JSON.parse(localStorage.getItem('arcade.study.line'))"), pg.input_value("#study-line"))  # remembered
        self.assertEqual(pg.locator("#study-new-name").count(), 0)  # the form closes
        self.assertIn("Fresh: 0 of 90 min", self.study_cli("list"))
        pg.fill("#study-time", "10m")  # and a session goes to it without choosing the line again
        pg.keyboard.press("Enter")
        self.shows("Logged 10 min on Fresh.")
        self.assertEqual(self.entries("Fresh").count(), 1)
        # No time given: the line has no weekly target.
        pg.get_by_role("button", name="Add a study line").click()
        pg.fill("#study-new-name", "Loose")
        pg.keyboard.press("Enter")
        self.shows("Added Loose.")
        self.assertEqual(self.card("Loose").get_by_role("button", name="Set a weekly target").count(), 1)
        self.assertEqual(self.card("Loose").locator('[role="progressbar"]').count(), 0)
        self.assertIn("Loose: 0 of 0 min", self.study_cli("list"))
        # A name that exists is refused.
        self.expected_errors.append("400")
        pg.get_by_role("button", name="Add a study line").click()
        pg.fill("#study-new-name", "fresh")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#study-status.bad")
        self.assertIn("exists", pg.text_content("#study-status"))
        self.assertEqual(pg.locator("article.study-card", has_text="Fresh").count(), 1)


class FirefoxTest(Dashboard, unittest.TestCase):
    engine = "firefox"


class WebKitTest(Dashboard, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
