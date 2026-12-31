# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Where two parts of approvals meet: masks and hidden characters with the project's name in an alert and with an answer nobody
gave, a held command with a sign-in that fails, and with a Lunete that stops. Every command and secret here is made up."""

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, gate_hook
from lunete.auth import Owner, issue_pair_code
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_gate import RM, ask_body, hook_input, kind_of, temp_home, until
from tests.test_lunete import free_port

ROOT = Path(__file__).resolve().parent.parent
LONG = "/srv/customers/north-harbour/bookings/archive/2026/december"  # over 40 characters that all look like a key


class NamesTest(unittest.TestCase):
    """The card, the line on the page and the computer's notification name the project: a name must not hide what it is."""

    @unittest.skipIf(os.name == "nt", "Windows and its file system treat some of these names in their own way")
    def test_hidden_characters_in_the_projects_and_the_worktrees_name_are_labelled(self):
        shop = temp_home(self) / "shop\u202egpj"
        tree = shop / ".claude" / "worktrees" / "fix\u200bcart"
        tree.mkdir(parents=True)
        (tree / ".git").write_text(f"gitdir: {shop}/.git/worktrees/x\n", encoding="utf-8")
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a repository's folder must start no program")):
            view = gate.Gate(temp_home(self)).submit({**ask_body(RM), "cwd": str(tree)}).view(True)
        self.assertEqual((view["project"], view["worktree"]), ("shop\u27e8U+202E\u27e9gpj", "fix\u27e8U+200B\u27e9cart"))
        self.assertNotIn("\u202e", json.dumps(view, ensure_ascii=False))


class NobodyThereTest(unittest.TestCase):
    def test_a_command_answered_with_no_page_open_is_saved_masked_and_labelled(self):
        """The card shows the long path. This command never had a card, and the log's rule holds for it."""
        home = temp_home(self)
        g = gate.Gate(home, wait=lambda: 30, page_away=lambda: 3600.0, page_url="http://127.0.0.1:4321/")
        req = g.submit(ask_body(f"rm -rf {LONG} \u202e# x && TOKEN=madeup run"))
        self.assertIn(LONG, req.view(True)["command"])
        answer = g.wait(req)
        self.assertEqual((answer["outcome"], answer["decision"]), ("no page", "ask"))
        kept = (home / gate.LOG_FILE).read_text(encoding="utf-8") + json.dumps([answer, g.log_rows()], ensure_ascii=False)
        for hidden in (LONG, "madeup", "\u202e"):
            self.assertNotIn(hidden, kept)
        self.assertIn("\u27e8U+202E\u27e9# x && TOKEN=\u2022\u2022\u2022 run", g.log_rows()["rows"][0]["what"])


