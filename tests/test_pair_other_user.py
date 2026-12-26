# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The one-time link is on the browser's command line, which other users can read: their use of its code is refused."""
import contextlib
import io
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from lunete import auth as A
from lunete import server as S
from tests.test_hunt_server import Served

linux = unittest.skipUnless(sys.platform == "linux", "only Linux says whose a connection is")


@linux
class WhoseConnection(unittest.TestCase):
    """The real table first, then made-up ones for what a test can't arrange: a second user, a closed socket."""

    def row(self, local, remote, uid, inode=1):
        return f"  0: {local} {remote} 01 00000000:00000000 00:00000000 00000000 {uid:5} 0 {inode} 1\n"

    def table(self, *rows):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = Path(d.name) / "tcp"
        path.write_text("  sl  local_address rem_address   st\n" + "".join(rows), encoding="ascii")
        return mock.patch.object(A, "TCP_TABLES", (str(path),))

    peer, mine = ("127.0.0.1", 50000), ("127.0.0.1", 8787)

    def ends(self):
        return A._table_address(self.peer), A._table_address(self.mine)

    def test_a_real_connection_of_this_user_is_allowed_and_would_not_be_for_another(self):
        with socket.create_server(("127.0.0.1", 0)) as server, socket.create_connection(server.getsockname()) as client:
            conn, peer = server.accept()
            with conn:
                self.assertFalse(A.from_another_user(peer, conn.getsockname()))
                with mock.patch.object(A.os, "geteuid", return_value=os.geteuid() + 1):
                    self.assertEqual(A.from_another_user(peer, conn.getsockname()), os.geteuid() != 0)
            client.close()

    def test_another_users_socket_is_refused_and_roots_is_not(self):
        peer, mine = self.ends()
        with self.table(self.row(peer, mine, os.geteuid() + 1)):
            self.assertTrue(A.from_another_user(self.peer, self.mine))
        with self.table(self.row(peer, mine, 0)):
            self.assertFalse(A.from_another_user(self.peer, self.mine))

    def test_a_socket_already_closed_is_refused_although_the_table_calls_it_roots(self):
        peer, mine = self.ends()
        with self.table(self.row(peer, mine, 0, inode=0)):
            self.assertTrue(A.from_another_user(self.peer, self.mine))

    def test_a_missing_caller_is_refused_only_when_the_table_shows_our_end(self):
        peer, mine = self.ends()
        with self.table(self.row(mine, peer, os.geteuid())):
            self.assertTrue(A.from_another_user(self.peer, self.mine))
        with self.table():
            self.assertFalse(A.from_another_user(self.peer, self.mine))
        with mock.patch.object(A, "TCP_TABLES", ("/nonexistent/tcp",)):
            self.assertFalse(A.from_another_user(self.peer, self.mine))


@linux
class Pairing(Served):
    def pair(self, code):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/pair", json.dumps({"code": code}).encode(),
                                     {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root may pair")
    def test_another_users_try_is_refused_and_leaves_the_code_for_its_owner(self):
        code = self.owner.launch_code()
        with mock.patch.object(A.os, "geteuid", return_value=os.geteuid() + 1):
            self.assertEqual(self.pair(code), 403)
        self.assertEqual(self.pair(code), 200)

    @unittest.skipIf(getattr(os, "geteuid", lambda: 0)() == 0, "root may pair")
    def test_a_refusal_says_why_and_names_password_pairing_on_the_page_and_in_the_terminal(self):
        """Also what a root-run Lunete or WSL2's mirrored network gets, on an honest first start."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/pair",
                                     json.dumps({"code": self.owner.launch_code()}).encode(),
                                     {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"})
        terminal = io.StringIO()
        with mock.patch.object(A.os, "geteuid", return_value=os.geteuid() + 1), contextlib.redirect_stderr(terminal):
            with self.assertRaises(urllib.error.HTTPError) as got:
                urllib.request.urlopen(req, timeout=10)
            with got.exception as answer:
                page = json.load(answer)["error"]
        for said in (page, terminal.getvalue()):
            for part in ("another user", "can't tell", " password`", "Settings > Pairing"):
                self.assertIn(part, said)

    def test_a_caller_that_resets_the_connection_does_not_use_the_code_up(self):
        code = self.owner.launch_code()
        body = json.dumps({"code": code}).encode()
        asked, reset, checked = threading.Event(), threading.Event(), threading.Event()
        real = S.from_another_user

        def after_the_reset(*ends):
            asked.set()
            reset.wait(10)
            try:
                return real(*ends)
            finally:
                checked.set()

        with mock.patch.object(S, "from_another_user", after_the_reset):
            caller = socket.create_connection(("127.0.0.1", self.port))
            caller.sendall(f"POST /api/pair HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: http://127.0.0.1:{self.port}\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            self.assertTrue(asked.wait(10))
            caller.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            caller.close()  # a reset: neither end is left in Linux's table
            reset.set()
            self.assertTrue(checked.wait(10))
        self.assertEqual(self.pair(code), 200)


if __name__ == "__main__":
    unittest.main()
