# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: "Waiting on you" in Review, in real Firefox and WebKit, with a fake hook standing in for Claude Code.

Off by default, like test_e2e.py (same harness, same requirements):

    LUNETE_E2E=1 python -m unittest tests.e2e.test_gate_e2e -v

The Lunete is the real `lunete watch` with the gate switched on. The fake hook is what `python3 -m lunete gate check` does
after it has judged a command risky: a POST to /api/gate with the gate token from the data folder, held until someone
answers. It runs on a thread, so the page can be driven meanwhile. No real Claude Code, no real settings file.
"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from lunete import gate
from tests.e2e.test_e2e import ROOT, Dashboard
from tests.e2e.test_start_e2e import harness

RM = "rm -rf build"
PENDING = "fetch('/api/gate', {headers: {'X-Lunete-Key': OWNER.key}}).then(r => r.json()).then(j => j.pending)"
ACTIVITY_ROWS = "[...document.querySelectorAll('#world-slot .entries .entry')].map(e => e.querySelector('.t')?.textContent.trim() ?? '')"
CARDS = "document.querySelectorAll('.gate-card')"


class FakeHook:
    """One held request, as the hook makes it. `.wait()` is Lunete's reply once a person (or the wait) has answered."""

    def __init__(self, test, command=RM, session="sess-a", mode="default", cwd="/work/shop"):
        self.answer, self.status, self.error = None, None, None
        port = int(test.url.rstrip("/").rsplit(":", 1)[1])
        token = (test.data / "gate-token").read_text().strip()
        self.tool = f"toolu_{session}_{time.time_ns()}"
        body = {"session_id": session, "cwd": cwd, "permission_mode": mode, "tool_use_id": self.tool,
                "command": command}

        payload = json.dumps(body).encode()
        signature = gate.sign_request(token, payload)  # the hook sends a signature of its request, never the key

        def post():
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
            try:
                conn.request("POST", "/api/gate", payload, {"Content-Type": "application/json", "X-Lunete-Gate": signature})
                resp = conn.getresponse()
                self.status, self.answer = resp.status, json.loads(resp.read() or b"{}")
            except Exception as e:  # noqa: BLE001 -- reported by the test that waits for the answer
                self.error = e
            finally:
                conn.close()
        self.thread = threading.Thread(target=post, daemon=True)
        self.thread.start()
        test.addCleanup(self.thread.join, 0)

    def wait(self, seconds: float = 20):
        self.thread.join(seconds)
        if self.thread.is_alive():
            raise AssertionError("the fake hook was never answered")
        if self.error:
            raise self.error
        return self.answer


