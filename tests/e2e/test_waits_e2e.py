# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: every kind of wait is told once, in a real browser, on a tab other than Review.

A question, a stopped session and a permission prompt are written the way Claude Code writes them, in a made-up home.
The computer's notification is replaced by a recorder. Off by default, like test_e2e.py:

    LUNETE_E2E=1 python -m unittest tests.e2e.test_waits_e2e -v
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from datetime import datetime, timezone

from lunete import permission_prompts
from lunete.sources import claude_code_project_dir
from tests.e2e.test_gate_e2e import FakeHook, GateHarness
from tests.e2e.test_start_e2e import harness

RECORDER = """window.__notes = [];
window.Notification = class { static permission = 'granted';
  constructor(title, o) { this.title = title; this.body = o.body; this.closed = false; window.__notes.push(this); }
  close() { this.closed = true; } };"""
NOTES = "window.__notes.map(n => [n.title, n.body, n.closed])"
LINES = "[...document.querySelectorAll('#toasts .toast')].map(t => t.textContent)"
# a tab nobody sees, switched by the test; assigning false brings it to the front as a browser does
HIDE = """window.__hidden = true;
Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.__hidden});"""
SHOW = "window.__hidden = false; document.dispatchEvent(new Event('visibilitychange'))"
SECRET_QUESTION = "Which password should the staging database use?"


def stamp(ago: float) -> str:
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat().replace("+00:00", "Z")


def title(name: str) -> dict:
    return {"type": "custom-title", "customTitle": name}


def ask(tid: str, ago: float) -> dict:
    return {"type": "assistant", "timestamp": stamp(ago), "cwd": "/work/shop", "message": {"content": [
        {"type": "tool_use", "id": tid, "name": "AskUserQuestion", "input": {"questions": [{"question": SECRET_QUESTION}]}}]}}


