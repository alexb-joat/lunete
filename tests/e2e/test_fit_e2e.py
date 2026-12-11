# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""End-to-end: the working page fits any window, with the first-visit window open and without it.

Ported from the design board's fit check: eleven window sizes from 320x568 to 2560x1440, and at each one
  - the page never scrolls sideways, and nothing inside it does;
  - no text is cut off: none runs past a box that hides overflow, and no line ends in an ellipsis;
  - every text is drawn in a face that is already loaded, not in a fallback;
  - every text is one of the sizes the page's type scale gives, and the first-visit window's own text (not its headings or
    step count) is the theme's text size (16 px) and code size (14 px);
  - the first-visit window sits in the middle of the screen, wholly inside it, with its heading in view.
Then the window stays open while the screen changes size under it.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_fit_e2e -v
"""

# ruff: noqa: E501 -- the in-page measuring script is JavaScript in a string; its lines are long
from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_first_visit_e2e import QUIET
from tests.e2e.test_start_e2e import harness

SIZES = [(320, 568), (360, 640), (390, 844), (844, 390), (768, 1024), (1024, 768), (1280, 600), (1366, 768), (1440, 900),
         (1920, 1080), (2560, 1440)]
LOOKS = ["graphite-light", "ledger-light", "tide-light", "graphite-dark", "ledger-dark", "tide-dark"]
TABS = ["Activity", "Replay", "Details", "Terminal", "Review", "Nodes", "Log"]

# Runs in the page and returns every way it does not fit the window it is in. `want` is the window's text and code size.
# Two boxes are made to scroll sideways: a command to copy (it must not wrap) and a table of figures. Both keep every
# word reachable by scrolling; nothing else may scroll sideways.
KEEPS = ".cmd, .tablewrap"
FIT = """([want, KEEPS]) => {
  const out = { sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth, cut: [], size: [], face: [],
                scrolls: [], texts: 0, pop: null };
  const root = getComputedStyle(document.documentElement), px = v => parseFloat(v);
  const fs = px(root.getPropertyValue('--fs')) * px(root.getPropertyValue('--fz') || 1), fm = px(root.getPropertyValue('--fs-mono')) * px(root.getPropertyValue('--fz') || 1);
  // the page's type scale: every size the stylesheet writes as a multiple of --u or --um, and the two base sizes
  const scale = new Set([fs, fm]);
  const walk = rules => { for (const r of rules) { if (r.cssRules) walk(r.cssRules);
    const m = /font(?:-size)?:\\s*calc\\(var\\(--(u|um)\\) \\* ([\\d.]+)\\)/.exec(r.cssText || ''); if (m) scale.add(m[1] === 'u' ? fs / 15 * +m[2] : fm / 13 * +m[2]); } };
  for (const sh of document.styleSheets) { try { walk(sh.cssRules); } catch (e) { /* a sheet from another origin */ } }
  const loaded = new Set([...document.fonts].filter(f => f.status === 'loaded').map(f => f.family.replace(/"/g, '')));
  const first = ff => ff.split(',')[0].trim().replace(/["']/g, '');
  const where = el => { let s = el.tagName.toLowerCase() + (typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\\s+/)[0] : '') + (el.id ? '#' + el.id : '');
    const v = el.closest('[id^="view-"]'); return (v ? v.id + ' ' : '') + s; };
  const shown = el => { for (let e = el; e && e !== document.documentElement; e = e.parentElement) { const s = getComputedStyle(e);
    if (s.display === 'none' || s.visibility === 'hidden' || +s.opacity === 0 || e.hidden) return false; } return true; };
  const hiddenText = el => { for (let e = el; e && e !== document.body; e = e.parentElement) if (e.classList.contains('sr') || getComputedStyle(e).clipPath.includes('inset(50%')) return true; return false; };  // for screen readers only
  const clipper = el => { for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) { const s = getComputedStyle(e);
    if (s.overflowX !== 'visible' || s.overflowY !== 'visible') return { e, s }; } return null; };
  const textRects = el => { const r = document.createRange(), rs = []; for (const n of el.childNodes) if (n.nodeType === 3 && n.textContent.trim()) { r.selectNodeContents(n); rs.push(...r.getClientRects()); } return rs; };
  const hides = v => v === 'hidden' || v === 'clip';
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('svg,script,style,noscript,template')) continue;
    const s = getComputedStyle(el);
    if (!el.matches(KEEPS) && (s.overflowX === 'auto' || s.overflowX === 'scroll') && el.scrollWidth > el.clientWidth + 1 && shown(el)) out.scrolls.push(`${where(el)} by ${el.scrollWidth - el.clientWidth} px`);
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own || !shown(el) || hiddenText(el)) continue;
    const rects = textRects(el).filter(r => r.width > 0.5 && r.height > 0.5);
    if (!rects.length) continue;
    out.texts++;
    const sample = `"${el.textContent.trim().slice(0, 28)}"`, size = px(s.fontSize);
    const mono = first(root.getPropertyValue('--mono') || ''), fam = first(s.fontFamily), isCode = mono && fam === mono;
    const inWin = !!el.closest('#setup-win, #setup-done') && !el.matches('h1,h2,h3,.eyebrow');  // the headings and the step count take the scale
    if (inWin ? Math.abs(size - (isCode ? want.code : want.text)) > 0.05 : ![...scale].some(v => Math.abs(v - size) < 0.1))
      out.size.push(`${where(el)} ${sample} is ${Math.round(size * 100) / 100} px${inWin ? `, the window's ${isCode ? 'code' : 'text'} wants ${isCode ? want.code : want.text}` : ', not a size of the type scale'}`);
    if (!loaded.has(fam)) out.face.push(`${where(el)} ${sample} asks for ${fam}, which is not loaded`);
    if (s.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) out.cut.push(`${where(el)} ${sample} ends in an ellipsis`);
    if ((hides(s.overflowX) && el.scrollWidth > el.clientWidth + 1) || (hides(s.overflowY) && el.scrollHeight > el.clientHeight + 1))
      out.cut.push(`${where(el)} ${sample} is cut by its own box (${el.scrollWidth - el.clientWidth} px wide, ${el.scrollHeight - el.clientHeight} px high)`);
    const c = clipper(el);
    if (c && (hides(c.s.overflowX) || hides(c.s.overflowY))) {
      const b = c.e.getBoundingClientRect(), bl = parseFloat(c.s.borderLeftWidth), bt = parseFloat(c.s.borderTopWidth);
      const box = { l: b.left + bl, t: b.top + bt, r: b.left + bl + c.e.clientWidth, b: b.top + bt + c.e.clientHeight };
      for (const r of rects) {
        if ((hides(c.s.overflowX) && (r.left < box.l - 1 || r.right > box.r + 1)) || (hides(c.s.overflowY) && (r.top < box.t - 1 || r.bottom > box.b + 1))) {
          out.cut.push(`${where(el)} ${sample} runs past ${where(c.e)} (${Math.round(r.right - box.r)} px right, ${Math.round(r.bottom - box.b)} px down)`); break; } }
    }
  }
  const pop = [...document.querySelectorAll('#setup-win, #setup-done')].find(x => !x.hidden && shown(x));
  if (pop) {
    const r = pop.getBoundingClientRect(), h = [...pop.querySelectorAll('h2')].find(x => x.getClientRects().length).getBoundingClientRect();
    out.pop = { id: pop.id, dx: Math.round(Math.abs((r.left + r.right) / 2 - innerWidth / 2)), dy: Math.round(Math.abs((r.top + r.bottom) / 2 - innerHeight / 2)),
      inside: r.top >= -0.5 && r.left >= -0.5 && r.bottom <= innerHeight + 0.5 && r.right <= innerWidth + 0.5,
      heading: h.top >= r.top - 0.5 && h.bottom <= r.bottom + 0.5 && h.height > 0, w: Math.round(r.width), h: Math.round(r.height) };
  }
  return out;
}"""
# A page with one fault of each kind planted in it: the check has to see all four, or it proves nothing.
PLANT = """() => {
  const d = document.createElement('div'); d.id = 'planted';
  d.innerHTML = '<p style="width:60px;overflow:hidden;white-space:nowrap">A label far too long for its box</p>' +
    '<p style="font-size:21px">Twentyone px</p><p style="font-family:Nope,serif">Nope</p>' +
    '<div style="width:50px;overflow:auto"><span style="display:inline-block;width:200px">wide</span></div>';
  document.body.append(d);
}"""
# The tab buttons that cover one another (a name that runs under its neighbour).
TABS_OVERLAP = """() => { const b = [...document.querySelectorAll('#nav [role="tab"]')].filter(t => t.getClientRects().length).map(t => [t.getAttribute('aria-label'), t.getBoundingClientRect()]);
  const out = []; for (let i = 0; i < b.length; i++) for (let j = i + 1; j < b.length; j++) { const [n, a] = b[i], [m, c] = b[j];
    if (a.left < c.right - 0.5 && c.left < a.right - 0.5 && a.top < c.bottom - 0.5 && c.top < a.bottom - 0.5) out.push(`${n} and ${m}`); } return out; }"""
WANT = {"text": 16, "code": 14}


def problems(f: dict) -> list[str]:
    """What a measurement found wrong, one line each."""
    out = []
    if f["sideways"] > 0:
        out.append(f"the page scrolls sideways by {f['sideways']} px")
    for kind, found in (("cut off", f["cut"]), ("size", f["size"]), ("face", f["face"]), ("scrolls sideways inside", f["scrolls"])):
        out += [f"{kind}: {x}" for x in found[:4]]
        if len(found) > 4:
            out.append(f"{kind}: {len(found) - 4} more")
    p = f["pop"]
    if p and (p["dx"] > 1 or p["dy"] > 1 or not p["inside"] or not p["heading"]):
        out.append(f"the window is not centred inside the screen with its heading in view: {p}")
    return out


class Fit:
    settings_file = {"version": 1}  # a fresh Lunete: the first-visit window opens
    first_visit = True

    def settle(self) -> None:
        self.page.evaluate("async () => { await document.fonts.ready; }")
        self.page.evaluate(QUIET)

    def measure(self, where: str) -> int:
        self.settle()
        f = self.page.evaluate(FIT, [WANT, KEEPS])
        self.assertEqual(problems(f), [], where)
        self.assertGreater(f["texts"], 5, f"{where}: the check saw hardly any text")
        return f["texts"]

    def resize(self, w: int, h: int) -> None:
        self.page.set_viewport_size({"width": w, "height": h})
        self.page.wait_for_timeout(120)

    def pick(self, kind: str, value: str) -> None:
        self.page.click(f'#setup .opt[data-kind="{kind}"][data-v="{value}"]')
        self.settle()

    def opened(self) -> None:
        self.page.wait_for_function("() => SETUP.el && !SETUP.el.hidden", timeout=15000)
        self.settle()

    def test_the_check_sees_a_planted_fault_of_each_kind(self):
        self.opened()
        self.page.keyboard.press("Escape")
        self.page.wait_for_function("() => SETUP.el.hidden", timeout=5000)
        self.page.evaluate(PLANT)
        self.settle()
        f = self.page.evaluate(FIT, [WANT, KEEPS])
        has = lambda items, text: any(text in x for x in items)  # noqa: E731
        caught = {"cut": has(f["cut"], "A label far"), "size": has(f["size"], "Twentyone"), "face": has(f["face"], "Nope"),
                  "scroll": any("div#planted" in x or "div by" in x for x in f["scrolls"])}
        self.assertTrue(all(caught.values()), caught)
        self.assertTrue(problems(f), "a planted fault must fail the check")

    def test_every_size_fits_with_the_window_open_and_without_it(self):
        texts = 0
        for i, (w, h) in enumerate(SIZES):
            at, look = f"{self.engine} {w}x{h}", LOOKS[i % len(LOOKS)]  # a different look at each size, so all six are seen
            self.resize(w, h)
            self.page.reload()
            self.opened()
            texts += self.measure(f"{at}: department step")
            self.pick("dept", "other")  # the general start: every tab is there to visit
            texts += self.measure(f"{at}: look step")
            self.pick("look", look)
            texts += self.measure(f"{at}: You're set")
            self.page.click("#setup-start")
            self.settle()
            for tab in TABS:
                self.page.click(f'#nav [role="tab"][aria-label="{tab}"]')
                texts += self.measure(f"{at}: {look}, {tab}")
            for pos in ("top", "bottom", "left"):  # the bar with its names written out, wherever it sits
                self.page.evaluate("p => applyLayout({ ...PREFS.layout, nav_position: p, nav_labels: true })", pos)
                self.page.click('#nav [role="tab"][aria-label="Activity"]')
                texts += self.measure(f"{at}: {look}, names on the {pos} bar")
                self.assertEqual(self.page.evaluate(TABS_OVERLAP), [], f"{at}: tabs on top of each other, names on the {pos} bar")
            self.page.evaluate("applyLayout({ ...PREFS.layout, nav_position: 'top', nav_labels: false })")
            self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
        self.assertGreater(texts, 1000)

    def test_the_window_follows_the_screen_when_it_changes_size_under_it(self):
        self.opened()
        for w, h in [(390, 844), (844, 390), (320, 568), (1920, 1080)]:
            self.resize(w, h)
            self.measure(f"{self.engine}: department step resized to {w}x{h}")
        self.pick("dept", "design")
        for w, h in [(360, 640), (1280, 600), (2560, 1440)]:
            self.resize(w, h)
            self.measure(f"{self.engine}: look step resized to {w}x{h}")
        self.pick("look", "tide-dark")
        for w, h in [(390, 844), (1366, 768)]:
            self.resize(w, h)
            self.measure(f"{self.engine}: You're set resized to {w}x{h}")


@harness
class FirefoxFitTest(Fit, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitFitTest(Fit, Dashboard, unittest.TestCase):
    engine = "webkit"
