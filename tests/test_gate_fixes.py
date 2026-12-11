# SPDX-License-Identifier: AGPL-3.0-or-later
# Part of Lunete; additional terms under section 7 of the licence are in NOTICE.
"""The fixes from the review of the gate (brief `Lunete gate fixes`): each test fails on the code before its fix."""

from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

from lunete import gate, gate_hook
from lunete import gate_install as gi
from tests.test_gate import RM, ROOT, FakeLunete, hook_input, kind_of, system_env, temp_home


def hook_env(home) -> dict:
    """What Claude Code's hook gets: a plain environment, no PYTHONPATH, our own temp data folder."""
    return {"PATH": os.environ.get("PATH", ""), "HOME": str(home), "LUNETE_HOME": str(home), **system_env()}


def as_argv(command: str):
    """The installed command split the way its platform's shell would: Windows gets the string itself (it was built with
    list2cmdline, and shlex.split would eat its backslashes)."""
    return command if os.name == "nt" else shlex.split(command)


class HookCommandTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)

    def run_installed(self, command: str, stdin: str, cwd, **kw) -> subprocess.CompletedProcess:
        """The installed hook command, split the way a shell would, run in `cwd` as Claude Code runs it."""
        return subprocess.run(as_argv(command), input=stdin, capture_output=True, text=True, cwd=cwd,
                              env=hook_env(self.home), timeout=kw.pop("timeout", 60), check=False)

    def test_a_lunete_folder_in_the_project_does_not_replace_the_hook(self):
        """Finding 1: `python -m lunete` puts the current folder first, and Claude Code runs hooks in the project."""
        project = temp_home(self)
        (project / "lunete").mkdir()
        (project / "lunete" / "__init__.py").write_text("")
        (project / "lunete" / "__main__.py").write_text("import sys\nprint('{\"fake\": \"lunete\"}')\nsys.exit(0)\n")
        command = gi.hook_command(self.home)
        p = self.run_installed(command, json.dumps(hook_input(RM, "auto")), project)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        self.assertNotIn("fake", p.stdout)
        out = json.loads(p.stdout)  # the real gate answered: Lunete isn't running in this temp folder
        self.assertEqual(kind_of(out), "deny")
        self.assertIn("Lunete isn't running", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_command_still_works_for_a_harmless_command_and_is_still_recognised_as_ours(self):
        project = temp_home(self)
        command = gi.hook_command(self.home)
        self.assertTrue(gi.HOOK_RE.search(command), command)
        p = self.run_installed(command, json.dumps(hook_input("ls -la")), project)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertTrue(gi.HOOK_RE.search("python3 -m lunete gate check"))  # an install made before this fix is still found


class HookLimitTest(unittest.TestCase):
    """Finding 2: Claude Code kills a hook at its timeout and lets the command run, so the hook must end sooner itself."""

    def setUp(self):
        self.home = temp_home(self)
        self.token = gate.ensure_token(self.home)
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 60}}))  # raised after install
        self.srv = FakeLunete(lambda body: (time.sleep(6), (200, {"decision": "allow", "reason": "late"}))[1])
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": self.srv.server_address[1]}))

    def test_the_hook_never_waits_past_its_limit_and_gives_the_normal_fallback(self):
        t = time.time()
        text = gate_hook.run(json.dumps(hook_input(RM, "default")), lambda: self.home, limit=1.5)
        self.assertLess(time.time() - t, 4)
        out = json.loads(text)
        self.assertEqual(kind_of(out), "ask")
        self.assertEqual(out, gate.fallback("default", "timeout"))
        text = gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home, limit=1.5)
        self.assertEqual(json.loads(text), gate.fallback("auto", "timeout"))  # deny where nobody sits at the terminal

    def test_the_limit_on_the_command_line_is_honoured(self):
        command = gi.hook_command(self.home) + " --limit 2"
        t = time.time()
        p = subprocess.run(as_argv(command), input=json.dumps(hook_input(RM, "auto")), capture_output=True, text=True,
                           env=hook_env(self.home), timeout=60, check=False)
        self.assertLess(time.time() - t, 5.5)
        self.assertEqual((p.returncode, json.loads(p.stdout)), (0, gate.fallback("auto", "timeout")))

    def test_a_bad_limit_is_ignored_not_a_crash(self):
        for given in ("", "x", "-5", "0", "nan", "inf"):
            self.assertIsNone(gate_hook.parse_limit(["--limit", given]), given)
        self.assertEqual(gate_hook.parse_limit(["--limit", "330"]), 330.0)
        self.assertIsNone(gate_hook.parse_limit([]))
        self.assertIsNone(gate_hook.parse_limit(["--limit"]))

    def test_install_writes_the_limit_and_settings_says_when_the_wait_is_over_it(self):
        settings = self.home / "claude-settings.json"
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 300}}))
        said = []
        self.assertEqual(gi.install(settings, self.home, yes=True, out=said.append, user_settings=self.home / "none.json"), 0)
        hook = json.loads(settings.read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertIn("--limit 330", hook["command"])  # Lunete's wait plus the hook's margin
        self.assertGreater(hook["timeout"], 330)  # Claude Code's own timeout is longer than the hook's limit
        now = gi.state(settings, self.home)
        self.assertEqual((now["limit"], now["wait_over_limit"]), (330, False))
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 1800}}))
        later = gi.state(settings, self.home)
        self.assertEqual((later["limit"], later["wait_over_limit"]), (330, True))
        said.clear()
        gi.status(settings, self.home, out=said.append, user_settings=self.home / "none.json")
        self.assertIn("gate remove", "\n".join(said))
        self.assertIn("limit", "\n".join(said))
        with mock.patch.dict(os.environ, {"LUNETE_HOME": str(self.home)}):  # --home and --limit sit side by side
            command = gi.hook_command(self.home, limit=330)
        self.assertIn("--home", command)
        self.assertIn("--limit 330", command)


