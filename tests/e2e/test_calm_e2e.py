# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: Activity and Review show what needs you first, in real Firefox and WebKit.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_calm_e2e -v

The session is invented and put on the page directly (startWorld, the same call the live stream uses), so each test
says exactly which steps it is about.
"""

from __future__ import annotations

import unittest

from tests.e2e.test_e2e import Dashboard
from tests.e2e.test_start_e2e import harness

FORCE = "Replaces what is on GitHub with your copy. Save points that were only there can be lost."
PUT = """steps => {
  const t = Date.now() / 1000 - 600;
  const snap = { type: "snapshot", ts: t, project: "web-shop", files: [], git: true, branch: "main" };
  AL.list.clear(); AL.acks = new Set();
  startWorld(snap, steps.map((e, i) => ({ id: i + 1, ts: t + i * 10, ...e })));
  paintAlertBadge();
}"""


def cmd(text, agent="Codex"):
    return {"type": "command", "cmd": text, "cwd": ".", **({"actor": "ai", "agent": agent} if agent is not None else {})}


def ai(model="gpt-test"):
    return {"type": "ai_call", "route": "codex", "model": model, "local": False, "status": 200, "tokens_in": 10, "tokens_out": 5}


def file(path, kind="file_changed"):
    return {"type": kind, "path": path, "lines": 9, "added": 4, "removed": 0}


def risk(command, severity="high", agent="Codex", uid="r1"):
    return {"type": "alert", "uid": uid, "severity": severity, "source": "ai_commands", "title": f"{agent} ran a risky command",
            "detail": command + "\n• Overwrites history on GitHub. Other people's work can be lost.",
            "data": {"actor": {"kind": "ai", "name": agent}}}


SESSION = [file("src/cart.py"), file("src/shipping.py", "file_created"), ai(), cmd("python -m pytest -q"), ai(), cmd("git status"),
           {"type": "commit", "sha": "a1b2c3d", "message": "Round the cart total", "files_changed": 2}, cmd("npm run build"), ai(),
           cmd("git push --force origin main"), risk("git push --force origin main")]
GROUPS = """() => [...document.querySelectorAll('#world-slot .entries > *')].map(g => ({
  head: g.querySelector('h3')?.textContent || '', lines: [...g.querySelectorAll('.entry')].map(e => e.innerText.trim()) }))"""
SHOWN = "s => [...document.querySelectorAll(s)].some(e => e.checkVisibility())"


class Calm:
    def put(self, steps):
        self.pair()
        self.page.evaluate("showTab('live')")
        self.page.evaluate(PUT, steps)

    def text(self, selector):
        return " ".join(self.page.locator(selector).inner_text().split())

    def test_the_risky_step_is_on_top_until_it_is_marked_seen(self):
        self.put(SESSION)
        top = self.text("#look-slot")
        for want in ("Codex ran a force push to main", FORCE, "ago", "Mark seen"):
            self.assertIn(want, top)
        self.page.get_by_role("button", name="Mark seen: Codex ran a force push to main").click()
        self.page.wait_for_function("() => !document.querySelector('#look-slot').getClientRects().length")

    def test_with_nothing_risky_there_is_no_row_and_no_room_for_it(self):
        self.put([cmd("git status")])
        self.assertFalse(self.page.evaluate(SHOWN, "#look-slot"))

    def test_one_sentence_says_what_happened(self):
        self.put(SESSION)
        self.assertEqual(self.text("#world-slot .summary"), "Codex ran 4 commands, 2 files changed and 1 save point was made.")
        self.put([file("a.py"), cmd("ls", agent=None), cmd("ls", agent=""), cmd("ls", agent="Claude Code (subagent)")])
        self.assertEqual(self.text("#world-slot .summary"),
                         "Claude Code ran 1 command, an AI agent ran 1 command, you ran 1 command and 1 file changed.")
        self.put([])
        self.assertEqual(self.text("#world-slot .summary"), "No files have changed and no commands have run yet.")

    def test_commands_in_a_row_are_grouped_and_every_line_shows(self):
        self.put(SESSION)
        groups = self.page.evaluate(GROUPS)
        self.assertEqual([g["head"] for g in groups], ["Codex ran 2 commands", "Save point", "Codex ran 2 commands"])
        self.assertEqual(groups[0]["lines"], ["npm run build", "git push --force origin main Careful"])
        self.assertEqual(groups[2]["lines"], ["python -m pytest -q", "git status"])

    def test_every_step_is_one_click_away(self):
        self.put(SESSION)
        entries = self.page.locator("#world-slot .entry")
        button = self.page.get_by_role("button", name="Show every step")
        self.assertEqual(button.get_attribute("aria-pressed"), "false")
        button.click()
        self.assertEqual(button.get_attribute("aria-pressed"), "true")
        self.assertEqual(entries.count(), len(SESSION))
        self.assertIn("AI step: codex", self.text("#world-slot .entries"))
        button.click()
        self.assertEqual(entries.count(), 5)

    def test_sources_models_and_counts_are_one_click_away(self):
        self.put(SESSION)
        for hidden in ("#world-sub", "#sources", "#more-live .ribbon", "#more-live .stats"):
            self.assertFalse(self.page.evaluate(SHOWN, hidden), hidden)
        button = self.page.get_by_role("button", name="Sources, models and counts")
        button.click()
        self.assertEqual(button.get_attribute("aria-expanded"), "true")
        for shown in ("#world-sub", "#sources", "#more-live .ribbon", "#more-live .stats"):
            self.assertTrue(self.page.evaluate(SHOWN, shown), shown)
        button.click()
        self.assertFalse(self.page.evaluate(SHOWN, "#sources"))

    def test_a_force_push_says_it_replaces_what_is_on_github(self):
        summary = "c => explainCommand(c).summary"
        for command in ("git push --force origin main", "git push -f", "git -C x push origin +main", "git push --force-with-lease"):
            self.assertEqual(self.page.evaluate(summary, command), FORCE, command)
        for command in ("git push", "git push origin main && rm -f x"):
            self.assertIn("Uploads your save points to GitHub", self.page.evaluate(summary, command), command)

    def test_review_counts_the_waiting_sessions_and_says_each_thing_once(self):
        self.pair()
        self.page.evaluate("showTab('alerts')")
        self.page.wait_for_function("() => GATE.state === 'ready'")
        self.page.evaluate(PUT, [risk("git push --force origin main")])
        self.page.evaluate("""() => { const at = Date.now() / 1000 - 60, cwd = "/x/" + world.snapshot.project;
          const row = (session, title, more) => ({ session, title, cwd, at, open: "claude --resume " + session, ...more });
          GATE.questions = [row("b81d40f7-1", "Move the photos to WebP", { question: "Keep the JPEG files?" })];
          GATE.stalls = [row("5c0e7ab3-1", "Write the shipping page", { reason: "a usage limit", resets: "9:10pm", detail: "You've hit your limit" })];
          GATE.permissions = [{ session: "3f2a9c1e-1", title: "", message: "Claude needs your permission to use Bash", cwd: "/x/elsewhere", at }];
          paintGate(); renderAlerts(); }""")
        gate = self.text("#gate-slot")
        self.assertIn("3 sessions wait for you", gate)
        for gone in ("No command is waiting", "session b81d40f7", "session 5c0e7ab3", "Closed it?", "web-shop"):
            self.assertNotIn(gone, gate)
        for want in ("Claude Code session 3f2a9c1e", "elsewhere", "Stopped: a usage limit · resets 9:10pm", "Waiting on a permission answer"):
            self.assertIn(want, gate)
        self.assertEqual(gate.count("in VS Code or a terminal"), 1)
        self.assertIn("1 thing to look at", self.text("#alerts-slot"))
        self.assertIn(FORCE, self.text("#alerts-slot"))
        self.assertFalse(self.page.evaluate(SHOWN, "#alerts-slot .alerts-bar"))
        self.page.get_by_text("All alerts and filters").click()
        self.assertTrue(self.page.evaluate(SHOWN, "#alerts-slot .alerts-bar"))

    def test_a_phone_width_has_no_sideways_scroll(self):
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.put([cmd("python -m a_very_long_module_name_without_any_space " + "--option=" + "x" * 200),
                  file("src/" + "a_very_long_file_name_" * 6 + ".py"), risk("git push --force origin " + "b" * 90)])
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 390)


@harness
class FirefoxCalmTest(Calm, Dashboard, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitCalmTest(Calm, Dashboard, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