class GateHarness(Dashboard):
    """Dashboard's Lunete and browser, plus what talking to the gate needs. Each test leaves nothing waiting."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.drain)

    def api(self, method, path, body=None):
        from lunete.auth import issue_pair_code
        port = int(self.url.rstrip("/").rsplit(":", 1)[1])
        origin = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        if not getattr(type(self), "_key", None):
            c.request("POST", "/api/pair", json.dumps({"code": issue_pair_code(self.data)}), origin)
            type(self)._key = json.loads(c.getresponse().read())["token"]
        c.request(method, path, json.dumps(body) if body is not None else None, {**origin, "X-Lunete-Key": type(self)._key})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def drain(self):
        """Deny whatever a test left waiting, so the next test starts with an empty list."""
        for _ in range(20):
            pending = self.api("GET", "/api/gate")[1].get("pending", [])
            if not pending:
                return
            for p in pending:
                if not p["queued"]:
                    self.api("POST", "/api/gate/decide", {"id": p["id"], "decision": "deny"})
            time.sleep(0.1)

    def open_review(self):
        self.pair("review")
        self.page.wait_for_function("() => document.querySelector('#gate-h') && !document.querySelector('.gate-lead')?.textContent.startsWith('Reading')",
                                    timeout=15000)

    def wait_cards(self, n: int):
        self.page.wait_for_function(f"n => {CARDS}.length === n", arg=n, timeout=15000)


@harness
class GateActivity(GateHarness):
    """Step 3: an approval event is not a row in Activity, and nothing there is untitled."""

    def test_a_gate_request_adds_no_row_to_activity(self):
        self.pair()
        before = self.page.evaluate(ACTIVITY_ROWS)
        hook = FakeHook(self)
        self.page.wait_for_function(f"() => {PENDING}.then(p => p.length === 1)", timeout=15000)
        time.sleep(1)  # the event has reached the page by now
        rows = self.page.evaluate(ACTIVITY_ROWS)
        self.assertEqual(rows, before)
        self.assertNotIn("", rows)  # no untitled row, now or ever
        pending = self.page.evaluate(f"() => {PENDING}")
        self.page.evaluate("async id => OWNER.post('/api/gate/decide', {id, decision: 'deny'})", pending[0]["id"])
        self.assertEqual(hook.wait()["decision"], "deny")


@harness
class GateCards(GateHarness):
    def test_a_card_hides_no_command_and_no_character(self):
        self.open_review()
        rest = " && grep -c 'API_KEY=' .env && echo MIDDLE && echo 'done' && TOKEN="
        FakeHook(self, command=RM + " \u202e# gpj.sotohp\u202c" + rest + "pw next")
        self.wait_cards(1)
        text = self.page.locator(".gate-card").inner_text()
        self.assertIn(RM + " \u27e8U+202E\u27e9# gpj.sotohp\u27e8U+202C\u27e9" + rest + "\u2022\u2022\u2022 next", text)
        self.assertIn("It has characters you can't see", text)
        self.assertNotIn("\u202e", self.page.content())

    def test_a_long_path_wraps_on_the_card_beside_the_project_and_the_worktree(self):
        long = "/srv/customers/north-harbour/bookings/archive/2026/december/exports/for-the-accountant"
        shop = self.tmp / "corner\u202eshop"
        tree = shop / ".claude" / "worktrees" / ("fix-cart-" * 9 + "x")
        tree.mkdir(parents=True)
        (tree / ".git").write_text(f"gitdir: {shop}/.git/worktrees/x\n", encoding="utf-8")
        self.open_review()
        FakeHook(self, command=f"{RM} {long} \u202e && TOKEN=pw next", cwd=str(tree))
        self.wait_cards(1)
        card = self.page.locator(".gate-card")
        for width in (1360, 390):
            self.page.set_viewport_size({"width": width, "height": 844})
            text = card.inner_text()
            self.assertIn(f"{long} \u27e8U+202E\u27e9 && TOKEN=\u2022\u2022\u2022 next", text)
            self.assertIn("corner\u27e8U+202E\u27e9shop", text)
            left, right, cut, widest = card.evaluate(
                "c => { const b = c.getBoundingClientRect(); return [b.left, b.right, c.scrollWidth - c.clientWidth,"
                " Math.max(...[...c.querySelectorAll('*')].map(e => e.getBoundingClientRect().right))]; }")
            self.assertGreaterEqual(left, 0)
            self.assertLessEqual(right, width)
            self.assertLessEqual(cut, 1)  # nothing is cut off at its side
            self.assertLessEqual(widest, right + 1)
            if folder := os.environ.get("LUNETE_E2E_SHOTS"):
                card.screenshot(path=str(Path(folder) / f"{self.engine}-card-{width}.png"))
        self.assertNotIn("\u202e", self.page.content())

    def test_a_card_shows_the_command_in_plain_words_at_the_top_of_review(self):
        shop = self.tmp / "shop"
        (shop / "build" / "deep").mkdir(parents=True)
        (shop / "build" / "a.txt").write_text("x" * 2000)
        self.open_review()
        title = self.page.title()
        hook = FakeHook(self, cwd=str(shop))
        self.wait_cards(1)
        card = self.page.locator(".gate-card")
        text = card.inner_text()
        for want in (RM, "Deletes files. No recycle bin", "Deletes files and folders for good", "Careful", "wants to run this command",
                     "This session is paused until you answer.", "If nobody answers, Claude Code takes over", "shop",
                     "It would delete", "build/", "3 items", "Allow means Lunete won't stop it"):
            self.assertIn(want, text)
        self.assertNotIn("characters you can't see", text)
        self.assertTrue((shop / "build" / "a.txt").exists())  # measuring deleted nothing
        top = self.page.evaluate("() => ({ card: document.querySelector('.gate-card').getBoundingClientRect().top,"
                                 " alerts: document.querySelector('#alerts-slot').getBoundingClientRect().top })")
        self.assertLess(top["card"], top["alerts"])  # above everything else in Review
        self.assertEqual(self.page.title(), title)  # no count in the tab title
        self.assertTrue(self.page.evaluate("document.querySelector('#alerts-n').hidden"))  # and no badge
        self.assertNotRegex(self.page.locator("#gate-slot").inner_text(), r"\b\d+\s*(s|sec|seconds|min)\b")  # no countdown
        hook.thread.join(0)

    def test_a_mode_that_cannot_ask_says_the_command_is_refused(self):
        self.open_review()
        FakeHook(self, mode="bypassPermissions")
        self.wait_cards(1)
        self.assertIn("If nobody answers, the command is refused.", self.page.locator(".gate-card").inner_text())

    def test_deny_with_a_reason_returns_deny_carrying_it(self):
        self.open_review()
        hook = FakeHook(self)
        self.wait_cards(1)
        self.page.fill(".gate-reason", "wrong folder, this is the real build")
        self.page.click(".gate-card [data-role=deny]")
        answer = hook.wait()
        self.assertEqual(answer["decision"], "deny")
        self.assertEqual(answer["reason"], "A person denied this in Lunete: wrong folder, this is the real build")
        self.wait_cards(0)
        self.shows("You denied")  # a short line says what happened

    def test_allow_returns_allow_and_says_lunete_wont_stop_it(self):
        self.open_review()
        hook = FakeHook(self)
        self.wait_cards(1)
        self.page.click(".gate-card [data-role=allow]")
        self.assertEqual(hook.wait()["decision"], "allow")
        self.wait_cards(0)
        self.shows("Lunete won't stop this command")  # the same words whether the stream's event or the reply to Allow gets there first

    def test_after_allow_the_line_the_next_card_and_the_log_say_how_it_ended(self):
        from tests.test_gate_result import result_line
        transcript = self.home / ".claude" / "projects" / "-work-shop" / "sess-after.jsonl"  # another project than the watched one
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("")
        self.addCleanup(transcript.unlink, True)

        def ended(hook, *args, **more):
            with transcript.open("a", encoding="utf-8") as f:
                f.write(result_line(hook.tool, *args, **more) + "\n")
        self.open_review()
        first = FakeHook(self, session="sess-after")
        self.wait_cards(1)
        self.assertEqual(self.page.locator(".gate-earlier").count(), 0)
        self.page.click(".gate-card [data-role=allow]")
        self.assertEqual(first.wait()["decision"], "allow")
        self.shows("Lunete won't stop this command")
        ended(first, "Exit code 1\nrm: cannot remove 'build': Permission denied", error=True)
        self.shows("It ran and failed with exit code 1. It said: “rm: cannot remove 'build': Permission denied”")
        self.assertEqual(self.page.locator(".gate-notes li.bad").count(), 1)
        again = FakeHook(self, session="sess-after")
        self.wait_cards(1)
        self.assertIn("You allowed this same command once in this session and it failed with exit code 1.",
                      self.page.locator(".gate-card .gate-earlier").inner_text())
        self.page.click(".gate-card [data-role=allow]")
        self.assertEqual(again.wait()["decision"], "allow")
        ended(again, "")
        self.shows("It ran, and Claude Code reported no error.")
        self.page.click("#tab-log")
        self.page.wait_for_function("() => document.querySelectorAll('#log-slot .gate-result').length >= 2", timeout=10000)
        lines = self.page.locator("#log-slot .gate-result").all_inner_texts()[:2]
        self.assertEqual(lines[0], "After your Allow: It ran, and Claude Code reported no error.")
        self.assertTrue(lines[1].startswith("After your Allow: It ran and failed with exit code 1."), lines[1])

    def test_a_second_session_is_its_own_card_and_a_same_session_item_is_queued(self):
        self.open_review()
        a1 = FakeHook(self, command="rm -rf build", session="sess-a")
        self.wait_cards(1)
        b1 = FakeHook(self, command="sudo systemctl stop nginx", session="sess-b")
        self.wait_cards(2)
        a2 = FakeHook(self, command="rm -rf dist", session="sess-a")
        self.page.wait_for_selector(".gate-queued")
        self.assertEqual(self.page.evaluate(f"{CARDS}.length"), 2)  # the second item of sess-a is no card ...
        self.assertEqual(self.page.evaluate("document.querySelectorAll('.gate-queued button, .gate-queued input').length"), 0)  # ... has no buttons
        self.assertIn("rm -rf dist", self.page.locator(".gate-queued").inner_text())
        self.assertIn("waiting behind", self.page.locator(".gate-queued").inner_text())
        texts = self.page.evaluate(f"[...{CARDS}].map(c => c.innerText)")
        self.assertTrue(any("rm -rf build" in t for t in texts) and any("systemctl stop nginx" in t for t in texts), texts)
        self.page.locator(".gate-card", has_text="rm -rf build").locator("[data-role=deny]").click()  # answering the first brings the queued one forward
        self.assertEqual(a1.wait()["decision"], "deny")
        self.page.wait_for_function("() => !document.querySelector('.gate-queued') && document.querySelectorAll('.gate-card').length === 2", timeout=15000)
        self.assertIn("rm -rf dist", self.page.locator("#gate-slot").inner_text())
        self.page.locator(".gate-card", has_text="rm -rf dist").locator("[data-role=allow]").click()
        self.assertEqual(a2.wait()["decision"], "allow")
        self.page.locator(".gate-card", has_text="nginx").locator("[data-role=deny]").click()
        self.assertEqual(b1.wait()["decision"], "deny")
        self.wait_cards(0)

    def test_a_allows_and_d_denies_the_focused_card(self):
        self.open_review()
        first, second = FakeHook(self, session="sess-a"), FakeHook(self, command="rm -rf dist", session="sess-b")
        self.wait_cards(2)
        self.page.locator(".gate-card", has_text="rm -rf dist").focus()
        self.page.keyboard.press("d")
        self.assertEqual(second.wait()["decision"], "deny")
        self.wait_cards(1)
        self.page.keyboard.press("a")  # focus left with the card that went: no card has it, so nothing is allowed by accident
        time.sleep(0.5)
        self.assertEqual(self.page.evaluate(f"{CARDS}.length"), 1)
        self.assertTrue(first.thread.is_alive())
        self.page.locator(".gate-card").focus()
        self.page.keyboard.press("a")
        self.assertEqual(first.wait()["decision"], "allow")

    def test_one_tab_leaves_the_command_and_arrows_walk_its_words(self):
        self.open_review()
        hook = FakeHook(self, command="npm publish --access public\nrm -rf build")
        self.wait_cards(1)
        words = self.page.locator(".gate-card .cmd .tok")
        here = "() => [...document.querySelectorAll('.gate-card .cmd .tok')].indexOf(document.activeElement)"
        last = words.count() - 1
        words.first.focus()
        for key, at in (("ArrowLeft", 0), ("ArrowRight", 1), ("End", last), ("ArrowRight", last), ("Home", 0), ("ArrowRight", 1)):
            self.page.keyboard.press(key)
            self.assertEqual(self.page.evaluate(here), at, key)
        self.assertIn("Arrow keys", self.page.locator("#tip").inner_text())
        self.page.keyboard.press("Tab")
        self.assertEqual(self.page.evaluate(here), -1, "one Tab leaves the command")
        self.page.keyboard.press("Shift+Tab")
        self.assertEqual(self.page.evaluate(here), 1, "and Shift+Tab comes back to the word it left")
        self.page.keyboard.press("d")
        self.assertEqual(hook.wait()["decision"], "deny")

    def test_typing_a_reason_with_a_or_d_in_it_answers_nothing(self):
        self.open_review()
        hook = FakeHook(self)
        self.wait_cards(1)
        self.page.click(".gate-reason")
        self.page.keyboard.type("add a dash")
        self.assertEqual(self.page.input_value(".gate-reason"), "add a dash")
        self.assertTrue(hook.thread.is_alive())

    def test_a_request_answered_elsewhere_leaves_its_card_with_a_line(self):
        self.open_review()
        hook = FakeHook(self)
        self.wait_cards(1)
        item = self.api("GET", "/api/gate")[1]["pending"][0]
        self.assertEqual(self.api("POST", "/api/gate/decide", {"id": item["id"], "decision": "deny"})[0], 200)  # another page
        self.assertEqual(hook.wait()["decision"], "deny")
        self.wait_cards(0)
        self.shows("You denied")

    def test_a_session_waiting_on_a_question_is_listed_under_the_cards_with_no_button(self):
        from lunete.sources import claude_code_project_dir
        from tests.test_questions import answer, ask, write
        transcript = claude_code_project_dir(self.project.resolve(), self.home / ".claude") / "sess-question-1.jsonl"
        write(transcript, ask("toolu_q1", "Which database should it use?", cwd=str(self.project)))
        self.addCleanup(transcript.unlink, True)
        self.open_review()
        self.shows("Which database should it use?")
        q = self.page.locator(".gate-q")
        for want in ("Answer it where the session runs, in VS Code or a terminal.", "session sess-que", "1 session waits for you"):
            self.assertIn(want, self.page.locator("#gate-slot").inner_text())
        self.assertEqual(q.count(), 1)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('.gate-q button, .gate-q input, .gate-q a').length"), 0)  # no button writes anything
        write(transcript, ask("toolu_q1", "Which database should it use?", cwd=str(self.project)), answer("toolu_q1"))
        self.page.reload()
        self.page.wait_for_function("() => document.querySelector('#gate-h') && !document.querySelector('.gate-lead')?.textContent.startsWith('Reading')",
                                    timeout=15000)
        self.assertEqual(self.page.locator(".gate-q").count(), 0)  # answered in VS Code: gone

    def test_a_session_waiting_on_a_permission_prompt_is_listed_until_it_moves_on(self):
        import time

        from lunete import permission_prompts
        from lunete.sources import claude_code_project_dir
        from tests.test_permission_prompts import event, turn
        transcript = claude_code_project_dir(self.project.resolve(), self.home / ".claude") / "sess-perm-1.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        transcript.write_text(turn("assistant", now - 30))
        self.addCleanup(transcript.unlink, True)
        permission_prompts.record(self.data, event(transcript, session="sess-perm-1", cwd=str(self.project)), now=now - 24)
        self.addCleanup((self.data / permission_prompts.FILE).unlink, True)
        self.open_review()
        self.shows("Waiting on a permission answer")
        slot = self.page.locator("#gate-slot").inner_text()
        for want in ("Claude needs your permission to use Bash", "session sess-per", "Answer it where the session runs",
                     "1 session waits for you"):
            self.assertIn(want, slot)
        self.assertNotIn("Nothing is waiting for you", slot)
        self.assertNotIn("No command is waiting", slot)
        self.assertEqual(self.page.locator(".gate-perm").count(), 1)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('.gate-perm button, .gate-perm input, .gate-perm a').length"), 0)
        with transcript.open("a") as f:
            f.write(turn("user", time.time()))  # the answer: the tool's result
        self.page.reload()
        self.page.wait_for_function("() => document.querySelector('#gate-h') && !document.querySelector('.gate-lead')?.textContent.startsWith('Reading')",
                                    timeout=15000)
        self.assertEqual(self.page.locator(".gate-perm").count(), 0)
        self.assertIn("Nothing is waiting for you", self.page.locator("#gate-slot").inner_text())

    def test_a_waiting_session_shows_its_name_and_copies_the_command_that_opens_it(self):
        from lunete.sources import claude_code_project_dir
        from tests.test_questions import ask, write
        session = "3f2a9c1e-5b7d-4c11-9a52-0d6e8f1b2c34"
        transcript = claude_code_project_dir(self.project.resolve(), self.home / ".claude") / f"{session}.jsonl"
        write(transcript, ask("toolu_q1", "Which database should it use?", cwd=str(self.project)),
              {"type": "ai-title", "aiTitle": "Fix the cart total", "sessionId": session})
        self.addCleanup(transcript.unlink, True)
        self.open_review()
        self.shows("Which database should it use?")
        self.assertEqual(self.page.locator(".gate-q .gate-name").inner_text(), "Fix the cart total")
        self.page.click(".gate-reopen button")
        self.assertIn(f"claude --resume {session}", self.page.locator(".toast").last.inner_text())  # copied, or shown when it can't be

    def test_a_session_stopped_on_a_limit_is_listed_with_its_reset_time_and_no_button(self):
        from lunete.sources import claude_code_project_dir
        from tests.test_stalls import prompt_line, stop_line
        transcript = claude_code_project_dir(self.project.resolve(), self.home / ".claude") / "sess-stopped-1.jsonl"
        limit = "You've hit your 5-hour limit · resets 9:10pm (Europe/Belgrade)"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(stop_line("u-e2e-1", limit, session="sess-stopped-1"))
        self.addCleanup(transcript.unlink, True)
        self.open_review()
        self.shows("Stopped: usage limit reached · resets 9:10pm (Europe/Belgrade)")
        slot = self.page.locator("#gate-slot").inner_text()
        for want in ("Answer it where the session runs, in VS Code or a terminal.", "session sess-sto", "1 session waits for you"):
            self.assertIn(want, slot)
        self.assertNotIn("No command is waiting", slot)
        self.assertNotIn("Nothing is waiting for you", slot)
        self.assertEqual(self.page.locator(".gate-stall").count(), 1)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('.gate-stall button, .gate-stall input, .gate-stall a').length"), 0)
        with transcript.open("a") as f:
            f.write(prompt_line("continue"))  # the person went on in VS Code
        self.page.reload()
        self.page.wait_for_function("() => document.querySelector('#gate-h') && !document.querySelector('.gate-lead')?.textContent.startsWith('Reading')",
                                    timeout=15000)
        self.assertEqual(self.page.locator(".gate-stall").count(), 0)
        self.assertIn("Nothing is waiting for you", self.page.locator("#gate-slot").inner_text())

    def test_a_caution_only_command_never_reaches_lunete(self):
        self.open_review()
        env = {"PATH": self.env["PATH"], "HOME": self.env["HOME"], "PYTHONPATH": str(ROOT)}
        for command in ("git add -A", "pip install requests", "echo token=x"):
            call = json.dumps({"session_id": "c", "cwd": "/tmp", "permission_mode": "default", "hook_event_name": "PreToolUse",
                               "tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": "toolu_c"})
            p = subprocess.run([sys.executable, "-m", "lunete", "gate", "check", "--home", str(self.data)], input=call, env=env,
                               capture_output=True, text=True, cwd=self.tmp, timeout=60, check=False)
            self.assertEqual((p.returncode, p.stdout), (0, ""), command)  # the real hook answers nothing: Claude Code goes on
        status, body = self.api("GET", "/api/gate")
        self.assertEqual((status, body["pending"]), (200, []))
        time.sleep(0.5)
        self.assertEqual(self.page.evaluate(f"{CARDS}.length"), 0)
        self.assertFalse((self.data / "gate.jsonl").exists() and "git add" in (self.data / "gate.jsonl").read_text())


@harness
class GateAlerts(GateHarness):
    """Each command that starts to wait is told once, with its project's name."""

    # Stands in for the computer's notifications: keeps each one, whether it was closed, and lets the test click it.
    NOTES = """(() => { window.__notes = []; window.__toasts = [];
      window.Notification = class { static permission = 'granted';
        constructor(title, o) { Object.assign(this, { title, body: o.body, tag: o.tag, closed: false }); window.__notes.push(this); }
        close() { this.closed = true; } };
      new MutationObserver(l => l.forEach(m => m.addedNodes.forEach(n => n.classList?.contains('toast') && window.__toasts.push(n.textContent))))
        .observe(document, { childList: true, subtree: true }); })()"""
    TOLD = "() => ({ notes: window.__notes.map(n => [n.title, n.body, n.closed]), toasts: window.__toasts })"

    def start(self, view):
        self.page.add_init_script(self.NOTES)
        self.pair(view)
        self.page.wait_for_function("() => GATE.state === 'ready'", timeout=15000)
        self.page.evaluate("PREFS.alerts.notify = true")

    def wait_notes(self, n):
        self.page.wait_for_function("n => window.__notes.length === n", arg=n, timeout=15000)

    def worktree(self):
        shop = self.tmp / "corner-shop"
        tree = shop / ".claude" / "worktrees" / "fix-cart"
        if not tree.exists():
            (shop / ".git").mkdir(parents=True)
            tree.mkdir(parents=True)
            (tree / ".git").write_text(f"gitdir: {shop / '.git' / 'worktrees' / 'fix-cart'}\n")
        return tree

    def test_one_alert_names_the_project_and_ends_with_the_wait(self):
        self.start("live")
        FakeHook(self, cwd=str(self.worktree()))
        self.wait_notes(1)
        told = self.page.evaluate(self.TOLD)
        self.assertEqual(told["toasts"], ["corner-shop (worktree fix-cart): a risky command waits for you in Review"])
        self.assertEqual(told["notes"], [["Lunete · corner-shop (worktree fix-cart)",
                                          "A risky command waits for your Allow or Deny. Deletes files and folders for good. There's no recycle bin.", False]])
        self.page.evaluate("async () => { await loadGate(); await loadGate(); }")  # looked at again: nothing new to tell
        self.assertEqual(self.page.evaluate("window.__notes.length"), 1)
        self.page.evaluate("window.__notes[0].onclick()")  # a click opens the card it is about, and answers nothing
        self.assertTrue(self.page.evaluate("document.activeElement.classList.contains('gate-card')"))
        text = self.page.locator(".gate-card").inner_text()
        self.assertIn("corner-shop", text)
        self.assertIn("worktree fix-cart", text)
        self.page.reload()
        self.page.wait_for_function("() => GATE.state === 'ready' && GATE.items.length === 1", timeout=15000)
        self.assertEqual(self.page.evaluate("window.__notes.length + window.__toasts.length"), 0)  # told before the reload

    def test_the_notification_goes_away_with_the_answer_and_the_next_in_line_is_told_then(self):
        self.start("live")
        first = FakeHook(self, cwd="/work/shop")
        self.wait_notes(1)
        FakeHook(self, cwd="/work/shop", command=RM + " two")
        self.page.wait_for_function("() => GATE.items.length === 2", timeout=15000)
        self.assertEqual(self.page.evaluate("window.__notes.length"), 1)  # it isn't being asked yet
        self.api("POST", "/api/gate/decide", {"id": self.api("GET", "/api/gate")[1]["pending"][0]["id"], "decision": "deny"})
        first.wait()
        self.wait_notes(2)
        self.assertEqual(self.page.evaluate("window.__notes.map(n => n.closed)"), [True, False])

    def test_review_in_front_shows_the_card_and_no_alert(self):
        self.start("review")
        FakeHook(self)
        self.wait_cards(1)
        self.assertEqual(self.page.evaluate(self.TOLD), {"notes": [], "toasts": []})

    def test_the_line_shows_in_front_of_an_open_dialog_and_no_key_answers_the_card_behind_it(self):
        self.start("live")
        self.page.evaluate("openSettings('pairing')")
        FakeHook(self, cwd="/work/shop")
        self.page.wait_for_selector(".toast")
        depth = "s => +getComputedStyle(document.querySelector(s)).zIndex"
        self.assertGreater(self.page.evaluate(depth, ".toasts"), self.page.evaluate(depth, ".modal-back"))
        self.page.evaluate("window.__notes[0].onclick()")
        self.page.keyboard.press("a")
        self.page.keyboard.press("d")
        self.page.wait_for_timeout(300)
        self.assertEqual(len(self.api("GET", "/api/gate")[1]["pending"]), 1)
        self.assertEqual(self.page.locator(".modal").count(), 1)

    def test_several_waiting_commands_share_one_line_and_it_goes_away_in_review(self):
        self.start("live")
        hooks = [FakeHook(self, cwd=f"/work/shop-{i}", session=f"many-{i}") for i in range(4)]
        self.page.wait_for_function("() => GATE.items.length === 4", timeout=15000)
        self.page.wait_for_function("() => [...document.querySelectorAll('.toast')].at(-1)?.textContent === '4 risky commands wait for you in Review'",
                                    timeout=5000)
        self.assertEqual(self.page.locator(".toast").count(), 1)
        one = next(p for p in self.api("GET", "/api/gate")[1]["pending"] if p["session"] == "many-0")
        self.api("POST", "/api/gate/decide", {"id": one["id"], "decision": "deny"})
        hooks[0].wait()
        self.page.wait_for_function("() => GATE.items.length === 3", timeout=15000)
        self.assertEqual(self.page.locator(".toast").all_inner_texts(), ["3 risky commands wait for you in Review"])
        self.page.evaluate("showTab('alerts')")
        self.assertEqual(self.page.locator(".toast").count(), 0)

    def test_the_line_ends_with_its_command(self):
        self.start("live")
        hook = FakeHook(self, cwd="/work/shop")
        self.page.wait_for_selector(".toast")
        self.api("POST", "/api/gate/decide", {"id": self.api("GET", "/api/gate")[1]["pending"][0]["id"], "decision": "deny"})
        hook.wait()
        self.page.wait_for_function("() => GATE.items.length === 0", timeout=15000)
        self.assertEqual(self.page.locator(".toast").count(), 0)

    def test_commands_read_together_share_one_notification_until_the_last_one_ends(self):
        self.start("live")
        self.page.evaluate("""() => { GATE.items = [0, 1, 2].map(i => ({ id: "made-up-" + i, session: "s" + i, cwd: "/work/shop-" + i, project: "shop-" + i,
          command: "made up", mode: "default", rules: [], severity: "high", queued: false })); gateTell(); }""")
        self.assertEqual(self.page.evaluate(self.TOLD), {"notes": [["Lunete", "3 risky commands wait for your Allow or Deny.", False]],
                                                         "toasts": ["3 risky commands wait for you in Review"]})
        closed = "id => { gateRemove(id); return window.__notes[0].closed; }"
        self.assertEqual([self.page.evaluate(closed, f"made-up-{i}") for i in range(3)], [False, False, True])
        self.assertEqual(self.page.locator(".toast").count(), 0)

    def test_with_the_switch_off_only_the_line_on_the_page_shows(self):
        self.start("live")
        self.page.evaluate("PREFS.alerts.notify = false")
        FakeHook(self, cwd="/work/shop")
        self.page.wait_for_function("() => window.__toasts.length === 1", timeout=15000)
        self.assertEqual(self.page.evaluate(self.TOLD), {"notes": [], "toasts": ["shop: a risky command waits for you in Review"]})


