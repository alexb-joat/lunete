# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt on the sources area: log files that are odd, lines that are odd, prices that are odd.

Temporary folders only, no network. Each test says what a user would see if it failed.
"""

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lunete.sources import (
    ClaudeCodeWatcher,
    CommandWatcher,
    Tail,
    TrioditisWatcher,
    load_prices,
    price_call,
)


class TailOddFilesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "log"

    def test_a_json_line_with_a_unicode_line_separator_stays_one_line(self):
        # U+2028, U+0085 and U+2029 are legal raw inside JSON strings (JSON.stringify leaves them); str.splitlines()
        # would cut the line in two and the event would be lost.
        self.path.write_bytes(b"")
        t = Tail(self.path)
        text = "a b\u0085c d\x0be"  # \x0b is escaped by real JSON, the rest are not
        line = json.dumps({"x": text}, ensure_ascii=False).replace("\\u000b", "")
        with self.path.open("ab") as f:
            f.write(line.encode() + b"\n")
        self.assertEqual(t.lines(), [line])

    def test_a_carriage_return_line_ending_is_trimmed(self):
        self.path.write_bytes(b"")
        t = Tail(self.path)
        with self.path.open("ab") as f:
            f.write(b"one\r\ntwo\r\n")
        self.assertEqual(t.lines(), ["one", "two"])

    def test_a_file_that_vanishes_between_the_check_and_the_read_gives_nothing(self):
        self.path.write_bytes(b"x\n")
        t = Tail(self.path)
        self.path.write_bytes(b"x\ny\n")
        real = Path.stat

        def gone(self_, *a, **k):
            if self_ == t.path:
                raise FileNotFoundError(2, "gone")
            return real(self_, *a, **k)

        with mock.patch.object(Path, "stat", gone):
            self.assertEqual(t.lines(), [])  # not an exception: a poll must not lose the other sources' events

    def test_a_file_that_cannot_be_opened_gives_nothing(self):
        self.path.write_bytes(b"x\n")
        t = Tail(self.path)
        self.path.write_bytes(b"x\ny\n")
        with mock.patch.object(Path, "open", side_effect=PermissionError(13, "denied")):
            self.assertEqual(t.lines(), [])
        self.assertEqual(t.lines(), ["y"])  # and it picks up once the file can be read again

    def test_a_folder_where_the_log_should_be_is_not_an_error(self):
        self.path.mkdir()
        t = Tail(self.path)
        self.assertEqual(t.lines(), [])

    def test_a_start_race_on_stat_does_not_stop_the_watcher_being_made(self):
        self.path.write_bytes(b"x\n")
        with mock.patch.object(Path, "stat", side_effect=FileNotFoundError(2, "gone")):
            t = Tail(self.path)
        self.assertEqual(t.offset, 0)

    def test_truncation_then_regrowth_reads_the_new_text_once(self):
        self.path.write_bytes(b"aaaa\nbbbb\n")
        t = Tail(self.path)
        self.path.write_bytes(b"c\n")
        self.assertEqual(t.lines(), ["c"])
        self.assertEqual(t.lines(), [])

    def test_a_half_written_last_line_waits_and_invalid_utf8_is_replaced(self):
        self.path.write_bytes(b"")
        t = Tail(self.path)
        with self.path.open("ab") as f:
            f.write(b"ok\nhalf")
        self.assertEqual(t.lines(), ["ok"])
        with self.path.open("ab") as f:
            f.write(b"\xff done\n")
        self.assertEqual(t.lines(), ["half� done"])


class OddLinesTest(unittest.TestCase):
    """Valid JSON of the wrong shape: one such line must not take the lines after it with it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.d = Path(self.dir.name)

    def test_trioditis_log_lines_of_the_wrong_shape_are_skipped_not_fatal(self):
        log = self.d / "d.jsonl"
        log.write_text("")
        w = TrioditisWatcher(log, {"m": {"input": 1, "output": 2}})
        good = json.dumps({"route": "r", "model": "m", "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        odd = [
            {"usage": [1, 2]}, {"usage": "x"}, {"model": ["m"]}, {"failed_attempts": 5}, {"failed_attempts": "ab"},
            {"sensitive": 7}, {"reasons": 3}, {"model": {"a": 1}, "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
            {"client": ["x"]}, {"error": ["rate_limited"]}, {"failed_attempts": [None, 3, {"retry_after": True}]},
        ]
        with log.open("a") as f:
            for o in odd:
                f.write(json.dumps(o) + "\n")
            f.write(good + "\n")
        events = w.poll()
        self.assertTrue(events, "the good line after the odd ones was lost")
        self.assertEqual(events[-1]["tokens_in"], 10)
        self.assertEqual(events[-1]["cost"], 0.00002)  # 10*1 + 5*2 = 20 per million

    def test_claude_code_lines_of_the_wrong_shape_do_not_cost_the_batch(self):
        proj = self.d / "proj"
        proj.mkdir()
        home = self.d / "home"
        w = ClaudeCodeWatcher(proj, home)
        folder = w.dir
        folder.mkdir(parents=True)
        f = folder / "s1.jsonl"
        f.write_text("")
        w = ClaudeCodeWatcher(proj, home)
        odd = [
            {"type": "assistant", "message": "oops"},
            {"type": "assistant", "message": ["a"]},
            {"type": "assistant", "message": {"id": ["x"], "model": "m", "usage": {}}},
            {"type": "assistant", "message": {"id": "a1", "model": "m", "usage": [1]}},
            {"type": "assistant", "message": {"id": "a2", "model": "m", "usage": {"input_tokens": 1, "cache_read_input_tokens": "9"}}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": ["z"], "input": {"command": "ls"}}]}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "b1", "input": ["ls"]}]}},
            {"type": "assistant", "message": {"content": "just text"}},
            {"type": "assistant", "cwd": ["x"], "message": {"content": [
                {"type": "tool_use", "name": "Bash", "id": "b2", "input": {"command": "ls", "description": ["d"]}}]}},
        ]
        good = {"type": "assistant", "message": {"id": "ok1", "model": "claude-x", "usage": {"input_tokens": 3, "output_tokens": 4}}}
        with f.open("a") as fh:
            for o in odd:
                fh.write(json.dumps(o) + "\n")
            fh.write(json.dumps(good) + "\n")
        events = w.poll()
        calls = [e for e in events if e["type"] == "ai_call" and e["model"] == "claude-x"]
        self.assertEqual(len(calls), 1, "the good turn after the odd lines was lost")

    def test_one_unreadable_transcript_does_not_cost_the_others_their_events(self):
        proj = self.d / "proj"
        proj.mkdir()
        home = self.d / "home"
        w = ClaudeCodeWatcher(proj, home)
        w.dir.mkdir(parents=True)
        a, b = w.dir / "a.jsonl", w.dir / "b.jsonl"
        a.write_text("")
        b.write_text("")
        w = ClaudeCodeWatcher(proj, home)
        turn = {"type": "assistant", "message": {"id": "m1", "model": "claude-x", "usage": {"input_tokens": 1, "output_tokens": 1}}}
        a.write_text(json.dumps(turn) + "\n")
        b.write_text(json.dumps(turn | {"message": turn["message"] | {"id": "m2"}}) + "\n")
        real_open = Path.open

        def deny(self_, *args, **kw):
            if self_.name == "b.jsonl":
                raise PermissionError(13, "denied")
            return real_open(self_, *args, **kw)

        with mock.patch.object(Path, "open", deny):
            events = w.poll()
        self.assertEqual([e["model"] for e in events], ["claude-x"])  # a's turn arrives although b can't be read

    def test_command_lines_with_unicode_separators_stay_whole(self):
        log = self.d / "commands.log"
        log.write_text("")
        root = self.d / "p"
        root.mkdir()
        w = CommandWatcher(root.resolve(), log)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"1\t{root.resolve()}\techo a b\n")
        [ev] = w.poll()
        self.assertEqual(ev["cmd"], "echo a\u27e8U+2028\u27e9b")  # one command, and the separator shows as its code


class SeededFuzzTest(unittest.TestCase):
    """Random JSON in every field the watchers read (fixed seed): no exception, and every event can be sent as JSON."""

    @staticmethod
    def junk(rnd, depth=0):
        pick = rnd.randrange(9 if depth < 2 else 7)
        if pick == 7:
            return [SeededFuzzTest.junk(rnd, depth + 1)]
        if pick == 8:
            return {k: SeededFuzzTest.junk(rnd, depth + 1) for k in ("id", "model", "usage")[: rnd.randrange(4)]}
        return [None, True, rnd.randrange(-5, 10**9), rnd.random() * 1e3, "", "abc\u2028"[: rnd.randrange(1, 6)], {"a": 1}][pick]

    def test_trioditis_and_claude_code_lines(self):
        import random
        rnd = random.Random(20261207)  # noqa: S311 - a fixed seed for a repeatable test
        d = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, d, True)
        log = d / "d.jsonl"
        log.write_text("")
        tw = TrioditisWatcher(log, {"m": {"input": 1, "output": 2, "long_context": {"threshold": 5, "input": 2}}})
        proj = d / "p"
        proj.mkdir()
        cw = ClaudeCodeWatcher(proj, d / "h")
        cw.dir.mkdir(parents=True)
        tr = cw.dir / "s.jsonl"
        tr.write_text("")
        cw = ClaudeCodeWatcher(proj, d / "h")
        tkeys = ["route", "model", "usage", "local", "status", "latency_ms", "failed_attempts", "reasons", "sensitive", "client", "error"]
        lines_t, lines_c = [], []
        for i in range(400):
            lines_t.append(json.dumps({k: (self.junk(rnd) if rnd.random() < 0.6 else {"model": "m"}.get(k)) for k in tkeys}
                                      | ({"model": "m", "usage": {"prompt_tokens": rnd.randrange(10), "completion_tokens": 3}} if i % 3 == 0 else {})))
            block = {"type": rnd.choice(["tool_use", "text"]),
                     "name": "Bash", "id": self.junk(rnd) if rnd.random() < 0.5 else f"b{i}", "input": self.junk(rnd)}
            msg = {"id": self.junk(rnd) if rnd.random() < 0.5 else f"m{i}", "model": self.junk(rnd) if rnd.random() < 0.3 else "claude-x",
                   "usage": self.junk(rnd), "content": [block, self.junk(rnd)] if rnd.random() < 0.8 else self.junk(rnd)}
            lines_c.append(json.dumps({"type": "assistant", "cwd": self.junk(rnd), "message": msg if rnd.random() < 0.9 else self.junk(rnd)}))
        with log.open("a") as f:
            f.write("\n".join(lines_t) + "\n")
        with tr.open("a") as f:
            f.write("\n".join(lines_c) + "\n")
        for events in (tw.poll(), cw.poll()):
            self.assertTrue(events)
            for ev in events:
                json.dumps(ev, allow_nan=False).encode("utf-8")


class PricesTest(unittest.TestCase):
    def test_a_prices_file_that_is_not_an_object_reads_as_no_prices(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "prices.json"
            for text in ("[]", "null", "3", '"x"', "[1, 2]", "{"):
                p.write_text(text)
                self.assertEqual(load_prices(p), {}, text)

    def test_a_cost_is_a_finite_number_or_nothing(self):
        for rate in (float("nan"), float("inf"), "nan", "inf", "1e999"):
            cost = price_call({"input": rate, "output": 1}, 10, 10)
            self.assertTrue(cost is None or math.isfinite(cost), f"{rate!r} gave {cost!r}")

    def test_the_cost_of_a_normal_call(self):
        self.assertEqual(price_call({"input": 3, "output": 15}, 1_000_000, 1_000_000), 18.0)


if __name__ == "__main__":
    unittest.main()
