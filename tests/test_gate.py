"""The approval gate: token, store, fallback, the hook, the server endpoints, the Log rows and install/remove."""

import http.client
import http.server
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, gate_hook
from tests.test_lunete import free_port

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


class FakeLunete(http.server.ThreadingHTTPServer):
    """Stands in for the running Lunete: answers POST /api/gate as told, records what the hook sent."""

    def __init__(self, answer):
        self.answer, self.seen = answer, []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(h):
                body = json.loads(h.rfile.read(int(h.headers["Content-Length"])))
                self.seen.append((h.path, h.headers.get(gate_hook.KEY_HEADER), body))
                status, payload = self.answer(body) if callable(self.answer) else self.answer
                data = json.dumps(payload).encode()
                h.send_response(status)
                h.send_header("Content-Length", str(len(data)))
                h.end_headers()
                try:
                    h.wfile.write(data)
                except OSError:  # the hook gave up before this late answer
                    pass

        super().__init__(("127.0.0.1", 0), H)
        self.daemon_threads = True
        threading.Thread(target=self.serve_forever, daemon=True).start()


class HookTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.token = gate.ensure_token(self.home)

    def lunete(self, answer):
        srv = FakeLunete(answer)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": srv.server_address[1]}))
        return srv

    def run_hook(self, command, mode="default", tool="Bash", **kw):
        return gate_hook.run(json.dumps(hook_input(command, mode, tool)), lambda: self.home, **kw)

    def out(self, command, mode="default", **kw):
        text = self.run_hook(command, mode, **kw)
        return json.loads(text) if text else None

    def test_harmless_and_other_tools_print_nothing_and_open_no_socket(self):
        with mock.patch.object(socket.socket, "connect", side_effect=AssertionError("a connection was opened")), \
                mock.patch.object(http.client.HTTPConnection, "connect", side_effect=AssertionError("a connection was opened")):
            for cmd in ("ls -la", "git status", "python3 -m unittest", "echo hello", "git add src/app.py"):
                self.assertEqual(self.run_hook(cmd), "", cmd)
            self.assertEqual(self.run_hook(RM, tool="Read"), "")  # not Bash: even a risky string is none of its business
            self.assertEqual(self.run_hook(RM, tool="Edit"), "")

    def test_risky_and_allowed(self):
        srv = self.lunete((200, {"decision": "allow", "reason": "A person allowed this in Lunete. Lunete won't stop it."}))
        out = self.out(RM)
        self.assertEqual(kind_of(out), "allow")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        path, key, body = srv.seen[0]
        self.assertEqual((path, key), ("/api/gate", self.token))
        self.assertEqual((body["command"], body["permission_mode"], body["session_id"]), (RM, "default", "s1"))

    def test_risky_and_denied_with_the_persons_reason(self):
        self.lunete((200, {"decision": "deny", "reason": "A person denied this in Lunete: wrong folder"}))
        out = self.out(RM, "bypassPermissions")
        self.assertEqual(kind_of(out), "deny")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"], "A person denied this in Lunete: wrong folder")

    def test_lunete_says_harmless_passes_silently(self):
        self.lunete((200, {"decision": "pass"}))
        self.assertEqual(self.run_hook(RM), "")

    def test_lunete_down(self):
        self.assertEqual(kind_of(self.out(RM, "default")), "ask")  # no server.json at all
        (self.home / "server.json").write_text(json.dumps({"port": free_port()}))  # a port nobody listens on
        out = self.out(RM, "auto")
        self.assertEqual(kind_of(out), "deny")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecisionReason"],
                         "Lunete isn't running, so nobody could approve this; start Lunete or run it yourself.")
        self.assertEqual(kind_of(self.out(RM, "plan")), "ask")

    def test_bad_token(self):
        self.lunete((401, {"error": "wrong key"}))
        out = self.out(RM, "bypassPermissions")
        self.assertEqual(kind_of(out), "deny")
        self.assertIn("didn't accept this hook's key", out["hookSpecificOutput"]["permissionDecisionReason"])
        (self.home / "gate-token").unlink()
        self.assertIn("didn't accept", json.loads(self.run_hook(RM, "auto"))["hookSpecificOutput"]["permissionDecisionReason"])

    def test_server_gives_up_waiting(self):
        reason = gate.fallback("auto", "timeout")["hookSpecificOutput"]["permissionDecisionReason"]
        self.lunete((200, {"decision": "deny", "reason": reason, "fallback": True}))
        self.assertEqual(self.out(RM, "auto")["hookSpecificOutput"]["permissionDecisionReason"], reason)

    def test_the_hook_gives_up_after_lunetes_wait_plus_the_margin(self):
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 1}}))
        self.lunete(lambda body: (time.sleep(1.5), (200, {"decision": "allow", "reason": "late"}))[1])
        with mock.patch.object(gate_hook, "CLIENT_MARGIN_S", 0.2):
            t = time.time()
            out = self.out(RM, "default")
        self.assertLess(time.time() - t, 1.45)
        self.assertEqual(kind_of(out), "ask")
        self.assertIn("Nobody answered", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_garbage_from_lunete(self):
        for answer in ((200, {"decision": "allow"}), (200, {"nothing": 1}), (200, {"decision": "maybe", "reason": "x"}),
                       (500, {"decision": "allow", "reason": "x"}), (200, [1, 2])):
            srv = self.lunete(answer)
            self.assertEqual(kind_of(self.out(RM, "auto")), "deny", answer)
            srv.shutdown()

    def test_an_exception_inside_check_still_answers_with_valid_json(self):
        def boom(home, body):
            raise RuntimeError("bug")
        for mode, want in (("default", "ask"), ("auto", "deny"), ("bypassPermissions", "deny")):
            self.assertEqual(kind_of(self.out(RM, mode, asker=boom)), want)
        with mock.patch.object(gate_hook, "classify", side_effect=ValueError("bug")):
            self.assertEqual(kind_of(self.out("ls", "auto")), "deny")  # a bug in the judge fails closed
        for junk in ("", "not json", "[]", "null", "{}", '{"tool_name": "Bash", "tool_input": 5}'):
            text = gate_hook.run(junk, lambda: self.home)
            self.assertIn(text, ("", json.dumps(gate.fallback(None, "error"))), junk)
            if text:
                json.loads(text)
        self.assertEqual(kind_of(json.loads(gate_hook.run("not json", lambda: self.home))), "deny")

    def test_a_broken_home_still_answers(self):
        def no_home():
            raise OSError("no home")
        self.assertEqual(kind_of(json.loads(gate_hook.run(json.dumps(hook_input(RM, "auto")), no_home))), "deny")

    def test_the_command_line_always_exits_0_with_valid_json(self):
        env = {**os.environ, "LUNETE_HOME": str(self.home)}
        for command, mode, want in (("ls", "default", ""), (RM, "auto", "deny"), (RM, "default", "ask")):
            p = subprocess.run([sys.executable, "-m", "lunete", "gate", "check"], input=json.dumps(hook_input(command, mode)),
                               capture_output=True, text=True, env=env, timeout=60, check=False)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(kind_of(json.loads(p.stdout)) if p.stdout.strip() else "", want)


if __name__ == "__main__":
    unittest.main()
