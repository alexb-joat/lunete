# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Tests for the approval code that a deliberate break showed to be missing (25 Dec 2026): each one here passes on the code
as it is and fails on one small mistake that no other test noticed."""

import http.server
import json
import os
import shlex
import threading
import time
import unittest
from unittest import mock

from lunete import gate, gate_hook, gate_preview
from lunete import gate_install as gi
from lunete.redact import MASK, redact_command
from tests.test_gate import RM, SECRET, ask_body, hook_input, kind_of, temp_home
from tests.test_hunt_gate_install import Base


class CardTest(unittest.TestCase):
    """What the card shows is what runs."""

    def setUp(self):
        self.home = temp_home(self)
        self.gate = gate.Gate(self.home, wait=lambda: 30)

    def card(self, command: str, **more) -> dict:
        req = self.gate.submit({**ask_body(command), **more})
        self.assertIsNotNone(req, command)
        return req.view(True)

    def test_a_cut_command_says_that_it_is_cut(self):
        self.assertTrue(self.card("rm -rf build " + "word " * 1000)["truncated"])

    def test_cut_is_about_what_is_shown_not_about_what_was_written(self):
        grown = self.card("rm -rf build " + "\u200b" * 1000)  # each hidden character shows as eight
        self.assertTrue(grown["truncated"])
        self.assertIn(" characters are not shown …", grown["command"])  # said where the middle is left out
        self.assertFalse(self.card("rm -rf build --token " + "x" * 5000)["truncated"])  # one mask, and all of it is shown

    def test_hidden_characters_are_announced(self):
        self.assertTrue(self.card("rm -rf \u202egpj.sotohp")["hidden"])
        self.assertFalse(self.card("rm -rf photos.jpg")["hidden"])

    def test_every_danger_is_named(self):
        texts = [r["text"] for r in self.card("sudo rm -rf build")["rules"]]
        self.assertEqual(len(texts), 2, texts)
        self.assertTrue(any("administrator" in t for t in texts), texts)

    def test_a_command_inside_a_masked_value_is_still_held(self):
        card = self.card("PASSWORD='rm -rf build' sh -c \"$PASSWORD\"")
        self.assertIn("rm -rf build", card["command"])  # what is held stays readable (25 Dec 2026)
        with mock.patch.object(gate, "redact_command", return_value=MASK):
            self.assertTrue(self.card("rm -rf build")["rules"])  # and if a mask covered it, the rules read the raw command

    def test_a_folder_whose_name_is_masked_is_still_measured(self):
        folder = temp_home(self)
        name = "a1" * 25
        (folder / name).mkdir()
        (folder / name / "file").write_bytes(b"x" * 10)
        card = self.card(f"rm -rf {name}", cwd=str(folder))
        self.assertNotIn(name, card["command"])
        self.assertEqual((card["preview"]["items"], card["preview"]["bytes"], card["preview"]["missing"]), (2, 10, []))

    def test_a_failure_is_not_told_of_a_command_that_differs_only_in_its_secret(self):
        first = self.gate.submit(ask_body("rm -rf build --token one"))
        self.gate.decide(first.id, "allow")
        self.gate._ended({"id": first.id, "session": "s1", "command": first.saved, "key": first.key},
                         {"state": "failed", "code": 1, "line": "no"})
        same, other = self.card("rm -rf build --token one"), self.card("rm -rf build --token two")
        self.assertEqual(same["command"], other["command"])
        self.assertEqual(same["earlier"]["times"], 1)
        self.assertIsNone(other["earlier"])


class AnswerTest(unittest.TestCase):
    """One answer, for the right request, written down as what it was."""

    def setUp(self):
        self.home = temp_home(self)
        self.events: list[dict] = []
        self.gate = gate.Gate(self.home, wait=lambda: 30, publish=self.events.append)

    def test_the_wait_running_out_after_an_answer_changes_nothing(self):
        req = self.gate.submit(ask_body(RM, "auto"))
        self.gate.decide(req.id, "allow")
        self.assertEqual(self.gate._finish(req, "no answer", None, None)["decision"], "allow")
        self.assertEqual([r["outcome"] for r in self.gate.log_rows()["rows"]], ["allowed"])

    def test_a_secret_typed_as_the_reason_is_masked(self):
        req = self.gate.submit(ask_body(RM))
        result = self.gate.decide(req.id, "deny", f"wrong key, use {SECRET}")
        self.assertIn("wrong key, use ", result["reason"])
        self.assertNotIn(SECRET, result["reason"] + (self.home / "gate.jsonl").read_text(encoding="utf-8"))

    def test_an_answer_puts_forward_only_the_next_request_of_its_own_session(self):
        first = self.gate.submit(ask_body(RM, session="s1"))
        self.gate.submit(ask_body(RM, session="s2"))
        self.gate.decide(first.id, "deny")
        self.assertEqual([e for e in self.events if e["action"] == "next"], [])

    def test_a_hook_that_hung_up_is_not_logged_as_the_persons_answer(self):
        req = self.gate.submit(ask_body(RM))
        self.gate.poll_s = 0.01
        self.assertEqual(self.gate.wait(req, alive=lambda: False)["outcome"], "gone")
        self.assertEqual(self.gate.log_rows()["rows"][0]["who"]["name"], "no answer")
        self.assertEqual(self.gate.log_rows(person_only=True)["rows"], [])

    def test_a_wait_that_cannot_be_read_is_the_usual_one(self):
        def broken():
            raise KeyError("wait_seconds")
        self.assertEqual(gate.Gate(self.home, wait=broken).wait_s(), gate.DEFAULT_WAIT_S)

    def test_an_older_log_line_shows_its_hidden_characters(self):
        rec = {"ts": 1, "event": "outcome", "id": "x", "outcome": "allowed", "by": "person", "command": "rm -rf \u202egpj.sotohp"}
        (self.home / "gate.jsonl").write_text(json.dumps(rec) + "\n", encoding="utf-8")
        self.assertEqual(self.gate.log_rows()["rows"][0]["what"], "rm -rf ⟨U+202E⟩gpj.sotohp")

    def test_a_request_stamped_ahead_cannot_be_sent_again_while_its_stamp_is_good(self):
        now, token = 1_800_000_000, gate.read_token(self.home)
        header = gate.sign_request(token, b"{}", now + gate.SIGN_WINDOW_S - 1)
        with mock.patch.object(gate.time, "time", lambda: now):
            self.assertTrue(self.gate.authorise(header, b"{}"))
        later = now + 2 * gate.SIGN_WINDOW_S - 10
        self.assertTrue(gate.verify_request(token, header, b"{}", later))  # still fresh: only the record can refuse it
        with mock.patch.object(gate.time, "time", lambda: later):
            self.assertFalse(self.gate.authorise(header, b"{}"))


class PreviewTest(unittest.TestCase):
    """The names under "It would delete"."""

    def setUp(self):
        self.dir = temp_home(self)

    def test_a_hidden_character_in_a_file_name_is_shown(self):
        try:
            (self.dir / "a\u202egpj.txt").write_text("x")
        except OSError:
            self.skipTest("this disk doesn't take the name")
        self.assertEqual(gate_preview.preview("rm -rf a*", str(self.dir))["names"], ["a⟨U+202E⟩gpj.txt"])

    def test_a_folder_beside_the_home_folder_keeps_its_name(self):
        for name in ("ann", "ann2"):
            (self.dir / name).mkdir()
        home = str(self.dir / "ann")
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            beside = gate_preview.preview("rm -rf " + (self.dir / "ann2").as_posix(), home)
        self.assertEqual(beside["names"], [(self.dir / "ann2").as_posix() + "/"])

    def test_a_quoted_tilde_is_a_name_not_the_home_folder(self):
        for command in ("rm -rf '~'", 'rm -rf "~"', "rm -rf \\~"):
            self.assertEqual(gate_preview.operands(command, str(self.dir)), [str(self.dir / "~")], command)


class HookTest(unittest.TestCase):
    """The hook between Claude Code and Lunete."""

    def setUp(self):
        self.home = temp_home(self)

    def test_a_risky_command_on_a_later_line_is_asked_about(self):
        asked = []
        for command in (f"cd shop\n{RM}", f"\n{RM}", f"# tidy up\r\n{RM}", f"echo a\necho b\n{RM}\necho c"):
            gate_hook.run(json.dumps(hook_input(command)), lambda: self.home, lambda home, body: asked.append(body["command"]))
            self.assertEqual(asked[-1:], [command])

    def test_the_folder_the_session_and_the_calls_id_go_with_the_command(self):
        asked = []
        gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home, lambda home, body: asked.append(body))
        self.assertEqual(asked, [{"session_id": "s1", "cwd": "/tmp/x", "tool_use_id": "toolu_s1", "permission_mode": "auto",
                                  "command": RM}])

    def test_an_answer_given_just_after_lunetes_wait_still_arrives(self):
        token = gate.ensure_token(self.home)

        class Lunete(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                time.sleep(0.6)
                reply = json.dumps({"decision": "allow", "reason": "A person allowed this."}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(reply)))
                self.send_header(gate_hook.REPLY_HEADER, gate.sign_reply(token, self.headers[gate_hook.KEY_HEADER], reply))
                self.end_headers()
                self.wfile.write(reply)

        srv = http.server.HTTPServer(("127.0.0.1", 0), Lunete)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": srv.server_address[1]}))
        with mock.patch.object(gate_hook, "configured_wait", lambda home: 0.3), mock.patch.object(gate_hook, "CLIENT_MARGIN_S", 10):
            out = json.loads(gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home))
        self.assertEqual(kind_of(out), "allow")


class InstallTest(Base):
    """A hook that Claude Code would kill, or that can't start, lets the command run: it has to be said, or mended."""

    def install_a_dead_hook(self) -> None:
        with mock.patch.object(gi.sys, "executable", str(self.dir / "old-lunete" / "python3")):
            self.assertEqual(self.install(), 0, "\n".join(self.lines))

    def test_a_timeout_or_a_limit_that_leaves_no_margin_is_called_short(self):
        margin = gate_hook.CLIENT_MARGIN_S
        self.assertEqual([gi.timeout_short({"timeout": 300 + more}, 300) for more in (1, margin, margin + 1)], [True, True, False])
        self.assertEqual([gi.over_limit({"command": f"x --limit {300 + more}"}, 300) for more in (0, margin - 1, margin)],
                         [True, True, False])

    def test_a_repair_also_brings_the_timeout_up_to_date(self):
        self.install_a_dead_hook()
        (self.home / "settings.json").write_text(json.dumps({"approvals": {"wait_seconds": 1200}}))
        self.assertEqual(self.install(), 0)
        entry = json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertEqual(entry["timeout"], gi.hook_timeout(self.home))
        self.assertGreater(entry["timeout"], 1200)

    def test_remove_after_a_repair_keeps_what_the_person_changed_before_it(self):
        self.path.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
        self.install_a_dead_hook()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.path.write_text(json.dumps({**data, "theme": "light"}, indent=2), encoding="utf-8")
        self.assertEqual(self.install(), 0)
        self.assertEqual(self.remove(), 0)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"theme": "light"})

    @unittest.skipIf(os.name == "nt", "Windows has no execute permission")
    def test_a_python_that_may_not_be_run_is_a_broken_hook(self):
        program = self.dir / "python3"
        program.write_text("#!/bin/sh\n")
        program.chmod(0o644)
        hook = {"command": f"{shlex.quote(str(program))} -m lunete gate check"}
        self.assertEqual(gi.missing_part(hook), str(program))
        program.chmod(0o755)
        self.assertIsNone(gi.missing_part(hook))

    @unittest.skipIf(os.name == "nt", "a POSIX command line")
    def test_a_working_hook_counts_though_a_dead_one_stands_before_it(self):
        dead, works = f"{shlex.quote(str(self.dir / 'gone' / 'python3'))} -m lunete gate check", gi.hook_command()
        self.path.write_text(json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": c, "timeout": 420} for c in (dead, works)]}]}}))
        self.assertEqual(gi.state(self.path, self.home, user_settings=self.other)["hook"], "installed")

    def test_status_finds_the_hook_in_this_folders_local_settings(self):
        here = self.dir / "project" / "part"
        (self.dir / "project" / ".git").mkdir(parents=True)
        local = here / ".claude" / "settings.local.json"
        self.assertEqual(gi.install(local, temp_home(self), yes=True, out=lambda s: None, user_settings=self.other), 0)
        with mock.patch.object(gi.Path, "cwd", return_value=here):
            gi.status(self.path, self.home, out=self.lines.append, user_settings=self.other)
        self.assertIn(f"Also installed in {local}", "\n".join(self.lines))


class MaskTest(unittest.TestCase):
    """A mask hides the whole secret and nothing else."""

    def shows(self, command: str, shown: str) -> None:
        self.assertEqual(redact_command(command, limit=None, paths=True), shown)

    def test_a_command_given_to_eval_in_one_word_is_read_as_a_command(self):
        self.shows("eval 'TOKEN=pw;reboot'", f"eval 'TOKEN={MASK};reboot'")

    def test_a_secret_with_another_secret_in_it_is_hidden_to_its_end(self):
        self.shows("tool --password 'one TOKEN=two three' -v", f"tool --password {MASK} -v")

    def test_a_hash_inside_a_word_starts_no_comment(self):
        self.shows("open page#top; PASSWORD='line one\nline two' run", f"open page#top; PASSWORD={MASK}\n{MASK} run")

    def test_a_basic_authorization_header_is_hidden(self):
        self.shows("curl -H 'Authorization: Basic Ym9iOnB3MTIz' host", f"curl -H 'Authorization: Basic {MASK}' host")

    def test_a_secret_in_a_command_inside_a_command_is_hidden(self):
        self.shows("bash -c \"sh -c 'TOKEN=pw run'\"", f"bash -c \"sh -c 'TOKEN={MASK} run'\"")

    def test_a_bare_slack_token_is_hidden(self):
        self.shows("echo " + "xoxb-" + "1234567890-abcdef", f"echo {MASK}")

    def test_a_name_with_credentials_in_it_is_hidden(self):
        for name in ("DB_CREDENTIAL", "SERVICE_CREDENTIALS"):
            self.shows(f"{name}=bob-pw run", f"{name}={MASK} run")


if __name__ == "__main__":
    unittest.main()
