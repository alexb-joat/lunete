# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""States the Dashboard got wrong: copied transcripts, several workflows on main, a pull request from a fork's own main,
a usage-limit stop from a window that is over, a page that answers a byte at a time, and a paste no program reads."""

import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from lunete import terminal
from lunete.board import AgentTools
from lunete.nodes import real_http_get
from lunete.sources import ClaudeCodeWatcher, claude_code_project_dir
from tests import test_board_outside as outside
from tests.test_board_tools import T0, Transcript
from tests.test_questions import ask, write


class CopiedTranscript(unittest.TestCase):
    """A resumed or forked session's transcript starts with a copy of the earlier lines, same ids and same times."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tools = AgentTools(lambda: sorted(self.tmp.glob("*.jsonl")), clock=lambda: T0)

    def row(self):
        return self.tools.rows(T0)[0]

    def test_one_failed_call_copied_twice_is_not_three_failures(self):
        a = Transcript(self.tmp / "a.jsonl")
        a.call("mcp__docs__find", T0 - 600, took=1)
        a.call("mcp__docs__find", T0 - 500, took=1, error=True)
        for name in ("b", "c"):
            shutil.copy(self.tmp / "a.jsonl", self.tmp / f"{name}.jsonl")
        row = self.row()
        self.assertEqual((row["state"], row["reason"]), ("slow", "its last call failed"))
        self.assertEqual([n["value"] for n in row["numbers"][:2]], [2, 1])

    def test_a_copy_made_before_the_answer_does_not_wait_for_it(self):
        a = Transcript(self.tmp / "a.jsonl")
        tid = a.call("mcp__docs__find", T0 - 600)
        shutil.copy(self.tmp / "a.jsonl", self.tmp / "b.jsonl")
        a.result(tid, T0 - 599)
        row = self.row()
        self.assertEqual((row["state"], row["reason"]), ("ok", ""))

    def test_a_copy_that_comes_later_changes_nothing(self):
        a = Transcript(self.tmp / "a.jsonl")
        a.call("mcp__docs__find", T0 - 600, took=1, error=True)
        self.row()
        shutil.copy(self.tmp / "a.jsonl", self.tmp / "b.jsonl")
        self.assertEqual(self.row()["numbers"][0]["value"], 1)

    def test_a_call_id_that_repeats_is_a_new_call_each_time(self):
        # a gateway that numbers its calls from zero: one good call, then three failures, all "call_0"
        a = Transcript(self.tmp / "a.jsonl")
        for ago, failed in ((600, False), (500, True), (400, True), (300, True)):
            a.call("mcp__docs__find", T0 - ago, took=1, error=failed, tool_id="call_0")
        shutil.copy(self.tmp / "a.jsonl", self.tmp / "b.jsonl")
        row = self.row()
        self.assertEqual((row["state"], row["reason"]), ("down", "its last 3 calls failed"))
        self.assertEqual([n["value"] for n in row["numbers"][:2]], [4, 3])

    def test_a_later_call_with_the_same_id_in_a_session_read_first_hides_nothing(self):
        Transcript(self.tmp / "a.jsonl").call("Read", T0 - 60, took=1, tool_id="call_0")
        b = Transcript(self.tmp / "b.jsonl")
        for ago in (500, 400, 300):
            b.call("mcp__docs__find", T0 - ago, took=1, error=True, tool_id="call_0")
        self.assertEqual([(r["id"], r["state"]) for r in self.tools.rows(T0)], [("claude-code", "ok"), ("mcp:docs", "down")])


class Ci(unittest.TestCase):
    setUp, outside = outside.OutsideTest.setUp, outside.OutsideTest.outside

    def ci(self, *runs):
        self.repos, self.gh = [str(self.tmp)], outside.FakeGh(list(runs))
        return self.outside().rows(outside.T0)[0]

    def test_a_failed_workflow_is_not_hidden_by_another_that_passed_later(self):
        row = self.ci(outside.run(workflow="Docs", created=outside.T0 - 100, took=20),
                      outside.run(workflow="Tests", conclusion="failure", created=outside.T0 - 110, took=60))
        self.assertEqual((row["state"], row["reason"]), ("down", "the last run on main failed (Tests)"))

    def test_a_workflow_that_failed_and_then_passed_is_ok(self):
        row = self.ci(outside.run(workflow="Tests", created=outside.T0 - 100, took=20),
                      outside.run(workflow="Tests", conclusion="failure", created=outside.T0 - 900))
        self.assertEqual(row["state"], "ok")

    def test_a_pull_request_from_a_forks_main_is_not_a_run_on_main(self):
        for event in ("pull_request", "pull_request_target"):
            row = self.ci({**outside.run(conclusion="failure", created=outside.T0 - 100, took=20), "event": event},
                          outside.run(created=outside.T0 - 900))
            self.assertEqual((row["state"], row["reason"]), ("ok", ""), event)


class PlanStop(unittest.TestCase):
    setUp, outside = outside.OutsideTest.setUp, outside.OutsideTest.outside

    def plan(self, at, started):
        self.windows = {"available": True, "session": {"active": True, "turns": 4, "started_at": started, "resets_at": started + 5 * 3600},
                        "week": {"active": True, "turns": 90}}
        self.stalls = [{"kind": "usage_limit_reached", "resets": "3pm", "at": at}]
        return next(r for r in self.outside().rows(outside.T0) if r["id"] == "claude-plan")

    def test_a_stop_from_a_window_that_is_over_does_not_keep_the_plan_down(self):
        self.assertEqual(self.plan(outside.T0 - 9 * 3600, outside.T0 - 3600)["state"], "ok")

    def test_a_stop_in_the_open_window_still_does(self):
        self.assertEqual(self.plan(outside.T0 - 600, outside.T0 - 3600)["state"], "down")