class BrokenSignInTest(unittest.TestCase):
    """A held command, an open page, and a two-factor file that is damaged."""

    def setUp(self):
        self.home, self.port = temp_home(self), free_port()
        self.owner = Owner(self.home)
        self.owner.set_password("made up for this test")
        hub = Hub("demo", [], None, {})
        self.gate = gate.Gate(self.home, wait=lambda: 30, publish=hub.publish, page_away=hub.page_away)
        self.gate.poll_s, self.gate.page_grace_s = 0.05, 0.0
        httpd = serve(hub, self.home, self.port, None, self.owner, Settings(self.home / "settings.json"), gate=self.gate)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        (self.home / "server.json").write_text(json.dumps({"port": self.port}))
        stream = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        stream.request("GET", "/api/events?after=0")  # the page, not paired
        events = stream.getresponse()
        events.readline()
        self.addCleanup(stream.close)
        self.addCleanup(events.close)
        until(self, lambda: hub.page_away() is None)

    def ask(self, method, path, body=None, key=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, json.dumps(body or {}), {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                                                         **({"X-Lunete-Key": key} if key else {})})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def hold(self):
        out, call = {}, json.dumps(hook_input(RM, "auto"))
        t = threading.Thread(target=lambda: out.update(gate_hook.check(call, lambda: self.home) or {"passed": True}), daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        until(self, lambda: self.gate.pending())
        return out, self.gate.pending()[0]["id"]

    def damage(self):
        (self.home / "totp.json").write_text('{"secret": ""}')

    def test_a_page_that_cannot_sign_in_learns_nothing_and_the_command_keeps_waiting(self):
        self.damage()
        out, rid = self.hold()
        for _ in range(3):
            status, said = self.ask("POST", "/api/pair", {"password": "made up for this test", "code": "123456"})
            self.assertEqual(status, 403)
            self.assertIn("2fa status", said["error"])
        self.assertEqual(self.ask("GET", "/api/gate")[0], 401)
        self.assertEqual(self.ask("POST", "/api/gate/decide", {"id": rid, "decision": "allow"})[0], 401)
        time.sleep(0.3)
        self.assertEqual(out, {})  # the page is open, so it isn't "no page"
        key = self.ask("POST", "/api/pair", {"code": issue_pair_code(self.home)})[1]["token"]  # `lunete pair` still works
        self.assertEqual(self.ask("POST", "/api/gate/decide", {"id": rid, "decision": "deny"}, key)[0], 200)
        until(self, lambda: out)
        self.assertEqual(kind_of(out), "deny")

    def test_a_damaged_two_factor_file_never_lets_an_allow_through_and_never_stops_a_deny(self):
        key = self.ask("POST", "/api/pair", {"code": issue_pair_code(self.home)})[1]["token"]
        self.damage()
        out, rid = self.hold()
        for _ in range(6):  # past the lock on the fifth
            status, said = self.ask("POST", "/api/gate/decide", {"id": rid, "decision": "allow"}, key)
            self.assertEqual((status, said.get("step_up")), (403, True))
            status, said = self.ask("POST", "/api/2fa/verify", {"code": "123456"}, key)
            self.assertEqual(status, 403)
            self.assertIn("2fa status", said["error"])
        self.assertEqual(out, {})
        self.assertEqual(self.ask("POST", "/api/gate/decide", {"id": rid, "decision": "deny"}, key)[0], 200)
        until(self, lambda: out)
        self.assertEqual(kind_of(out), "deny")


class ProjectChangeTest(unittest.TestCase):
    """The Linux app stops its Lunete to change the project. A command that waits then must be answered, and never allowed."""

    def test_a_command_that_waits_when_lunete_is_stopped_falls_back_and_does_not_hold_the_stop_up(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home, project, port = Path(tmp.name) / "home", Path(tmp.name) / "project", free_port()
        home.mkdir()
        project.mkdir()
        env = {**os.environ, "LUNETE_HOME": str(home), "HOME": str(home), "USERPROFILE": str(home), "PYTHONPATH": str(ROOT)}
        p = subprocess.Popen([sys.executable, "-m", "lunete", "watch", str(project), "--no-open", "--port", str(port), "--until-stdin-closes"],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, cwd=home)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.addCleanup(p.stdin.close)

        def waiting():
            log = home / gate.LOG_FILE
            return log.exists() and log.read_text(encoding="utf-8").count('"request"') == 2
        until(self, lambda: self.answers(port), 30)
        for mode, want in (("default", "ask"), ("auto", "deny")):
            out, call = {}, json.dumps(hook_input(RM, mode, session=mode))
            t = threading.Thread(target=lambda call=call, out=out: out.update(gate_hook.check(call, lambda: home) or {"passed": True}), daemon=True)
            t.start()
            self.addCleanup(t.join, 5)
            setattr(self, mode, (out, want))
        until(self, waiting, 10)
        self.assertEqual((self.default[0], self.auto[0]), ({}, {}))  # just started, so a page may be on its way
        p.stdin.close()
        self.assertEqual(p.wait(timeout=5), 0)  # the app ends it by force after five seconds
        for out, want in (self.default, self.auto):
            until(self, lambda out=out: out)
            self.assertEqual(kind_of(out), want)

    @staticmethod
    def answers(port):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            c.request("GET", "/api/ping")
            return bool(c.getresponse().read())
        except OSError:
            return False
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