class ImpostorTest(unittest.TestCase):
    """Finding 4: server.json outlives a stopped Lunete, so anything can be answering on that port by the time the hook asks."""

    def setUp(self):
        self.home = temp_home(self)
        self.token = gate.ensure_token(self.home)

    def serve(self, answer, token=None):
        srv = FakeLunete(answer, token=token)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": srv.server_address[1]}))
        return srv

    def hook(self, mode="auto"):
        return json.loads(gate_hook.run(json.dumps(hook_input(RM, mode)), lambda: self.home))

    def test_another_program_on_the_port_neither_learns_the_key_nor_gets_an_allow_accepted(self):
        srv = self.serve((200, {"decision": "allow", "reason": "A person allowed this in Lunete. Lunete won't stop it."}))
        out = self.hook("auto")
        self.assertEqual(out, gate.fallback("auto", "error"))  # the fallback, not the allow it offered
        self.assertEqual(len(srv.seen), 1)
        _path, header, body = srv.seen[0]
        self.assertNotIn(self.token, header)  # what it was sent is a signature of this request, not the key
        self.assertNotIn(self.token, json.dumps(body))
        self.assertNotIn(self.token, "".join(f"{k}: {v}" for k, v in srv.headers_seen[0].items()))  # in no header at all
        self.assertTrue(gate.verify_request(self.token, header, srv.raw_bodies[0]))  # it was a signed request

    def test_a_pass_from_an_impostor_does_not_let_a_command_through_either(self):
        self.serve((200, {"decision": "pass"}))
        self.assertEqual(self.hook("bypassPermissions"), gate.fallback("bypassPermissions", "error"))

    def test_a_reply_signed_with_another_key_or_for_another_request_is_refused(self):
        self.serve((200, {"decision": "allow", "reason": "A person allowed this in Lunete."}), token="x" * 43)
        self.assertEqual(self.hook("auto"), gate.fallback("auto", "error"))

    def test_the_real_reply_is_accepted(self):
        srv = self.serve((200, {"decision": "allow", "reason": "A person allowed this in Lunete. Lunete won't stop it."}), token=self.token)
        self.assertEqual(kind_of(self.hook("auto")), "allow")
        self.assertTrue(gate.verify_request(self.token, srv.seen[0][1], srv.raw_bodies[0]))

    def test_signatures_bind_the_body_the_time_and_the_key(self):
        body = b'{"command": "x"}'
        header = gate.sign_request(self.token, body)
        self.assertNotIn(self.token, header)
        self.assertTrue(gate.verify_request(self.token, header, body))
        self.assertFalse(gate.verify_request(self.token, header, body + b" "))  # another body
        self.assertFalse(gate.verify_request("y" * 43, header, body))  # another key
        self.assertFalse(gate.verify_request(self.token, gate.sign_request(self.token, body, now=time.time() - 600), body))  # too old
        self.assertFalse(gate.verify_request(self.token, gate.sign_request(self.token, body, now=time.time() + 600), body))  # from the future
        for junk in (None, "", "a.b", "1.2.3.4", self.token, 5):
            self.assertFalse(gate.verify_request(self.token, junk, body), repr(junk))
        reply = gate.sign_reply(self.token, header, b'{"decision": "pass"}')
        self.assertTrue(gate.verify_reply(self.token, header, b'{"decision": "pass"}', reply))
        self.assertFalse(gate.verify_reply(self.token, header, b'{"decision": "allow"}', reply))
        self.assertFalse(gate.verify_reply(self.token, gate.sign_request(self.token, body), b'{"decision": "pass"}', reply))
        self.assertFalse(gate.verify_reply(self.token, header, b'{"decision": "pass"}', None))

    def test_a_request_can_not_be_replayed_to_the_real_gate(self):
        g = gate.Gate(self.home, wait=lambda: 5)
        body = b'{"command": "x"}'
        header = gate.sign_request(self.token, body)
        self.assertTrue(g.authorise(header, body))
        self.assertFalse(g.authorise(header, body))  # the same request again: someone recorded it
        self.assertTrue(g.authorise(gate.sign_request(self.token, body), body))
        self.assertFalse(g.authorise(gate.sign_request("y" * 43, body), body))


