# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The team view's approval rule: a held command runs with one person's access, so only that person's own Lunete, in a
browser paired with it, can allow or deny it. A teammate can't, by any road the team view opens."""

import http.client
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from lunete import gate, server
from lunete.auth import Owner, issue_pair_code
from lunete.server import Hub, serve
from lunete.settings import Settings
from lunete.sync import open_blob
from lunete.team import Team
from tests.test_gate import ask_body, free_port

PASS = "correct horse battery"
COMMAND = "rm -rf made-up-folder"


class Person:
    """One person's computer: their own Lunete, a browser paired with it, and their place in the shared team folder."""

    def __init__(self, case, folder: Path, name: str):
        self.home = Path(tempfile.mkdtemp(prefix="lunete-team-gate-"))
        case.addCleanup(shutil.rmtree, self.home, True)
        self.port = free_port()
        self.gate = gate.Gate(self.home, wait=lambda: 60)
        self.team = Team(self.home)
        self.team.setup(str(folder), PASS, name, new_team=True)
        httpd = serve(Hub("demo", [], None, {}), self.home, self.port, None, Owner(self.home), Settings(self.home / "settings.json"),
                      gate=self.gate, team=self.team)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        case.addCleanup(httpd.server_close)
        case.addCleanup(httpd.shutdown)
        self.key = self.post("/api/pair", {"code": issue_pair_code(self.home)})[1]["token"]

    def post(self, path, body, key=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}",
                                                   **({server.KEY_HEADER: key} if key else {})})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def waiting(self):
        return [p["id"] for p in self.gate.pending()]


class OnlyTheOwnerApproves(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lunete-team-folder-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.mei, self.kofi = Person(self, self.folder, "Mei"), Person(self, self.folder, "Kofi")
        self.held = self.mei.gate.submit(ask_body(COMMAND))
        for p in (self.mei, self.kofi, self.mei):
            p.team.tick()

    def test_a_teammates_browser_cannot_answer_and_the_owners_can(self):
        answer = {"id": self.held.id, "decision": "allow"}
        self.assertEqual(self.mei.post("/api/gate/decide", answer, key=self.kofi.key)[0], 401)  # his key, on her Lunete
        self.assertEqual(self.mei.post("/api/gate/decide", answer)[0], 401)
        self.assertEqual(self.kofi.post("/api/gate/decide", answer, key=self.kofi.key)[0], 404)  # her request, on his
        self.assertEqual(self.mei.waiting(), [self.held.id])
        status, body = self.mei.post("/api/gate/decide", answer, key=self.mei.key)
        self.assertEqual((status, body["outcome"], self.mei.waiting()), (200, "allowed", []))

    def test_nothing_a_teammate_writes_into_the_shared_folder_answers_it(self):
        honest, rid = self.kofi.team._payload, self.held.id
        for forged in ({"decisions": [{"id": rid, "decision": "allow"}]}, {"gate": {"id": rid, "decision": "allow", "by": "person"}},
                       {"helping": [f"{self.mei.team.cfg['member']}:{rid}"]}):
            with self.subTest(forged):
                self.kofi.team._payload = lambda now, others, forged=forged: {**honest(now, others), **forged}
                self.kofi.team.write()
                file = self.folder / f"lunete-team-{self.kofi.team.cfg['member']}.json"
                read = open_blob(self.mei.team.key(), file.read_text(encoding="utf-8"))
                self.assertEqual({k: read[k] for k in forged}, forged)  # her Lunete can open it and does hold the forged answer
                self.mei.team.tick()
                self.mei.team.view()
                self.assertEqual(self.mei.waiting(), [rid])
                self.assertIsNone(self.held.result)

    def test_the_team_file_says_nothing_about_a_held_command(self):
        self.mei.team.write()
        file = self.folder / f"lunete-team-{self.mei.team.cfg['member']}.json"
        shared = json.dumps(open_blob(self.mei.team.key(), file.read_text(encoding="utf-8")))
        self.assertIn("Mei", shared)  # it did open
        for private in (COMMAND, "made-up-folder", self.held.id, "rm -rf"):
            self.assertNotIn(private, shared)


if __name__ == "__main__":
    unittest.main()