@harness
class GateLog(GateHarness):
    """Step 6: what was decided at the gate is in the Log, beside the changes. The wait is at its minimum (10 s) so a request can time out."""
    settings_file = {"version": 1, "setup_done": True, "approvals": {"wait_seconds": 10}}

    def open_log(self):
        self.page.click("#tab-log")
        self.page.wait_for_function("() => !document.querySelector('#log-slot [role=status]')?.textContent.startsWith('Reading')", timeout=10000)

    def test_1_a_deny_and_a_timeout_are_both_rows_in_the_log(self):
        self.open_review()
        denied = FakeHook(self, cwd="/work/shop", session="sess-log-1")
        self.wait_cards(1)
        self.page.fill(".gate-reason", "wrong folder, this is the real build")
        self.page.click(".gate-card [data-role=deny]")
        self.assertEqual(denied.wait()["decision"], "deny")
        unanswered = FakeHook(self, command="rm -rf dist", session="sess-log-2")
        self.wait_cards(1)
        self.assertEqual(unanswered.wait(30)["outcome"], "no answer")  # nobody answered in 10 s: Claude Code takes over
        self.wait_cards(0)
        self.shows("Nobody answered")  # the card left with a short line
        self.open_log()
        rows = self.page.evaluate("[...document.querySelectorAll('#log-slot .logrow.gate-row')].map(r => ({ text: r.innerText,"
                                  " actors: [...r.querySelectorAll('.mark')].map(m => m.dataset.actor) }))")
        self.assertEqual(len(rows), 2)
        newest, older = rows
        for want in ("A command went unanswered", "rm -rf dist", "Held because: Deletes files and folders for good",
                     "Nobody answered in time", "no answer", "Asked by"):
            self.assertIn(want, newest["text"])
        self.assertEqual(newest["actors"], ["store", "ai"])  # who answered (nobody), then the AI that asked
        for want in ("Denied a command", "rm -rf build", "Reason given: wrong folder, this is the real build", "You", "Asked by"):
            self.assertIn(want, older["text"])
        self.assertEqual(older["actors"], ["person", "ai"])

    def test_2_changes_and_decisions_merge_by_time_page_together_and_follow_the_filters(self):
        from tests.e2e.test_log_e2e import write_sample
        write_sample(self.data)  # 54 changes, all older than the decision below
        self.open_review()
        hook = FakeHook(self, command="sudo rm -rf /var/cache/x", session="sess-log-3")
        self.wait_cards(1)
        self.page.click(".gate-card [data-role=deny]")
        self.assertEqual(hook.wait()["decision"], "deny")
        self.open_log()
        first = self.page.evaluate("document.querySelector('#log-slot .logrow').classList.contains('gate-row')")
        self.assertTrue(first)  # the newest row is the decision
        self.page.click("#log-slot button:has-text('Show older changes')")
        self.page.wait_for_function("() => !document.querySelector('#log-slot .log-more')", timeout=10000)
        keys = self.page.evaluate("[...document.querySelectorAll('#log-slot .logrow')].map(r => r.dataset.gseq ? 'g' + r.dataset.gseq : r.dataset.seq)")
        self.assertGreaterEqual(len(keys), 55)  # 54 changes and the decisions, each once
        self.assertEqual(len(keys), len(set(keys)))
        self.page.click("#log-slot [data-v=ai]")
        self.page.wait_for_function("() => !document.querySelector('#log-slot .gate-row')", timeout=10000)  # the AI filter lists changes by an AI only
        self.page.click("#log-slot [data-v=person]")
        self.page.wait_for_function("() => document.querySelector('#log-slot .gate-row')", timeout=10000)  # a person's decision stays under People


    def test_3_a_reason_that_contains_the_word_reason_is_shown_whole(self):
        self.open_review()
        hook = FakeHook(self, cwd="/work/shop", session="sess-log-4")
        self.wait_cards(1)
        typed = "no. Reason: it deletes the build. Reason: twice"
        self.page.fill(".gate-reason", typed)
        self.page.click(".gate-card [data-role=deny]")
        self.assertEqual(hook.wait()["decision"], "deny")
        self.open_log()
        text = self.page.inner_text("#log-slot .logrow.gate-row")
        self.assertIn("Reason given: " + typed, text)
        self.assertIn("Held because: Deletes files and folders for good. There's no recycle bin.", text)

    def test_4_a_change_with_no_time_still_shows_while_older_decisions_are_unread(self):
        self.open_review()
        self.open_log()
        rows = self.page.evaluate("""() => {
            const keep = [LOG.changes, LOG.gate, LOG.next, LOG.gnext];
            const mk = (kind, seq, at) => ({ kind, seq, at, who: { kind: "person", name: "You" }, what: "x", outcome: "denied" });
            LOG.changes = [mk("change", 5, 3000), mk("change", 4, null)]; LOG.next = null;
            LOG.gate = [mk("gate", 9, 4000), mk("gate", 8, 1000)]; LOG.gnext = 7;  // older decisions are still to be read
            const out = logMerged().map(r => r.kind + r.seq);
            [LOG.changes, LOG.gate, LOG.next, LOG.gnext] = keep;
            return out;
        }""")
        self.assertEqual(sorted(rows), ["change4", "change5", "gate8", "gate9"])