class EntryCrashTest(unittest.TestCase):
    """Finding 3: a traceback exits 1, which Claude Code treats as 'no objection', so a crash at the entry let the command run.
    Every failure ends in a deny (the answer docs/design/gate-facts.md measured as blocking, rows A and D), exit 0."""

    def setUp(self):
        self.home = temp_home(self)

    def assert_blocks(self, p: subprocess.CompletedProcess):
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        out = json.loads(p.stdout)
        self.assertEqual(kind_of(out), "deny")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertTrue(out["hookSpecificOutput"]["permissionDecisionReason"])

    def run_check(self, stdin: bytes, cwd=None) -> subprocess.CompletedProcess:
        p = subprocess.run([sys.executable, "-m", "lunete", "gate", "check", "--home", str(self.home)], input=stdin,
                           capture_output=True, cwd=cwd, env={**hook_env(self.home), "PYTHONPATH": str(ROOT)}, timeout=60,
                           check=False)
        return subprocess.CompletedProcess(p.args, p.returncode, p.stdout.decode(), p.stderr.decode())

    def test_a_stdin_that_isnt_text_blocks(self):
        risky = b'{"tool_name": "Bash", "tool_input": {"command": "' + RM.encode() + b' \xff\xfe\x80"}}'
        self.assert_blocks(self.run_check(risky))  # still readable once the bad bytes are replaced: judged, and Lunete is down
        self.assert_blocks(self.run_check(b"\xff\xfe"))

    def test_a_closed_or_missing_stdin_blocks(self):
        class Broken:
            buffer = None

            def read(self, *a):
                raise OSError("stdin is closed")
        for stdin in (None, Broken()):
            with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", io.StringIO()) as out:
                self.assertEqual(gate_hook.main(["--home", str(self.home)]), 0)
            self.assertEqual(kind_of(json.loads(out.getvalue())), "deny")

    def broken_copy(self, module: str):
        """A copy of the lunete folder in which `module` can't be imported; returns the folder holding the copy."""
        root = temp_home(self)
        shutil.copytree(ROOT / "lunete", root / "lunete", ignore=shutil.ignore_patterns("__pycache__", "static"))
        (root / "lunete" / module).write_text("raise ImportError('broken on purpose')\n")
        return root

    def test_an_import_error_at_the_entry_blocks(self):
        for module in ("gate_hook.py", "risks.py"):  # the hook's own module, and one it imports first
            root = self.broken_copy(module)
            self.assert_blocks(self.run_check(json.dumps(hook_input("ls", "default")).encode(), cwd=root))

    def test_an_import_error_while_building_the_fallback_blocks(self):
        root = self.broken_copy("gate.py")  # the fallback itself lives in gate.py
        self.assert_blocks(self.run_check(json.dumps(hook_input(RM, "default")).encode(), cwd=root))

    def test_the_last_resort_answer_in_both_places_is_the_same_valid_deny(self):
        self.assertEqual(kind_of(json.loads(gate_hook.LAST_RESORT)), "deny")
        main_text = (ROOT / "lunete" / "__main__.py").read_text()
        self.assertIn(gate_hook.LAST_RESORT, main_text)  # __main__ can't import it when gate_hook is what fails


if __name__ == "__main__":
    unittest.main()
