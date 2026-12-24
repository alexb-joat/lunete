# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, server: odd requests, clients that leave or stall, damaged session files, many streams."""

import contextlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete.alerts import Acks, Alerter
from lunete.auth import Owner
from lunete.gate import Gate
from lunete.server import AlertsContext, Hub, list_sessions, load_history, read_session, serve
from lunete.settings import Settings
from tests.test_lunete import free_port

SID = "20260101-000000-demo.jsonl"


class Served(unittest.TestCase):
    """A real server on a free port with an owner, settings, alerts and the gate, all in a temporary folder."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.sessions = self.home / "sessions"
        self.sessions.mkdir()
        self.port = free_port()
        self.hub = Hub("demo", [], None, {})
        self.owner = Owner(self.home)
        self.settings = Settings(self.home / "settings.json")
        alerter = Alerter(self.hub.publish, self.settings, self.home / "alerts.jsonl")
        alerts = AlertsContext(alerter, self.home / "alerts.jsonl", Acks(self.home / "ack.json"))
        self.gate = Gate(self.home, self.hub.publish, self.settings)
        self.httpd = serve(self.hub, self.sessions, self.port, owner=self.owner, settings=self.settings,
                           alerts=alerts, gate=self.gate)
        self.errors = io.StringIO()
        self.httpd.handle_error = self._record(self.httpd.handle_error)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def _record(self, real):
        def handle(request, address):
            with contextlib.redirect_stderr(self.errors):
                real(request, address)
        return handle

    def raw(self, head: str, body: bytes = b"", timeout: float = 5) -> bytes:
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as s:
            s.sendall(head.encode("latin-1") + b"\r\n\r\n" + body)
            out = b""
            while chunk := s.recv(65536):
                out += chunk
        return out

    def status(self, reply: bytes) -> int:
        self.assertTrue(reply.startswith(b"HTTP/"), f"no reply at all: {reply[:60]!r} {self.errors.getvalue()[-300:]}")
        return int(reply.split()[1])

    def get(self, path: str, extra: str = "") -> bytes:
        return self.raw(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}{extra}")

    def post(self, path: str, body, token: str | None = None) -> bytes:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        key = f"\r\nX-Lunete-Key: {token}" if token else ""
        return self.raw(f"POST {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\nOrigin: http://127.0.0.1:{self.port}\r\n"
                        f"Content-Type: application/json\r\nContent-Length: {len(data)}{key}", data)


class StartsWithoutTheNetwork(unittest.TestCase):
    """Python's own HTTP server asks for this computer's network name as it starts. On GitHub's Macs that took over 30 seconds."""

    def test_starting_asks_nobody_for_this_computers_name(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, True)
        port = free_port()
        with mock.patch("socket.getfqdn", side_effect=AssertionError("it asked for this computer's name")):
            httpd = serve(Hub("demo", [], None, {}), home, port)
        self.addCleanup(httpd.server_close)
        self.assertEqual((httpd.server_name, httpd.server_port), ("127.0.0.1", port))


class OddRequests(Served):
    def test_after_that_is_no_number_is_refused(self):
        for after in ("-1", "1.5", "abc", "%C2%B2", "²", "9" * 5000):
            self.assertEqual(self.status(self.get(f"/api/events?after={after}")), 400, after[:20])
        self.assertEqual(self.errors.getvalue(), "")

    def test_a_content_length_that_is_no_number_is_refused(self):
        for path in ("/api/gate", "/api/pair"):
            for length in ("-1", "abc", "²", "9" * 5000):
                reply = self.raw(f"POST {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\nContent-Type: application/json\r\n"
                                 f"Content-Length: {length}" + (f"\r\nOrigin: http://127.0.0.1:{self.port}" if path == "/api/pair" else ""))
                self.assertEqual(self.status(reply), 413, f"{path} {length[:20]}")
        self.assertEqual(self.errors.getvalue(), "")

    def test_a_target_that_is_no_url_is_refused(self):
        for method in ("GET", "POST"):
            for target in ("//[", "http://[::1", "//]/x"):
                reply = self.raw(f"{method} {target} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}")
                self.assertEqual(self.status(reply), 404 if method == "GET" else 405, f"{method} {target}")
        self.assertEqual(self.errors.getvalue(), "")

    def test_wrong_types_in_every_field_get_an_answer(self):
        token = self.owner.start_session()
        odd = (None, 0, -1, 1e999, True, [], [1], [{}], {}, {"a": []}, "", "x" * 5000, "\ud800", "a\x00b")
        fields = {"/api/pair": ("code", "password"), "/api/password": ("current", "new"),
                  "/api/settings": ("change", "reset"), "/api/alerts/ack": ("ids",), "/api/2fa/confirm": ("code",),
                  "/api/2fa/disable": ("code",), "/api/2fa/verify": ("code",), "/api/nodes/switch": ("node", "token"),
                  "/api/gate/decide": ("id", "decision", "reason")}
        for path, names in fields.items():
            for name in names:
                for value in odd:
                    if path == "/api/password" and name == "new" and isinstance(value, str) and len(value) >= 8:
                        continue  # a real password change, which ends the sessions the loop uses
                    reply = self.post(path, {name: value}, token)
                    self.assertTrue(reply.startswith(b"HTTP/"), f"{path} {name}={value!r:.40}: {self.errors.getvalue()[-600:]}")
                    self.owner._fails.clear()
        self.assertEqual(self.errors.getvalue(), "")

    def test_every_kind_of_response_carries_the_csp(self):
        replies = [self.get(p) for p in ("/", "/static/app.js", "/static/vendor/xterm.css", "/icon.svg", "/api/state",
                                         "/api/nope", "/api/term", "/api/gate")]
        replies.append(self.get("/", "\r\nX-Other: 1"))
        replies.append(self.raw("GET / HTTP/1.0\r\nHost: evil.example"))
        replies.append(self.post("/api/nope", {}))
        for reply in replies:
            self.assertIn(b"Content-Security-Policy: default-src 'none'", reply.split(b"\r\n\r\n")[0], reply[:40])


