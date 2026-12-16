# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): the gate's two endpoints over real HTTP, with requests that are wrong in
every way a program on this computer could make them.

The server is the real one on a free port with a temporary data folder.
"""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time
import unittest

from lunete import gate, gate_hook, server
from tests import test_gate as tg
from tests.test_gate import RM, ask_body


class HttpHunt(unittest.TestCase):
    """The real server's setup and helpers from the gate tests, without their tests."""

    wait_s = 30
    setUp = tg.ServerTest.setUp
    request = tg.ServerTest.request
    pair = tg.ServerTest.pair
    decide = tg.ServerTest.decide
    signed = tg.ServerTest.signed
    ask_in_background = tg.ServerTest.ask_in_background
    pending = tg.ServerTest.pending

    def raw(self, request: bytes, wait: float = 3.0) -> bytes:
        """Bytes in, bytes out: for requests an HTTP client library won't make."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=wait) as s:
            s.sendall(request)
            data = b""
            try:
                while chunk := s.recv(65536):
                    data += chunk
            except TimeoutError:
                pass
            return data

    def ask(self, body, headers=None, raw_body: bytes | None = None):
        payload = raw_body if raw_body is not None else json.dumps(body).encode()
        h = {"Content-Type": "application/json", gate_hook.KEY_HEADER: gate.sign_request(self.token, payload), **(headers or {})}
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/gate", payload, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def rows(self) -> list[dict]:
        try:
            return [json.loads(line) for line in self.gate.log_path.read_text(encoding="utf-8").splitlines()]
        except OSError:
            return []


class AskIsStrictTest(HttpHunt):
    def test_requests_that_are_not_the_hooks_are_refused_and_hold_nothing(self):
        for label, kwargs in {
            "not json": {"body": None, "raw_body": b"nope"},
            "a list": {"body": ["rm -rf x"]},
            "no command": {"body": {"session_id": "s"}},
            "command a number": {"body": {"command": 5}},
            "command a list": {"body": {"command": ["rm", "-rf", "x"]}},
            "command null": {"body": {"command": None}},
            "empty": {"body": None, "raw_body": b""},
        }.items():
            status, _ = self.ask(kwargs["body"], raw_body=kwargs.get("raw_body"))
            self.assertIn(status, (400, 401, 413), label)
            self.assertEqual(self.pending(), [], label)

    def test_a_page_may_not_ask_and_an_unsigned_or_wrongly_signed_request_is_refused(self):
        body = ask_body(RM)
        payload = json.dumps(body).encode()
        origin = {"Origin": f"http://127.0.0.1:{self.port}"}
        self.assertEqual(self.ask(body, headers=origin)[0], 403)
        for header in (None, "", "x", self.token, f"{int(time.time())}.aa.{'0' * 64}", gate.sign_request(self.token, payload + b" ")):
            h = {"Content-Type": "application/json"}
            if header is not None:
                h[gate_hook.KEY_HEADER] = header
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("POST", "/api/gate", payload, h)
            status = c.getresponse().status
            c.close()
            self.assertEqual(status, 401, repr(header)[:30])
        self.assertEqual(self.pending(), [])

    def test_the_gate_token_itself_sent_as_the_pairing_key_decides_nothing(self):
        out = self.ask_in_background()
        tg.until(self, lambda: len(self.pending()) == 1)
        rid = self.pending()[0]["id"]
        for key in (self.token, "", "x" * 43, None):
            status, _ = self.decide(rid, "allow", key=key or False)
            self.assertIn(status, (401, 403), repr(key))
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(self.decide(rid, "deny")[0], 200)
        tg.until(self, lambda: "answer" in out)

    def test_bad_lengths_and_content_types_are_refused_without_a_hold(self):
        base = f"POST /api/gate HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n"
        sig = gate_hook.KEY_HEADER
        for label, request in {
            "no length": base + f"{sig}: x\r\nContent-Type: application/json\r\n\r\n",
            "negative": base + f"{sig}: x\r\nContent-Type: application/json\r\nContent-Length: -5\r\n\r\n{{}}",
            "text length": base + f"{sig}: x\r\nContent-Type: application/json\r\nContent-Length: abc\r\n\r\n{{}}",
            "huge": base + f"{sig}: x\r\nContent-Type: application/json\r\nContent-Length: 99999999999\r\n\r\n{{}}",
            "wrong type": base + f"{sig}: x\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\n{{}}",
            "no type": base + f"{sig}: x\r\nContent-Length: 2\r\n\r\n{{}}",
        }.items():
            reply = self.raw(request.encode())
            status = int(reply.split(b" ", 2)[1]) if reply.startswith(b"HTTP/") else None
            self.assertIn(status, (400, 401, 411, 413, 415, None), label)
        self.assertEqual(self.pending(), [])

    def test_a_signed_request_sent_twice_holds_once_and_the_second_is_refused(self):
        body = ask_body(RM)
        payload = json.dumps(body).encode()
        header = gate.sign_request(self.token, payload)
        results = []

        def send():
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            c.request("POST", "/api/gate", payload, {"Content-Type": "application/json", gate_hook.KEY_HEADER: header})
            results.append(c.getresponse().status)
            c.close()
        first = threading.Thread(target=send, daemon=True)
        first.start()
        tg.until(self, lambda: len(self.pending()) == 1)
        send()  # the recorded request, replayed while the first is still held
        self.assertEqual(results, [401])
        self.assertEqual(len(self.pending()), 1)
        self.decide(self.pending()[0]["id"], "deny")
        first.join(10)
        self.assertEqual(results, [401, 200])


class TextThatFilesCantHoldTest(HttpHunt):
    def test_a_command_with_a_lone_surrogate_is_listed_answered_and_replied_to(self):
        out = self.ask_in_background("rm -rf a\ud800b \ud83d")
        tg.until(self, lambda: len(self.pending()) == 1)
        status, listed = self.request("GET", "/api/gate", headers=self.paired)
        self.assertEqual(status, 200)
        self.assertEqual(len(listed["pending"]), 1)
        self.assertEqual(self.decide(listed["pending"][0]["id"], "deny", "not \udc00 this")[0], 200)
        tg.until(self, lambda: "answer" in out)
        self.assertEqual(out["answer"][0], 200)
        self.assertEqual(out["answer"][1]["decision"], "deny")

    def test_control_and_direction_characters_in_a_command_stay_in_the_json_the_page_reads(self):
        out = self.ask_in_background("rm -rf a\x00\x1b[31m\u202e b")
        tg.until(self, lambda: len(self.pending()) == 1)
        status, listed = self.request("GET", "/api/gate", headers=self.paired)
        self.assertEqual(status, 200)
        self.assertEqual(self.decide(listed["pending"][0]["id"], "deny")[0], 200)
        tg.until(self, lambda: "answer" in out)


class DecideIsStrictTest(HttpHunt):
    def hold(self):
        out = self.ask_in_background()
        tg.until(self, lambda: len(self.pending()) == 1)
        return out, self.pending()[0]["id"]

    def post(self, body, key="paired"):
        h = {"Origin": f"http://127.0.0.1:{self.port}"}
        if key:
            h[server.KEY_HEADER] = self.key
        return self.request("POST", "/api/gate/decide", body, h)

    def test_ids_decisions_and_reasons_of_the_wrong_type_are_a_400_or_404_never_a_500(self):
        out, rid = self.hold()
        for body in ({}, {"id": rid}, {"decision": "allow"}, {"id": 5, "decision": "allow"}, {"id": [rid], "decision": "deny"},
                     {"id": {"a": 1}, "decision": "deny"}, {"id": rid, "decision": ["allow"]}, {"id": rid, "decision": None},
                     {"id": rid, "decision": "Allow"}, {"id": rid, "decision": "deny", "reason": 5}, {"id": rid, "decision": "deny", "reason": ["x"]},
                     {"id": "nope", "decision": "deny"}, {"id": "", "decision": "deny"}):
            status, _ = self.post(body)
            self.assertIn(status, (400, 404), body)
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(self.post({"id": rid, "decision": "deny"})[0], 200)
        tg.until(self, lambda: "answer" in out)

    def test_a_second_answer_gets_a_404_and_the_log_has_one_outcome(self):
        out, rid = self.hold()
        self.assertEqual(self.post({"id": rid, "decision": "deny"})[0], 200)
        self.assertEqual(self.post({"id": rid, "decision": "allow"})[0], 404)
        tg.until(self, lambda: "answer" in out)
        self.assertEqual(out["answer"][1]["decision"], "deny")
        self.assertEqual([r["outcome"] for r in self.rows() if r["event"] == "outcome" and r["id"] == rid], ["denied"])

    def test_an_answer_after_the_wait_ran_out_gets_a_404_and_the_hook_got_the_fallback(self):
        self.gate._wait = lambda: 1
        out = self.ask_in_background(mode="auto")
        tg.until(self, lambda: len(self.pending()) == 1)
        rid = self.pending()[0]["id"]
        tg.until(self, lambda: "answer" in out, seconds=10)
        self.assertEqual(self.post({"id": rid, "decision": "allow"})[0], 404)
        self.assertEqual(out["answer"][1]["decision"], "deny")  # auto mode: nobody could be asked, so refused
        self.assertEqual([r["outcome"] for r in self.rows() if r["event"] == "outcome" and r["id"] == rid], ["no answer"])

    def test_a_decision_without_a_pairing_key_or_from_a_page_that_is_not_ours_is_refused(self):
        out, rid = self.hold()
        status, _ = self.request("POST", "/api/gate/decide", {"id": rid, "decision": "allow"}, {"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertIn(status, (401, 403))
        status, _ = self.request("POST", "/api/gate/decide", {"id": rid, "decision": "allow"},
                                 {"Origin": "http://evil.example", server.KEY_HEADER: self.key})
        self.assertIn(status, (401, 403))
        status, _ = self.request("POST", "/api/gate/decide", {"id": rid, "decision": "allow"}, {server.KEY_HEADER: self.key})
        self.assertIn(status, (401, 403))
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(self.post({"id": rid, "decision": "deny"})[0], 200)
        tg.until(self, lambda: "answer" in out)


if __name__ == "__main__":
    unittest.main()
