# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): the hook against input and servers that misbehave.

The rule for every case: the hook prints nothing (no opinion) only for a call it has judged harmless, and otherwise
prints one line of valid JSON that is never `allow` unless a person's signed answer said so. Exit code 0 always.
"""
from __future__ import annotations

import http.server
import io
import json
import math
import random
import socket
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from lunete import gate, gate_hook
from lunete import gate_install as gi
from tests.test_gate import RM, hook_input, kind_of, temp_home


def parsed(out: str):
    return json.loads(out) if out else None


class OddInputTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        gate.ensure_token(self.home)  # no server.json: a risky call finds Lunete not running

    def run_hook(self, raw: str) -> str:
        return gate_hook.run(raw, lambda: self.home)

    def test_text_that_is_not_a_call_is_answered_with_a_block_never_a_pass(self):
        for raw in ("", " ", "not json", "{", '{"tool_name": "Bash", "tool_input": {"command": "rm -rf x"', "\x00\x00", "\ufffd" * 50,
                    "[" * 100_000, '{"a":' * 50_000, "nul\x00json", "'single'"):
            out = parsed(self.run_hook(raw))
            self.assertIsNotNone(out, repr(raw[:20]))
            self.assertIn(kind_of(out), ("deny", "ask"), repr(raw[:20]))

    def test_json_that_is_not_a_bash_call_has_no_opinion(self):
        for raw in ("[]", "null", "5", "1e999999", '"text"', "{}", '{"tool_name": "Read"}', '{"tool_name": "Bash"}',
                    '{"tool_name": "Bash", "tool_input": "rm -rf x"}', '{"tool_name": "Bash", "tool_input": []}',
                    '{"tool_name": "Bash", "tool_input": {"command": 5}}', '{"tool_name": "Bash", "tool_input": {"command": ["rm", "-rf"]}}',
                    '{"tool_name": ["Bash"]}', '{"tool_name": "bash", "tool_input": {"command": "ls"}}'):
            self.assertEqual(self.run_hook(raw), "", raw)

    def test_a_risky_command_with_odd_neighbours_is_still_asked_about(self):
        base = hook_input(RM)
        for key, value in (("permission_mode", ["auto"]), ("permission_mode", {"a": 1}), ("permission_mode", 5), ("permission_mode", None),
                           ("session_id", {"x": 1}), ("cwd", ["a"]), ("tool_use_id", 7), ("hook_event_name", None),
                           ("session_id", "\ud800"), ("cwd", "\x00")):
            call = {**base, key: value}
            out = parsed(self.run_hook(json.dumps(call)))
            self.assertIsNotNone(out, key)
            self.assertIn(kind_of(out), ("deny", "ask"), (key, value))

    def test_the_odd_mode_gets_deny_and_the_known_terminal_modes_get_ask(self):
        for mode, want in (("default", "ask"), ("acceptEdits", "ask"), ("plan", "ask"), ("auto", "deny"), ("bypassPermissions", "deny"),
                           ("dontAsk", "deny"), ("DEFAULT", "deny"), ("default ", "deny"), ("", "deny"), (None, "deny"), (["default"], "deny")):
            call = {**hook_input(RM), "permission_mode": mode}
            self.assertEqual(kind_of(parsed(self.run_hook(json.dumps(call)))), want, repr(mode))

    def test_a_huge_call_is_answered_quickly_and_held_when_it_is_past_the_length_the_rules_read(self):
        big = "echo " + "x" * 5_000_000
        for command in (big, big + "\nrm -rf x"):
            start = time.monotonic()
            out = parsed(self.run_hook(json.dumps(hook_input(command))))
            self.assertLess(time.monotonic() - start, 5)
            self.assertIn(kind_of(out), ("deny", "ask"))

    def test_seeded_noise_around_a_real_call_never_prints_an_allow_or_a_traceback(self):
        rng = random.Random(1614)  # noqa: S311
        real = json.dumps(hook_input(RM))
        for _ in range(300):
            chars = list(real)
            for _ in range(rng.randint(1, 5)):
                i = rng.randrange(len(chars))
                chars[i] = rng.choice(['"', "{", "}", ",", ":", "\\", "\u00e9", "\0", "", "]"])
            out = self.run_hook("".join(chars))
            if out:
                self.assertNotEqual(kind_of(json.loads(out)), "allow")


class CommandLineTest(unittest.TestCase):
    def test_limits_that_are_not_usable_numbers_are_ignored(self):
        for argv, want in ((["--limit"], None), (["--limit", ""], None), (["--limit", "nan"], None), (["--limit", "inf"], None),
                           (["--limit", "-1"], None), (["--limit", "0"], None), (["--limit", "1e999"], None), (["--limit", "abc"], None),
                           (["--limit", "5"], 5.0), (["--limit", "0.5"], 0.5), (["--limit", "5", "--limit", "9"], 5.0)):
            self.assertEqual(gate_hook.parse_limit(argv), want, argv)

    def test_main_prints_one_line_and_returns_0_for_every_kind_of_stdin(self):
        home = temp_home(self)
        for raw in (b"", b"\xff\xfe\x00", b"{", json.dumps(hook_input(RM)).encode(), json.dumps(hook_input("ls")).encode()):
            out = io.StringIO()
            with (mock.patch("sys.stdin", mock.Mock(buffer=io.BytesIO(raw))), redirect_stdout(out)):
                self.assertEqual(gate_hook.main(["--home", str(home), "--limit", "1"]), 0)
            lines = [ln for ln in out.getvalue().splitlines() if ln]
            self.assertLessEqual(len(lines), 1, raw[:10])
            for line in lines:
                self.assertNotEqual(kind_of(json.loads(line)), "allow")


class WaitSettingTest(unittest.TestCase):
    """The hook reads the wait straight from settings.json, which a person may have edited by hand."""

    def setUp(self):
        self.home = temp_home(self)

    def wait_for(self, text: str) -> float:
        (self.home / "settings.json").write_text(text)
        return gate_hook.configured_wait(self.home)

    def test_a_wait_that_is_not_a_usable_number_gives_the_default(self):
        for text in ('{"approvals": {"wait_seconds": "x"}}', '{"approvals": {"wait_seconds": null}}', '{"approvals": {"wait_seconds": []}}',
                     '{"approvals": {"wait_seconds": NaN}}', '{"approvals": {"wait_seconds": Infinity}}',
                     '{"approvals": {"wait_seconds": -Infinity}}', '{"approvals": {"wait_seconds": 1e999}}', '{"approvals": 5}', "[]", "{",
                     '{"approvals": {"wait_seconds": true}}'):
            value = self.wait_for(text)
            self.assertTrue(math.isfinite(value) and 1 <= value <= 1800, (text, value))

    def test_a_wait_far_past_what_settings_allow_is_held_to_it(self):
        self.assertLessEqual(self.wait_for('{"approvals": {"wait_seconds": 99999999}}'), 1800)

    def test_install_does_not_crash_on_a_wait_that_is_not_finite(self):
        (self.home / "settings.json").write_text('{"approvals": {"wait_seconds": Infinity}}')
        target = self.home / "claude-settings.json"
        out: list[str] = []
        self.assertEqual(gi.install(target, self.home, yes=True, out=out.append), 0)
        self.assertTrue(math.isfinite(gi.hook_timeout(self.home)))


class ServerBehaviourTest(unittest.TestCase):
    """A Lunete (or a stranger on its port) that answers badly. `serve(handler)` runs a one-request server."""

    def setUp(self):
        self.home = temp_home(self)
        self.token = gate.ensure_token(self.home)

    def serve(self, respond, port_text=None):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(h):
                raw = h.rfile.read(int(h.headers["Content-Length"]))
                try:
                    respond(h, raw)
                except OSError:
                    pass

            def do_GET(h):
                h.send_response(401)
                h.send_header("Content-Length", "0")
                h.end_headers()

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        (self.home / "server.json").write_text(json.dumps({"port": port if port_text is None else port_text}))
        return srv

    def signed(self, h, payload: bytes, status=200, key=None, extra=None):
        mac = gate.sign_reply(key or self.token, h.headers.get(gate_hook.KEY_HEADER, ""), payload)
        h.send_response(status)
        h.send_header("Content-Length", str(len(payload)))
        h.send_header(gate_hook.REPLY_HEADER, mac)
        for k, v in (extra or {}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(payload)

    def ask(self, mode="auto", limit=None) -> dict:
        out = gate_hook.run(json.dumps(hook_input(RM, mode)), lambda: self.home, limit=limit)
        return json.loads(out)

    def refuses(self, mode="auto", limit=None):
        out = self.ask(mode, limit)
        self.assertEqual(kind_of(out), "deny", out)
        return out

    def test_a_real_signed_allow_is_the_only_allow(self):
        self.serve(lambda h, raw: self.signed(h, json.dumps({"decision": "allow", "reason": "A person allowed this."}).encode()))
        self.assertEqual(kind_of(self.ask()), "allow")

    def test_signed_answers_of_the_wrong_shape_are_not_an_allow(self):
        for payload in ({"decision": ["allow"], "reason": "x"}, {"decision": {"a": 1}, "reason": "x"}, {"decision": None, "reason": "x"},
                        {"decision": "ALLOW", "reason": "x"}, {"decision": "allow"}, {"decision": "allow", "reason": 5},
                        {"decision": "allow", "reason": None}, {"decision": "maybe", "reason": "x"}, [], "allow", 5, None,
                        {"reason": "x"}, {"decision": True, "reason": "x"}, {}):
            self.serve(lambda h, raw, p=payload: self.signed(h, json.dumps(p).encode()))
            self.refuses()

    def test_signed_bytes_that_are_not_json_are_not_an_allow(self):
        for payload in (b"", b"allow", b"\xff\xfe", b"{", b'{"decision": "allow", "reason": "x"', b"\x00"):
            self.serve(lambda h, raw, p=payload: self.signed(h, p))
            self.refuses()

    def test_an_answer_with_no_signature_or_a_wrong_one_is_not_believed(self):
        good = json.dumps({"decision": "allow", "reason": "A person allowed this."}).encode()

        def bare(h, raw):
            h.send_response(200)
            h.send_header("Content-Length", str(len(good)))
            h.end_headers()
            h.wfile.write(good)
        for respond in (bare, lambda h, raw: self.signed(h, good, key="y" * 43),
                        lambda h, raw: self.signed(h, good, extra={"X-Other": "1"}) if False else self.signed(h, good + b" ", key="y" * 43)):
            self.serve(respond)
            self.refuses()

    def test_a_signed_answer_with_another_status_is_not_an_allow(self):
        good = json.dumps({"decision": "allow", "reason": "A person allowed this."}).encode()
        for status in (201, 202, 204, 400, 404, 500, 503):
            self.serve(lambda h, raw, s=status: self.signed(h, good, status=s))
            self.refuses()

    def test_a_redirect_is_not_followed_and_not_believed(self):
        def go(h, raw):
            h.send_response(307)
            h.send_header("Location", "http://127.0.0.1:1/api/gate")
            h.send_header("Content-Length", "0")
            h.end_headers()
        self.serve(go)
        self.refuses()

    def test_a_body_longer_than_the_hook_reads_is_not_believed(self):
        big = json.dumps({"decision": "allow", "reason": "A person allowed this. " + "x" * 100_000}).encode()
        self.serve(lambda h, raw: self.signed(h, big))
        self.refuses()

    def test_a_connection_that_closes_early_or_lies_about_its_length(self):
        def close_early(h, raw):
            h.connection.close()

        def short(h, raw):
            h.send_response(200)
            h.send_header("Content-Length", "500")
            h.end_headers()
            h.wfile.write(b'{"decision": "allow"')
            h.connection.close()
        for respond in (close_early, short):
            self.serve(respond)
            self.refuses()

    def test_a_server_that_answers_too_slowly_is_cut_off_at_the_limit(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.serve(lambda h, raw: release.wait(10))
        start = time.monotonic()
        self.refuses(limit=0.5)
        self.assertLess(time.monotonic() - start, 3)

    def test_a_server_that_sends_the_answer_slowly_byte_by_byte_is_cut_off_at_the_limit(self):
        """A read timeout is per read, so a trickle that stays under it must not hold the hook for ever."""
        release = threading.Event()
        self.addCleanup(release.set)

        def trickle(h, raw):
            h.send_response(200)
            h.send_header("Content-Length", "100000")
            h.end_headers()
            for _ in range(100):
                if release.wait(0.2):
                    return
                h.wfile.write(b" ")
                h.wfile.flush()
        self.serve(trickle)
        start = time.monotonic()
        out = self.refuses(limit=1)
        self.assertLess(time.monotonic() - start, 6, "the hook outlived its own limit")
        self.assertIn("in time", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_ports_that_are_not_ports_give_the_fallback(self):
        for port in (0, -1, 65536, 99999, 80.5, True, "80", "x", None, [], {"a": 1}, 10 ** 30):
            (self.home / "server.json").write_text(json.dumps({"port": port}))
            out = json.loads(gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home))
            self.assertEqual(kind_of(out), "deny", port)

    def test_a_port_where_nothing_listens(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        (self.home / "server.json").write_text(json.dumps({"port": free}))
        self.assertEqual(kind_of(self.ask("auto")), "deny")
        self.assertEqual(kind_of(self.ask("default")), "ask")

    def test_the_key_file_missing_empty_short_or_binary(self):
        self.serve(lambda h, raw: self.signed(h, b'{"decision": "allow", "reason": "x"}'))
        path = gate.token_path(self.home)
        for content in (None, b"", b"   \n", b"short", b"\xff\xfe\xfd" * 20):
            if content is None:
                path.unlink()
            else:
                path.write_bytes(content)
            self.assertEqual(kind_of(self.ask("auto")), "deny", content)

    def test_the_answer_text_reaches_claude_as_one_json_line(self):
        reason = "A person denied this in Lunete: no \u00e9\n\"quoted\" \\ \u2028"
        self.serve(lambda h, raw: self.signed(h, json.dumps({"decision": "deny", "reason": reason}).encode()))
        out = gate_hook.run(json.dumps(hook_input(RM, "auto")), lambda: self.home)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"], reason)


if __name__ == "__main__":
    unittest.main()