class SurrogatesStay(Served):
    """A JSON body can carry half a character. Nothing it reaches may break a later page load."""

    def state_loads(self):
        reply = self.get("/api/state")
        self.assertEqual(self.status(reply), 200)
        json.loads(reply.split(b"\r\n\r\n", 1)[1])

    def test_in_a_published_event(self):
        self.hub.publish({"type": "note", "text": "a\ud800b"})
        self.state_loads()

    def test_in_the_session_file_and_on_the_stream(self):
        hub = Hub("demo", [], self.home / SID, {})
        self.addCleanup(hub.close)
        hub.publish({"type": "note", "text": "a\ud800b"})
        self.assertEqual(read_session(self.home, SID)[-1]["text"], "a\ud800b")
        self.hub.publish({"type": "note", "text": "a\ud800b"})
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            s.sendall(f"GET /api/events?after=0 HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
            data = b""
            while b"ud800b" not in data:
                chunk = s.recv(65536)
                self.assertTrue(chunk, "the stream ended")
                data += chunk

    def test_in_settings(self):
        token = self.owner.start_session()
        for change in ({"nodes": {"ninshubur_url": "http://127.0.0.1:1/\ud800"}}, {"team": {"name": "\ud800"}},
                       {"usage": {"week_anchor": "\ud800"}}, {"plans": {"dir": "/tmp/\ud800"}}, {"feed": {"key": "\ud800"}}):
            self.post("/api/settings", {"change": change}, token)
            self.assertEqual(self.status(self.get("/api/settings")), 200, str(change))
        self.assertEqual(self.errors.getvalue(), "")

    def test_in_acknowledged_alerts(self):
        token = self.owner.start_session()
        self.assertEqual(self.status(self.post("/api/alerts/ack", {"ids": ["a\ud800"]}, token)), 200)
        self.assertEqual(self.status(self.get("/api/alerts")), 200)
        self.assertEqual(self.errors.getvalue(), "")


class Leaving(Served):
    def test_a_reader_that_stalls_on_the_state_holds_nobody_up(self):
        for i in range(4000):
            self.hub.publish({"type": "note", "text": "x" * 2000, "n": i})
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        self.addCleanup(s.close)
        s.connect(("127.0.0.1", self.port))
        s.sendall(f"GET /api/state HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
        s.recv(1)  # the answer has started and the rest doesn't fit anywhere
        time.sleep(0.3)
        done = threading.Event()
        threading.Thread(target=lambda: (self.hub.publish({"type": "note"}), done.set()), daemon=True).start()
        published = done.wait(3)
        s.close()
        self.assertTrue(published, "publishing waited for a client that doesn't read")

    def test_clients_that_leave_mid_answer_print_nothing(self):
        for _ in range(2000):
            self.hub.publish({"type": "note", "text": "x" * 500})
        for path in ("/api/state", "/api/events?after=0", "/", "/static/app.js"):
            for _ in range(5):
                s = socket.create_connection(("127.0.0.1", self.port))
                s.sendall(f"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\0\0\0\0\0\0\0")  # reset, as a killed tab does
                s.close()
        time.sleep(0.5)
        self.hub.publish({"type": "note"})
        time.sleep(0.5)
        self.assertEqual(self.errors.getvalue(), "")

    def test_forty_streams_all_get_every_event_in_order(self):
        socks = []
        for _ in range(40):
            s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            self.addCleanup(s.close)
            s.sendall(f"GET /api/events?after=0 HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\n\r\n".encode())
            socks.append(s)
        for i in range(100):
            self.hub.publish({"type": "note", "n": i})
        for s in socks:
            data = b""
            while b'"n": 99' not in data:
                data += s.recv(65536)
            ids = [int(line[4:]) for line in data.split(b"\n") if line.startswith(b"id: ")]
            self.assertEqual(ids, list(range(1, 101)))


class DamagedSessions(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)

    def write(self, *lines: str):
        (self.folder / SID).write_text("".join(line + "\n" for line in lines), encoding="utf-8")

    def test_lines_that_are_no_event_are_left_out_of_the_history(self):
        now = time.time()
        self.write("12", '"text"', "[1]", "null", '{"ts": "soon"}', '{"ts": null}', '{"ts": [1]}', "{half",
                   json.dumps({"type": "note", "ts": now}))
        self.assertEqual([e["type"] for e in load_history(self.folder)], ["note"])
        self.assertTrue(all(isinstance(e, dict) for e in read_session(self.folder, SID)))

    def test_a_deeply_nested_line_is_skipped(self):
        self.write("[" * 100_000, json.dumps({"type": "note", "ts": time.time()}))
        self.assertEqual(len(read_session(self.folder, SID)), 1)

    @unittest.skipIf(sys.platform == "win32", "links need a privilege on Windows")
    def test_a_broken_link_among_the_sessions_is_not_listed(self):
        os.symlink(self.folder / "gone", self.folder / "20260101-000001-demo.jsonl")
        self.write("{}")
        self.assertEqual([s["id"] for s in list_sessions(self.folder)], [SID])


if __name__ == "__main__":
    unittest.main()
