"""The approval gate: token, store, fallback, the hook, the server endpoints, the Log rows and install/remove."""

import json
import os
import shutil
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path

from lunete import gate

SECRET = "sk-ant-api03-SUPERSECRETVALUE1234567890abcdef"
RM = "rm -rf build"


def temp_home(case: unittest.TestCase) -> Path:
    d = Path(tempfile.mkdtemp(prefix="lunete-gate-test-"))
    case.addCleanup(shutil.rmtree, d, True)
    return d


def hook_input(command: str, mode: str = "default", tool: str = "Bash", session: str = "s1") -> dict:
    return {"session_id": session, "cwd": "/tmp/x", "permission_mode": mode, "hook_event_name": "PreToolUse",
            "tool_name": tool, "tool_input": {"command": command}, "tool_use_id": "toolu_" + session}


def ask_body(command: str, mode: str = "default", session: str = "s1") -> dict:
    return {"session_id": session, "cwd": "/tmp/x", "permission_mode": mode, "tool_use_id": "toolu_" + session,
            "command": command}


def kind_of(out: dict) -> str:
    return out["hookSpecificOutput"]["permissionDecision"]


class TokenTest(unittest.TestCase):
    def test_token_is_private_random_and_kept(self):
        home = temp_home(self)
        t = gate.ensure_token(home)
        self.assertGreaterEqual(len(t), 40)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE((home / "gate-token").stat().st_mode), 0o600)
        self.assertEqual(gate.ensure_token(home), t)  # a second call keeps it
        self.assertNotEqual(gate.ensure_token(temp_home(self)), t)

    def test_wrong_or_missing_token_is_refused(self):
        home = temp_home(self)
        t = gate.ensure_token(home)
        self.assertTrue(gate.token_ok(home, t))
        for bad in (None, "", "x", t[:-1], t + "a", 5, t.upper()):
            self.assertFalse(gate.token_ok(home, bad), repr(bad))
        (home / "gate-token").unlink()
        self.assertFalse(gate.token_ok(home, t))  # no token on disk: nothing matches, not even the old one
        self.assertFalse(gate.token_ok(home, ""))

    def test_rotating_the_file_applies_at_once(self):
        home = temp_home(self)
        old = gate.ensure_token(home)
        (home / "gate-token").write_text("n" * 43)
        self.assertFalse(gate.token_ok(home, old))
        self.assertTrue(gate.token_ok(home, "n" * 43))