def answer(tid: str) -> dict:
    return {"type": "user", "timestamp": stamp(0), "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid, "content": "a new one"}]}}


def stop(uid: str, ago: float) -> dict:
    return {"type": "assistant", "uuid": uid, "sessionId": "sess-stop", "cwd": "/work/shop", "isApiErrorMessage": True,
            "apiError": "usage_limit_reached", "timestamp": stamp(ago),
            "message": {"id": "msg-" + uid, "model": "<synthetic>", "role": "assistant",
                        "content": [{"type": "text", "text": "You've hit your limit"}]}}


class Waits(GateHarness):
    settings_file = {"version": 1, "setup_done": True, "alerts": {"notify": True, "toast_min": "medium"}}

    def setUp(self):
        self.sessions = claude_code_project_dir(self.project.resolve(), self.home / ".claude")
        shutil.rmtree(self.sessions, ignore_errors=True)
        (self.data / permission_prompts.FILE).unlink(missing_ok=True)
        super().setUp()
        self.page.add_init_script(RECORDER)
        self.pair()  # the Map, not Review
        self.load()

    def write(self, name: str, *records: dict, sub: str = ""):
        p = self.sessions / sub / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(json.dumps(r) + "\n" for r in records))
        return p

    def load(self):
        self.page.wait_for_function("() => typeof GATE !== 'undefined' && GATE.state === 'ready'", timeout=15000)
        self.page.evaluate("loadGate()")

    def notes(self):
        return self.page.evaluate(NOTES)

    def test_a_question_is_told_once_after_a_minute_and_goes_quiet_when_answered(self):
        self.write("sess-ask", title("Checkout page"), ask("t1", 20))
        self.load()
        self.assertEqual(self.notes(), [])  # asked twenty seconds ago: most are answered by now
        self.write("sess-ask", title("Checkout page"), ask("t1", 90))
        self.load()
        self.assertEqual(self.notes(), [["Lunete \u00b7 Checkout page", "Asked you a question.", False]])
        self.assertIn("Checkout page: asked you a question", self.page.evaluate(LINES))
        self.load()
        self.load()
        self.assertEqual(len(self.notes()), 1)
        self.write("sess-ask", title("Checkout page"), ask("t1", 90), answer("t1"))
        self.load()
        self.assertEqual(self.notes(), [["Lunete \u00b7 Checkout page", "Asked you a question.", True]])
        self.assertNotIn("Checkout page: asked you a question", self.page.evaluate(LINES))

    def test_a_wait_told_before_a_reload_is_not_told_again(self):
        self.write("sess-ask", title("Checkout page"), ask("t1", 90))
        self.load()
        self.assertEqual(len(self.notes()), 1)
        self.page.reload()
        self.load()
        self.load()
        self.assertEqual(self.notes(), [])

    def test_a_question_answered_within_the_minute_is_never_told(self):
        self.write("sess-ask", ask("t1", 20))
        self.load()
        self.write("sess-ask", ask("t1", 20), answer("t1"))
        self.load()
        self.assertEqual(self.notes(), [])

    def test_a_stopped_session_is_told_after_two_minutes_and_a_stopped_subagent_never(self):
        self.write("agent-a1", stop("u-sub", 600), sub="sess-stop/subagents")
        self.page.wait_for_function("() => [...AL.list.values()].some(a => a.source === 'stalls')", timeout=20000)
        self.load()
        self.assertEqual(self.notes(), [])
        self.write("sess-stop", title("Release notes"), stop("u1", 60))
        self.load()
        self.assertEqual(self.notes(), [])
        self.write("sess-stop", title("Release notes"), stop("u2", 180))
        self.load()
        self.load()
        self.assertEqual(self.notes(), [["Lunete \u00b7 Release notes", "Stopped: usage limit reached.", False]])

    def test_a_permission_prompt_is_told_once_without_anyone_looking(self):
        transcript = self.write("sess-perm", title("Cart fix"), {"type": "user", "timestamp": stamp(30),
                                                                 "message": {"content": "go on"}})
        permission_prompts.record(self.data, json.dumps({
            "notification_type": "permission_prompt", "session_id": "sess-perm", "transcript_path": str(transcript),
            "cwd": "/work/shop", "message": "Claude needs your permission to use Bash"}))
        # no load() here: the page has to find it by itself
        self.page.wait_for_function("() => window.__notes.length > 0", timeout=35000)
        time.sleep(5)
        self.load()
        self.assertEqual(self.notes(), [["Lunete \u00b7 Cart fix", "Waits for your permission.", False]])

    def test_a_hidden_tab_without_notifications_keeps_the_wait_for_when_it_is_seen(self):
        self.page.evaluate("PREFS.alerts.notify = false")
        self.page.evaluate(HIDE)
        self.write("sess-ask", title("Checkout page"), ask("t1", 90))
        self.page.evaluate("loadGate()")
        self.assertEqual(self.page.evaluate("store.get('waitsTold', [])"), [])  # a line there would be gone unread
        self.page.evaluate(SHOW)  # no load() here: coming to the front is enough
        self.page.wait_for_function(f"() => {LINES}.includes('Checkout page: asked you a question')", timeout=8000)

    def test_a_hidden_tab_with_notifications_tells_it_at_once(self):
        self.page.evaluate(HIDE)
        self.write("sess-ask", title("Checkout page"), ask("t1", 90))
        self.load()
        self.assertEqual(len(self.notes()), 1)

    def test_a_question_behind_a_held_command_is_told_after_the_command_is_answered(self):
        hook = FakeHook(self, session="sess-ask")
        self.page.wait_for_function("() => GATE.items.length === 1", timeout=15000)
        self.write("sess-ask", title("Checkout page"), ask("t1", 90))
        self.load()
        self.assertEqual([n for n in self.notes() if "question" in n[1]], [])  # the command's own notice is enough
        self.drain()
        hook.wait()
        self.load()
        self.load()
        self.assertEqual([n[:2] for n in self.notes() if "question" in n[1]], [["Lunete \u00b7 Checkout page", "Asked you a question."]])


@harness
class FirefoxWaitsTest(Waits, unittest.TestCase):
    engine = "firefox"


@harness
class WebKitWaitsTest(Waits, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
