# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A request refused before its body is read still gets its answer.

Closing a socket with unread data resets the connection: on Windows the refused program then loses the answer
(WinError 10053). Linux readers don't see that reset, so these tests look for its cause: bytes of the body still unread
in the server's socket when it closes. The server is the real one on a free port with a temporary data folder.
"""
from __future__ import annotations

import socket
import sys
import time
import unittest
from unittest import mock

from lunete import server
from tests import test_gate as tg

BODY = b"x" * (32 * 1024)  # more than the server takes in with the headers, less than MAX_POST


class RefusalBodyTest(unittest.TestCase):
    """The gate tests' server (a 1 s read timeout) without their tests."""

    wait_s = 30
    request = tg.ServerTest.request
    pair = tg.ServerTest.pair

    def setUp(self):
        tg.ServerTest.setUp(self)
        # How much the server takes in along with the headers: 8 KiB up to Python 3.13, 128 KiB since. Small, so that
        # part of the body is still in the socket on every version.
        self.httpd.RequestHandlerClass.rbufsize = 1024
        self.left = {}  # by the program's port: the bytes still unread when its connection closed
        real = self.httpd.shutdown_request

        def shutdown_request(request):
            try:
                port = request.getpeername()[1]
                request.setblocking(False)
                try:
                    self.left[port] = len(request.recv(1 << 20, socket.MSG_PEEK))
                except BlockingIOError:  # nothing waiting
                    self.left[port] = 0
            finally:
                real(request)

        self.httpd.shutdown_request = shutdown_request

    def closed(self, s: socket.socket, within: float = 3.0) -> int:
        """Wait for the server to close the connection; the bytes it left unread."""
        deadline = time.monotonic() + within
        port = s.getsockname()[1]
        while port not in self.left and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn(port, self.left, "the server did not close")
        return self.left[port]

    def head(self, method: str, path: str, headers: dict) -> bytes:
        h = {"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", **headers}
        lines = [f"{method} {path} HTTP/1.1", *(f"{k}: {v}" for k, v in h.items() if v is not None)]
        return ("\r\n".join(lines) + "\r\n\r\n").encode()

    def connect(self) -> socket.socket:
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        self.addCleanup(s.close)
        return s

    def read_to_end(self, s: socket.socket) -> bytes:
        """Everything the server sends. A reset raises ConnectionResetError here."""
        data = b""
        while chunk := s.recv(65536):
            data += chunk
        return data

    def assert_status(self, answer: bytes, status: int):
        self.assertEqual(answer.split(b" ", 2)[1:2], [str(status).encode()], answer[:200])
        self.assertTrue(answer.endswith(b"}"), answer[-200:])

    def refusals(self):
        origin = f"http://127.0.0.1:{self.port}"
        length = str(len(BODY))
        yield "gate, a web page", 403, "POST", "/api/gate", {"Origin": origin, "Content-Length": length}
        yield "gate, not JSON", 415, "POST", "/api/gate", {"Content-Type": "text/plain", "Content-Length": length}
        yield "foreign host", 403, "POST", "/api/ping", {"Host": "evil.example", "Content-Length": length}
        yield "read-only path", 405, "POST", "/api/progress", {"Origin": origin, "Content-Length": length}
        yield "foreign origin", 403, "POST", "/api/ping", {"Origin": "http://evil.example", "Content-Length": length}
        yield "not JSON", 415, "POST", "/api/ping", {"Origin": origin, "Content-Type": "text/plain", "Content-Length": length}
        for method in ("PUT", "DELETE", "PATCH"):
            yield method, 405, method, "/api/settings", {"Content-Length": length}

    def test_a_refused_request_leaves_none_of_its_body_unread(self):
        for label, status, method, path, headers in self.refusals():
            with self.subTest(label):
                s = self.connect()
                s.sendall(self.head(method, path, headers) + BODY)
                self.assert_status(self.read_to_end(s), status)
                self.assertEqual(self.closed(s), 0, "closed with the body unread")

    def test_a_body_sent_after_the_headers_is_taken_in(self):
        """http.client sends the two apart, so the answer can be on its way while the body is still coming."""
        s = self.connect()
        s.sendall(self.head("POST", "/api/progress", {"Origin": f"http://127.0.0.1:{self.port}", "Content-Length": str(len(BODY))}))
        self.assert_status(self.read_to_end(s), 405)  # the answer, and its end, without waiting for the body
        time.sleep(0.2)
        self.assertNotIn(s.getsockname()[1], self.left, "closed before the body arrived")
        s.sendall(BODY)
        self.assertEqual(self.closed(s), 0)

    def test_a_huge_missing_negative_or_false_length_is_answered_and_does_not_hold_the_thread(self):
        cases = [("huge", 413, str(10 ** 12)), ("too many digits", 413, "9" * 40), ("missing", 413, None),
                 ("negative", 413, "-1"), ("not a number", 413, "abc"), ("more than is sent", 405, "50000")]
        for label, status, length in cases:
            with self.subTest(label):
                path = "/api/progress" if status == 405 else "/api/ping"
                headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Length": length}
                s = self.connect()
                started = time.monotonic()
                s.sendall(self.head("POST", path, headers) + b"{}")
                self.assert_status(self.read_to_end(s), status)
                self.assertLess(time.monotonic() - started, 0.8, "the answer must not wait for the body")
                self.assert_let_go(s, started)

    def test_a_trickling_body_does_not_hold_the_thread_longer_than_the_timeout(self):
        s = self.connect()
        started = time.monotonic()
        s.sendall(self.head("POST", "/api/progress", {"Content-Length": "60000"}))
        self.assert_status(self.read_to_end(s), 405)
        self.assert_let_go(s, started)

    def assert_let_go(self, s: socket.socket, started: float):
        """Trickle a byte every 0.1 s until the server closes: that must be within its 1 s read timeout."""
        while s.getsockname()[1] not in self.left and time.monotonic() - started < 4:
            try:
                s.sendall(b"x")
            except OSError:
                break
            time.sleep(0.1)
        self.closed(s)
        self.assertLess(time.monotonic() - started, 2.5, "a thread was held past the read timeout")

    def test_headers_the_server_cannot_parse_are_refused_without_an_error(self):
        self.httpd.RequestHandlerClass.rbufsize = 65536  # all the headers taken in: none left to reset the connection
        errors = []
        self.httpd.handle_error = lambda *a: errors.append(sys.exc_info()[1])
        s = self.connect()
        s.sendall(self.head("POST", "/api/ping", {f"X-{i}": "1" for i in range(150)}))
        self.assertIn(b" 431 ", self.read_to_end(s).split(b"\r\n")[0])
        self.closed(s)
        self.assertEqual(errors, [])

    def test_no_more_than_max_post_is_taken_in(self):
        taken = []
        handler = self.httpd.RequestHandlerClass
        real = handler.setup

        def setup(h):
            real(h)
            read1 = h.rfile.read1

            def counting(n=-1):
                got = read1(n)
                taken.append(len(got))
                return got

            h.rfile.read1 = counting

        with mock.patch.object(handler, "setup", setup):
            s = self.connect()
            s.sendall(self.head("POST", "/api/progress", {"Content-Length": str(10 * server.MAX_POST)}))
            self.assert_status(self.read_to_end(s), 405)
            try:
                for _ in range(10):
                    s.sendall(b"x" * server.MAX_POST)
            except OSError:
                pass  # the server has had enough and closed
            deadline = time.monotonic() + 3
            while sum(taken) < server.MAX_POST and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.2)
        self.assertEqual(sum(taken), server.MAX_POST)


if __name__ == "__main__":
    unittest.main()