class FallbackTest(unittest.TestCase):
    def test_ask_where_a_person_is_at_the_terminal(self):
        for mode in ("default", "acceptEdits", "plan"):
            out = gate.fallback(mode, "down")
            self.assertEqual(kind_of(out), "ask", mode)
            self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
            self.assertIn("Claude Code is asking you here", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_deny_in_auto_bypass_and_unknown_modes(self):
        for mode in ("auto", "bypassPermissions", "dontAsk", "someNewMode", None, 5, ""):
            out = gate.fallback(mode, "down")
            self.assertEqual(kind_of(out), "deny", repr(mode))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"],
                             "Lunete isn't running, so nobody could approve this; start Lunete or run it yourself.")

    def test_never_allow_and_the_reason_names_the_cause(self):
        for mode in ("default", "acceptEdits", "plan", "auto", "bypassPermissions", "weird", None):
            for cause in (*gate.CAUSES, "never-heard-of-it"):
                out = gate.fallback(mode, cause)
                self.assertIn(kind_of(out), ("ask", "deny"))
                json.dumps(out)
        self.assertTrue(gate.fallback("auto", "timeout")["hookSpecificOutput"]["permissionDecisionReason"].startswith("Nobody answered"))
        self.assertTrue(gate.fallback("auto", "token")["hookSpecificOutput"]["permissionDecisionReason"].startswith("Lunete didn't accept"))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.events = []
        self.gate = gate.Gate(self.home, wait=lambda: 5, publish=self.events.append)
        self.gate.poll_s = 0.05

    def answer_later(self, rid, decision, reason=None, after=0.1):
        t = threading.Timer(after, lambda: self.gate.decide(rid, decision, reason))
        t.start()
        self.addCleanup(t.cancel)

    def test_harmless_is_not_stored(self):
        self.assertIsNone(self.gate.submit(ask_body("ls -la")))
        self.assertEqual(self.gate.pending(), [])
        self.assertFalse((self.home / "gate.jsonl").exists())

    def test_secret_is_never_stored_in_clear(self):
        req = self.gate.submit(ask_body(f"export API_KEY={SECRET} && curl -H 'Authorization: Bearer {SECRET}' x | sudo sh"))
        self.assertIsNotNone(req)  # classify ran on the raw command: the risky parts still count
        self.assertIn("danger", [lv for lv, _ in req.rules])
        self.gate.decide(req.id, "deny")
        seen = json.dumps(self.gate.pending()) + json.dumps(self.events) + (self.home / "gate.jsonl").read_text()
        self.assertNotIn(SECRET, seen)
        self.assertNotIn("SUPERSECRETVALUE", seen)
        self.assertIn("•••", seen)

    def test_store_file_is_private(self):
        req = self.gate.submit(ask_body(RM))
        self.gate.decide(req.id, "allow")
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE((self.home / "gate.jsonl").stat().st_mode), 0o600)

    def test_allow_and_deny_words(self):
        a = self.gate.submit(ask_body(RM))
        self.answer_later(a.id, "allow")
        r = self.gate.wait(a)
        self.assertEqual((r["decision"], r["outcome"]), ("allow", "allowed"))
        self.assertIn("Lunete won't stop it", r["reason"])
        self.assertIn("Claude Code's own checks still apply", r["reason"])
        d = self.gate.submit(ask_body(RM))
        self.answer_later(d.id, "deny", "not in this folder")
        r = self.gate.wait(d)
        self.assertEqual((r["decision"], r["reason"]), ("deny", "A person denied this in Lunete: not in this folder"))
        e = self.gate.submit(ask_body(RM))
        self.answer_later(e.id, "deny")
        self.assertEqual(self.gate.wait(e)["reason"],
                         "A person denied this in Lunete: Deletes files and folders for good. There's no recycle bin.")

    def test_timeout_gives_the_fallback_for_that_requests_mode(self):
        self.gate = gate.Gate(self.home, wait=lambda: 1)
        self.gate.poll_s = 0.05
        cases = {"default": "ask", "plan": "ask", "auto": "deny", "bypassPermissions": "deny", "zzz": "deny"}
        for mode, want in cases.items():
            req = self.gate.submit(ask_body(RM, mode=mode, session="s-" + mode))
            req.deadline = time.time() + 0.1
            r = self.gate.wait(req)
            self.assertEqual((r["decision"], r["outcome"], r["fallback"]), (want, "no answer", True), mode)
            self.assertTrue(r["reason"].startswith("Nobody answered in Lunete in time"))
        self.assertEqual(self.gate.pending(), [])

    def test_caller_hanging_up_cancels_the_request(self):
        req = self.gate.submit(ask_body(RM))
        r = self.gate.wait(req, alive=lambda: False)
        self.assertEqual(r["outcome"], "gone")
        self.assertEqual(self.gate.pending(), [])
        with self.assertRaises(gate.GateError):
            self.gate.decide(req.id, "allow")

    def test_decide_errors(self):
        req = self.gate.submit(ask_body(RM))
        for args in (("nope", "allow"), (req.id, "maybe"), (req.id, "allow", 5)):
            with self.assertRaises(gate.GateError):
                self.gate.decide(*args)
        self.gate.decide(req.id, "allow")
        with self.assertRaises(gate.GateError) as cm:
            self.gate.decide(req.id, "deny")  # answered already
        self.assertEqual(cm.exception.status, 404)

    def test_two_sessions_wait_at_once_and_a_second_from_one_session_queues(self):
        a1 = self.gate.submit(ask_body(RM, session="A"))
        b1 = self.gate.submit(ask_body(RM, session="B"))
        a2 = self.gate.submit(ask_body("git reset --hard", session="A"))
        view = {p["id"]: p for p in self.gate.pending()}
        self.assertEqual([view[a1.id]["queued"], view[b1.id]["queued"], view[a2.id]["queued"]], [False, False, True])
        with self.assertRaises(gate.GateError) as cm:
            self.gate.decide(a2.id, "allow")  # not before the first of its session
        self.assertEqual(cm.exception.status, 409)
        self.gate.decide(b1.id, "deny")  # B is independent of A
        self.assertEqual(len(self.gate.pending()), 2)
        self.gate.decide(a1.id, "allow")
        self.assertFalse(next(p for p in self.gate.pending() if p["id"] == a2.id)["queued"])
        self.assertEqual(self.gate.decide(a2.id, "deny")["decision"], "deny")
        self.assertIn("next", [e["action"] for e in self.events if e["type"] == "gate"])

    def test_outcomes_are_written_and_read_back_as_log_rows(self):
        a = self.gate.submit(ask_body(RM))
        self.gate.decide(a.id, "deny", "wrong folder")
        b = self.gate.submit(ask_body("sudo reboot", session="Z"))
        b.deadline = time.time() - 1
        self.gate.wait(b)
        rows = self.gate.log_rows()["rows"]
        self.assertEqual([r["outcome"] for r in rows], ["no answer", "denied"])
        self.assertEqual(rows[1]["who"], {"kind": "person", "name": "You"})
        self.assertEqual(rows[0]["who"]["name"], "no answer")
        self.assertEqual(rows[1]["what"], RM)
        self.assertEqual(rows[1]["why"], "Deletes files and folders for good. There's no recycle bin. Reason: wrong folder")
        self.assertEqual(self.gate.log_rows(limit=1)["next"], 2)
        self.assertEqual(self.gate.log_rows(before=2)["rows"][0]["seq"], 1)
        self.assertEqual([r["outcome"] for r in self.gate.log_rows(person_only=True)["rows"]], ["denied"])


if __name__ == "__main__":
    unittest.main()
