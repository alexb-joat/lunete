# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A shell open in the Terminal tab ends with the session it was opened under: on Log out, on `pair --rotate`
(another process) and when the session runs out. Typing in it counts as use of the session; Lunete looking doesn't."""
from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import terminal as term
from lunete.auth import Owner
from lunete.server import Hub, serve
from tests.test_lunete import WsClient, free_port

REPO = Path(__file__).resolve().parents[1]


def gone(pid: int, within: float = 6.0) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


@unittest.skipUnless(term.supported() and os.name != "nt", "pty shells are POSIX")
class ShellEndsWithItsSessionTest(unittest.TestCase):
    def setUp(self):
        self.root, self.home = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.port = free_port()
        self.owner = Owner(self.home)
        self.httpd = serve(Hub("demo", [], None, {}), self.home, self.port, term.Terminal(self.root, self.owner), self.owner)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        for c in WsClient.open:
            c.f.close(), c.sock.close()
        WsClient.open.clear()
        self.httpd.shutdown()
        self.httpd.server_close()

    def shell(self) -> tuple[WsClient, str, int]:
        """An open shell that has run a command: (the tab, its session token, the shell's process id)."""
        token = self.owner.start_session()
        ws = WsClient(self.port)
        ws.hello(key=token)
        ws.send(term.OP_BIN, b"echo pid=$$=\n")
        out, end = b"", time.monotonic() + 10
        while not (found := re.search(rb"pid=(\d+)=", out)) and time.monotonic() < end:
            op, data = ws.recv()
            self.assertNotEqual(op, term.OP_CLOSE)
            out += data if op == term.OP_BIN else b""
        return ws, token, int(found.group(1))

    def assert_closed_as_ended(self, ws: WsClient) -> None:
        end = time.monotonic() + 8
        while time.monotonic() < end:
            op, data = ws.recv()
            if op == term.OP_CLOSE:
                self.assertEqual((int.from_bytes(data[:2], "big"), data[2:]), (1008, b"session ended"))
                return
            if op == term.OP_TEXT:
                self.assertNotIn("exit", json.loads(data))  # the page must not read it as the shell's own end
        self.fail("the shell stayed open")

    def log_out(self, token: str) -> None:
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("POST", "/api/logout", body=b"{}", headers={
            "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json", "X-Lunete-Key": token})
        self.assertEqual(c.getresponse().status, 200)
        c.close()

    def test_log_out_ends_an_open_shell_and_the_program_in_it(self):
        ws, token, pid = self.shell()
        ws.send(term.OP_BIN, b"sleep 60\n")
        self.log_out(token)
        self.assert_closed_as_ended(ws)
        self.assertTrue(gone(pid), "the shell still runs")

    def test_log_out_of_one_browser_leaves_another_browsers_shell(self):
        ws, _, _ = self.shell()
        other, token, _ = self.shell()
        self.log_out(token)
        self.assert_closed_as_ended(other)
        ws.send(term.OP_BIN, b"echo still-$((40+2))\n")
        self.assertIn(b"still-42", ws.read_until(b"still-42"))

    def test_rotate_in_another_process_ends_an_open_shell(self):
        ws, _, pid = self.shell()
        said = subprocess.run([sys.executable, "-m", "lunete", "pair", "--rotate"], cwd=REPO,
                              capture_output=True, text=True, timeout=30, env={**os.environ, "LUNETE_HOME": str(self.home)})
        self.assertIn("New owner key", said.stdout + said.stderr)  # its exit status is about the new link, not the key
        self.assert_closed_as_ended(ws)
        self.assertTrue(gone(pid), "the shell still runs")

    def test_a_shell_ends_when_its_session_runs_out(self):
        ws, _, pid = self.shell()
        self.owner.ttl_provider = lambda: 2
        self.assert_closed_as_ended(ws)
        self.assertTrue(gone(pid), "the shell still runs")

    def test_typing_in_the_shell_keeps_its_session(self):
        self.owner.ttl_provider = lambda: 3
        ws, token, _ = self.shell()
        for i in range(10):
            time.sleep(0.5)
            ws.send(term.OP_BIN, f"echo n{i}-$((40+2))\n".encode())
            self.assertIn(f"n{i}-42".encode(), ws.read_until(f"n{i}-42".encode()))
        self.assertTrue(self.owner.check(token))

    def test_tabs_that_stop_reading_give_their_places_back(self):
        tabs = [self.shell() for _ in range(term.MAX_SESSIONS)]
        for ws, _, _ in tabs:
            ws.send(term.OP_BIN, b"yes\n")
        time.sleep(1)  # unread output fills every buffer on the way, so a send to these tabs now waits
        for _, token, _ in tabs:
            self.log_out(token)
        for _, _, pid in tabs:
            self.assertTrue(gone(pid), "the shell still runs")
        time.sleep(3)  # the 2 s a tab gets to answer the close, and a margin
        self.shell()  # fails if Lunete answers "too many terminals open"

    def test_nothing_typed_after_log_out_runs_even_before_lunete_next_looks(self):
        with mock.patch.object(term, "SESSION_LOOK_S", 60, create=True):
            ws, token, pid = self.shell()
            self.log_out(token)
            ws.send(term.OP_BIN, b"touch typed-too-late\n")
            self.assert_closed_as_ended(ws)
        self.assertTrue(gone(pid), "the shell still runs")
        self.assertFalse((self.root / "typed-too-late").exists())


if __name__ == "__main__":
    unittest.main()