@harness
class GateSettings(GateHarness):
    """Step 7: Settings, Watching, Approvals."""
    BLOCK = ".approvals"

    def open_approvals(self):
        self.page.click("#open-settings")
        self.page.click(".set-nav button:has-text('Watching')")
        self.page.wait_for_selector(f"{self.BLOCK} .approvals-state", timeout=15000)

    def gate_cli(self, *args):
        env = {"PATH": self.env["PATH"], "HOME": self.env["HOME"], "PYTHONPATH": str(ROOT), "LUNETE_HOME": str(self.data),
               "CLAUDE_CONFIG_DIR": str(self.home / ".claude")}  # the temporary settings file, never the real one
        return subprocess.run([sys.executable, "-m", "lunete", "gate", *args], env=env, capture_output=True, text=True,
                              cwd=self.tmp, timeout=60, check=False, stdin=subprocess.DEVNULL)

    def test_1_the_block_renders_and_the_wait_saves_and_survives_a_reload(self):
        self.pair()
        self.open_approvals()
        text = self.page.locator(".set-pane").inner_text()
        for want in ("APPROVALS", "Hook not installed", "Lunete waits", "5 minutes", "present", "python3 -m lunete gate install",
                     "python3 -m lunete gate remove", "python3 -m lunete gate status", "How long Lunete waits",
                     "run gate remove and then gate install", "This page never changes Claude Code's settings"):
            self.assertIn(want, text)
        self.assertEqual(self.page.locator(".approvals-cmd button:has-text('Copy')").count(), 3)
        slider = ".field:has(b:text-is('How long Lunete waits')) input[type=range]"
        self.page.eval_on_selector(slider, "el => { el.value = 90; el.dispatchEvent(new Event('input', { bubbles: true })); }")
        self.assertIn("90 seconds", self.page.locator(".field:has(b:text-is('How long Lunete waits')) output").inner_text())
        deadline = time.time() + 15
        while self.api("GET", "/api/settings")[1]["settings"]["approvals"]["wait_seconds"] != 90:
            self.assertLess(time.time(), deadline, "the wait was never saved")
            time.sleep(0.2)
        self.page.reload()
        self.page.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)
        self.open_approvals()
        self.assertIn("90 seconds", self.page.locator(".field:has(b:text-is('How long Lunete waits')) output").inner_text())
        state = self.page.locator(f"{self.BLOCK} .kv").inner_text()
        self.assertIn("Lunete waits", state)
        self.assertIn("90 seconds", state)  # the running Lunete's own wait, read back from the server

    def test_2_the_state_follows_the_settings_file_it_reads(self):
        self.pair()
        self.open_approvals()
        self.assertEqual(self.page.get_attribute(f"{self.BLOCK} [data-hook]", "data-hook"), "not installed")
        self.page.keyboard.press("Escape")
        done = self.gate_cli("install", "--yes")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((self.home / ".claude" / "settings.json").is_file())
        self.page.reload()
        self.page.wait_for_function("() => document.getElementById('world-eyebrow')?.textContent === 'Activity'", timeout=15000)
        self.open_approvals()
        self.assertEqual(self.page.get_attribute(f"{self.BLOCK} [data-hook]", "data-hook"), "installed")
        self.assertIn("Hook installed", self.page.locator(f"{self.BLOCK} .approvals-state").inner_text())
        self.assertEqual(self.gate_cli("remove").returncode, 0)
        self.assertFalse((self.home / ".claude" / "settings.json").exists())  # put back as it was: there was no file

    def test_3_a_hook_whose_program_is_gone_is_shown_as_broken_with_its_repair(self):
        self.assertEqual(self.gate_cli("install", "--yes").returncode, 0)
        path = self.home / ".claude" / "settings.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        hook = data["hooks"]["PreToolUse"][0]["hooks"][0]
        hook["command"] = "/opt/old-lunete/bin/python3" + hook["command"][hook["command"].index(" -Ic "):]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.pair()
        self.open_approvals()
        self.assertEqual(self.page.get_attribute(f"{self.BLOCK} [data-hook]", "data-hook"), "broken")
        text = self.page.locator(f"{self.BLOCK} [data-broken]").inner_text()
        for want in ("/opt/old-lunete/bin/python3", "holds nothing until it is repaired", "gate install"):
            self.assertIn(want, text)
        self.assertIn("Hook: broken", self.gate_cli("status").stdout)