class DrippingPage(unittest.TestCase):
    def drip(self, head: bytes) -> tuple[object, float]:
        srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(srv.close)

        def serve():
            c, _ = srv.accept()
            with c:
                try:
                    c.recv(4096)
                    c.sendall(head)
                    for _ in range(25):
                        c.sendall(b"x")
                        time.sleep(0.2)
                except OSError:
                    pass
        threading.Thread(target=serve, daemon=True).start()
        t = time.monotonic()
        got = real_http_get(f"http://127.0.0.1:{srv.getsockname()[1]}/health", 0.5)
        return got, time.monotonic() - t

    def test_a_body_or_a_head_sent_a_byte_at_a_time_counts_as_no_answer(self):
        for head in (b"HTTP/1.1 200 OK\r\n\r\n", b"HTTP/1.1 200 OK\r\nX-Slow: "):
            got, took = self.drip(head)
            self.assertIsNone(got)
            self.assertLess(took, 2)


@unittest.skipIf(terminal.pty is None or os.name == "nt", "pty shells are POSIX")
class UnreadPaste(unittest.TestCase):
    def test_closing_the_tab_ends_a_shell_whose_program_never_read_the_paste(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        t = terminal.Terminal(tempfile.gettempdir(), None)
        plan = terminal.Plan(["/bin/sh", "-c", "stty raw -echo; echo ready; exec sleep 20"], None, "", False, None)
        ws = terminal.WebSocket(theirs.makefile("rb"), theirs.makefile("wb"), theirs)
        bridge = threading.Thread(target=t._bridge, args=(ws, (80, 24), plan), daemon=True)
        bridge.start()
        ours.settimeout(10)
        seen = b""
        while b"ready" not in seen:
            seen += ours.recv(4096)
        frame = lambda op, data: bytes([0x80 | op, 0xFF]) + struct.pack("!Q", len(data)) + b"\0" * 4 + data  # noqa: E731
        ours.sendall(frame(terminal.OP_BIN, b"y" * 200_000))
        ours.sendall(frame(terminal.OP_CLOSE, b""))
        bridge.join(8)
        self.assertFalse(bridge.is_alive())

    def test_a_long_paste_reaches_a_program_that_reads_it_slowly(self):
        shell = terminal.PosixShell(["/bin/sh", "-c", "stty raw -echo; echo ready; sleep 0.3; head -c 200000 | cksum; echo done"],
                                    tempfile.gettempdir(), dict(os.environ), (80, 24))
        self.addCleanup(shell.close)
        self.addCleanup(shell.stop)
        seen = b""
        while b"ready" not in seen:
            seen += shell.read()
        data = bytes(33 + i % 90 for i in range(200_000))
        writer = threading.Thread(target=shell.write, args=(data,), daemon=True)
        writer.start()
        while b"done" not in seen:
            seen += shell.read()
        want = subprocess.run(["cksum"], input=data, capture_output=True, check=True).stdout.split()[0]
        self.assertIn(want, seen)


class LeftQuestion(unittest.TestCase):
    """Transcripts alone can't tell a question that was left from one that still waits in another window, so every
    question without an answer stays on the list: a row too many is better than a hidden wait."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.dir = claude_code_project_dir(self.root, self.tmp / "claude")

    @staticmethod
    def said(mid, **more):
        return {"type": "assistant", "message": {"id": mid, "model": "claude-opus-5-6", "content": [{"type": "text", "text": "x"}]}, **more}

    def asked(self, tid="t1", mid="m1"):
        q = ask(tid)
        q["message"]["id"] = mid
        return q

    def waiting(self):
        return [q["session"] for q in ClaudeCodeWatcher(self.root, self.tmp / "claude").waiting_questions()]

    def test_a_session_that_went_on_in_a_second_window_still_waits_in_the_first(self):
        # the same lines as a session killed at the question and resumed: the two can't be told apart
        prompt = {"type": "user", "message": {"content": "never mind, go on"}}
        write(self.dir / "s1.jsonl", self.asked(), prompt, self.said("m2"))
        self.assertEqual(self.waiting(), ["s1"])

    def test_an_answer_ends_the_wait(self):
        answer = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "A"}]}}
        write(self.dir / "s1.jsonl", self.asked(), answer, self.said("m2"))
        self.assertEqual(self.waiting(), [])

    def test_the_same_turn_or_a_subagents_does_not(self):
        write(self.dir / "s1.jsonl", self.asked(), self.said("m1"), self.said("m9", isSidechain=True))
        self.assertEqual(self.waiting(), ["s1"])

    def test_a_forked_session_and_the_one_it_came_from_are_both_listed(self):
        # whichever file was touched last: a notice can touch the waiting one after the fork was made
        q = self.asked()
        for older in ("s1", "s2"):
            with self.subTest(older=older):
                write(self.dir / "s1.jsonl", q)
                write(self.dir / "s2.jsonl", q)
                os.utime(self.dir / f"{older}.jsonl", (time.time() - 60,) * 2)
                self.assertEqual(sorted(self.waiting()), ["s1", "s2"])

    def test_two_questions_with_the_same_call_id_are_two_waits(self):
        # a gateway that numbers its calls from zero gives every session a "call_0"
        for name, text in (("s1", "First?"), ("s2", "Second?")):
            q = self.asked("call_0")
            q["message"]["content"][-1]["input"]["questions"][0]["question"] = text
            write(self.dir / f"{name}.jsonl", q)
        self.assertEqual(sorted(self.waiting()), ["s1", "s2"])


if __name__ == "__main__":
    unittest.main()