class GateTeam(GateHarness):
    """Step 4 of the stall alarm: join a team folder from Settings, see a teammate's stop under Review, offer help, say "I know"."""

    def field_boxes(self, *need):
        """Each Settings field's control as label -> (width, height, offset from the label's top), in whole pixels,
        once the fields in `need` are drawn: the Team pane fills after a fetch and can be redrawn while the test reads it."""
        deadline = time.time() + 15
        while True:
            boxes = {label: tuple(box) for label, *box in self.page.evaluate("""() => [...document.querySelectorAll('.set-pane .field')].map(f => {
              const c = f.lastElementChild.getBoundingClientRect(), l = f.firstElementChild.getBoundingClientRect();
              return [f.querySelector('.field-l b').textContent, Math.round(c.width), Math.round(c.height), Math.round(c.top - l.top)]; })""")}
            if all(k in boxes for k in need) or time.time() > deadline:
                return boxes
            time.sleep(0.1)

    def test_a_folder_with_no_teammate_file_asks_before_starting_a_new_team(self):
        import tempfile
        from pathlib import Path

        from tests.test_team import PASS
        folder = Path(tempfile.mkdtemp(prefix="lunete-team-e2e-"))
        self.addCleanup(lambda: self.api("POST", "/api/team/off", {}))
        self.pair()
        self.page.click("#open-settings")
        self.page.click(".set-nav button:has-text('Team')")
        self.page.wait_for_selector("input[aria-label='Team folder']", timeout=15000)
        self.page.fill("input[aria-label='Team folder']", str(folder))
        self.page.fill("input[aria-label='Team passphrase']", PASS)
        self.page.fill("input[aria-label='Your name']", "Kofi")
        focused = "document.activeElement.textContent"
        self.page.click(".set-pane button:has-text('Join')")
        self.shows("No teammate's file is in this folder, so joining starts a new team.")
        self.assertEqual(self.page.evaluate(focused), "Go back")  # Enter twice must not start a second team
        self.page.keyboard.press("Enter")
        self.assertEqual(self.page.evaluate(focused), "Join")
        self.assertEqual(list(folder.iterdir()), [])
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(".set-pane button:has-text('Start a new team')")
        self.page.keyboard.press("Tab")
        self.assertEqual(self.page.evaluate(focused), "Start a new team")
        self.page.keyboard.press("Enter")
        # The joined pane, not the words alone: the "Team view on" alert says them too, and can show before the form is answered.
        self.page.wait_for_selector(".set-pane small:text-is(\"Your team sees you as 'Kofi'.\")")
        self.assertEqual(self.page.evaluate(focused), "Team")  # the form is gone, and the keyboard stays in Settings
        self.assertEqual(len(list(folder.glob("lunete-team-*.json"))), 1)
        self.page.keyboard.press("Escape")

    def test_a_folder_with_only_unreadable_team_files_says_how_many_before_starting_a_new_team(self):
        import tempfile
        from pathlib import Path

        from tests.test_team import PASS
        folder = Path(tempfile.mkdtemp(prefix="lunete-team-e2e-"))
        for member in ("0123456789abcdef", "fedcba9876543210"):
            (folder / f"lunete-team-{member}.json").write_text("")
        self.addCleanup(lambda: self.api("POST", "/api/team/off", {}))
        self.pair()
        self.page.click("#open-settings")
        self.page.click(".set-nav button:has-text('Team')")
        self.page.wait_for_selector("input[aria-label='Team folder']", timeout=15000)
        self.page.fill("input[aria-label='Team folder']", str(folder))
        self.page.fill("input[aria-label='Team passphrase']", PASS)
        self.page.fill("input[aria-label='Your name']", "Kofi")
        self.page.click(".set-pane button:has-text('Join')")
        self.shows("2 team files in this folder can't be read and may still be arriving")
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "Go back")
        self.assertEqual(len(list(folder.iterdir())), 2)
        self.page.keyboard.press("Escape")

    def test_a_teammate_whose_old_looking_file_keeps_changing_is_said_to_mean_a_wrong_clock(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock

        from lunete import sync as S
        from lunete import team as T
        from tests.test_team import PASS
        folder = Path(tempfile.mkdtemp(prefix="lunete-team-e2e-"))
        self.addCleanup(lambda: self.api("POST", "/api/team/off", {}))
        self.pair()
        self.assertEqual(self.api("POST", "/api/team/setup", {"path": str(folder), "passphrase": PASS, "name": "Kofi", "new_team": True})[0], 200)
        mei = T.Team(Path(tempfile.mkdtemp()))
        mei.setup(str(folder), PASS, "Mei")
        named = []
        for age in (4000, 3700, 3400):  # three heartbeats from a computer whose clock is about an hour behind this one
            stopped = SimpleNamespace(time=lambda: 0.0, monotonic=time.monotonic, sleep=time.sleep)
            with mock.patch.object(S, "time", stopped):  # seal() stamps the time given, not ours
                mei.write(now=time.time() - age)
            named.append(self.api("GET", "/api/team")[1]["clock_behind"])
        self.assertEqual(named, [[], [], ["Mei"]])
        self.page.click("#open-settings")
        self.page.click(".set-nav button:has-text('Team')")
        self.shows("1 teammate's file looks about half an hour old or older but keeps changing, so a clock is wrong: Mei.")
        self.page.keyboard.press("Escape")

    def test_join_then_help_and_i_know_from_review(self):
        import datetime
        import tempfile
        from pathlib import Path

        from lunete import team as T
        from lunete.sources import claude_code_project_dir
        from tests.test_stalls import stop_line
        from tests.test_team import PASS, stall
        folder = Path(tempfile.mkdtemp(prefix="lunete-team-e2e-"))
        self.addCleanup(lambda: self.api("POST", "/api/team/off", {}))
        # This computer's own agent, stopped on a limit twenty minutes ago: past the ten minutes, so the team sees it.
        when = datetime.datetime.fromtimestamp(time.time() - 1200, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        transcript = claude_code_project_dir(self.project.resolve(), self.home / ".claude") / "sess-team-1.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(stop_line("u-team-1", "You've hit your 5-hour limit · resets 9:10pm (Europe/Belgrade)", session="sess-team-1", when=when))
        self.addCleanup(transcript.unlink, True)

        self.pair()
        self.page.click("#open-settings")
        self.page.click(".set-nav button:has-text('Team')")
        self.page.wait_for_selector("input[aria-label='Team folder']", timeout=15000)
        join = self.field_boxes("Folder", "Team passphrase", "Your name")
        # Every box in the form is one size: the passphrase once fell outside the text-box rule and drew 12 px shorter.
        self.assertEqual({join[k] for k in ("Folder", "Team passphrase", "Your name")}, {join["Folder"]})
        self.page.fill("input[aria-label='Team folder']", str(folder))
        self.page.fill("input[aria-label='Team passphrase']", PASS)
        self.page.fill("input[aria-label='Your name']", "Kofi")
        self.page.click(".set-pane button:has-text('Join')")
        self.page.click(".set-pane button:has-text('Start a new team')")  # the folder has no teammate's file yet
        self.shows("Your team sees you as 'Kofi'.")
        joined = self.field_boxes("You", "Folder")
        self.assertEqual(joined["Folder"], join["Folder"])  # the folder keeps its box and place once you have joined
        self.assertLess(joined["You"][0], join["Folder"][0] / 4)  # the "on" chip fits its word instead of stretching across the row
        self.assertEqual(len(list(folder.glob("lunete-team-*.json"))), 1)
        self.page.keyboard.press("Escape")

        mei_stop = stall(session="m1", at=time.time() - 25 * 60, cwd="/w/billing-api")
        mei = T.Team(Path(tempfile.mkdtemp()), stalls=lambda **_: [mei_stop])
        mei.setup(str(folder), PASS, "Mei")
        ana = T.Team(Path(tempfile.mkdtemp()))
        ana.setup(str(folder), PASS, "Ana")
        self.open_review()
        self.shows("Waiting on your team")
        item = self.page.locator(".gate-teamstop")
        self.assertEqual(item.count(), 1)
        text = item.inner_text()
        for want in ("Mei", "billing-api", "Stopped: usage limit reached · resets 9:10pm (Europe/Belgrade)", "For 25 min."):
            self.assertIn(want, text)

        item.locator("button:has-text(\"I'll help\")").focus()
        self.page.keyboard.press("Enter")  # by keyboard, where keeping the focus matters
        self.shows("You're helping.")
        self.assertEqual(self.page.evaluate("document.activeElement.textContent"), "Stop helping")  # focus stays on the toggle
        self.assertEqual(item.locator("button").get_attribute("aria-pressed"), "true")
        self.assertEqual(next(iter(mei.view()["mine"].values()))["helpers"], ["Kofi"])
        item.locator("button:has-text('Stop helping')").click()
        self.page.wait_for_function("() => document.querySelector('.gate-teamstop button')?.textContent === \"I'll help\"", timeout=15000)
        ana.help(mei.cfg["member"], T.stop_id("m1", mei_stop["at"]), True)
        self.page.reload()
        self.shows("Ana is helping.")
        self.assertEqual(self.page.locator(".gate-teamstop button").count(), 0)  # one helper is enough: no pile-on

        own = self.page.locator(".gate-stall")
        self.assertIn("Your team sees this.", own.inner_text())
        own.locator("button:has-text('I know, no help needed')").click()
        self.shows("You told them: I know, no help needed.")
        self.assertTrue(mei.view()["stops"][0]["known"])
        mei.know(T.stop_id("m1", mei_stop["at"]), True)
        self.page.reload()
        self.shows("Mei knows; no help needed.")


class FirefoxGateTeamTest(GateTeam, unittest.TestCase):
    engine = "firefox"


class WebKitGateTeamTest(GateTeam, unittest.TestCase):
    engine = "webkit"


class FirefoxGateActivityTest(GateActivity, unittest.TestCase):
    engine = "firefox"


class WebKitGateActivityTest(GateActivity, unittest.TestCase):
    engine = "webkit"


class FirefoxGateAlertsTest(GateAlerts, unittest.TestCase):
    engine = "firefox"


class WebKitGateAlertsTest(GateAlerts, unittest.TestCase):
    engine = "webkit"


class FirefoxGateCardsTest(GateCards, unittest.TestCase):
    engine = "firefox"


class WebKitGateCardsTest(GateCards, unittest.TestCase):
    engine = "webkit"


class FirefoxGateSettingsTest(GateSettings, unittest.TestCase):
    engine = "firefox"


class WebKitGateSettingsTest(GateSettings, unittest.TestCase):
    engine = "webkit"


class FirefoxGateLogTest(GateLog, unittest.TestCase):
    engine = "firefox"


class WebKitGateLogTest(GateLog, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
