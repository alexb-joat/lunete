# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, stop readers: `stopped_turn`, `moved_on_since`, `waiting_stalls`, `waiting_permissions` and the stall
alert at their edges. Plan: the "Round plan" of the 16 Dec 2026 hunt."""

import json
import os
import random
import tempfile
import time
import unittest
from pathlib import Path

from lunete import permission_prompts as pp
from lunete import team as T
from lunete.alerts import Alerter
from lunete.sources import QUESTION_MAX_AGE_S, ClaudeCodeWatcher, claude_code_project_dir, moved_on_since, stopped_turn
from tests.test_permission_prompts import event, iso, turn
from tests.test_stalls import bookkeeping_lines, stop_line

T0 = 1_800_000_000.0


def user(at: float) -> str:
    return turn("user", at)


def stop_at(at: float, uid: str = "u1", session: str = "s1", text: str = "You've hit your limit · resets 9pm", **kw) -> str:
    return stop_line(uid, text, session=session, when=iso(at), **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.claude_home = Path(tempfile.mkdtemp())
        self.dir = claude_code_project_dir(self.root, self.claude_home)
        self.dir.mkdir(parents=True)
        self.home = Path(tempfile.mkdtemp())

    def transcript(self, name: str, *lines: str) -> Path:
        p = self.dir / f"{name}.jsonl"
        p.write_text("".join(lines))
        return p

    def watcher(self) -> ClaudeCodeWatcher:
        w = ClaudeCodeWatcher(self.root, self.claude_home)
        w.prompts_file = self.home / pp.FILE
        return w


class StoppedTurn(Base):
    def test_a_stop_then_bookkeeping_is_a_stop_and_a_user_line_clears_it(self):
        p = self.transcript("s1", user(T0), stop_at(T0 + 1), *bookkeeping_lines())
        self.assertEqual(stopped_turn(p)["kind"], "usage_limit_reached")
        p.write_text(p.read_text() + user(T0 + 2))
        self.assertIsNone(stopped_turn(p))

    def test_two_stops_in_a_row_are_the_latest_one(self):
        p = self.transcript("s1", stop_at(T0, "u1"), stop_at(T0 + 60, "u2", api_error="connection_failed"))
        s = stopped_turn(p)
        self.assertEqual((s["kind"], s["at"]), ("connection_failed", T0 + 60))

    def test_lines_of_the_wrong_shape_around_a_stop_change_nothing(self):
        junk = ["[]\n", "null\n", '"assistant"\n', "5\n", "{not json\n", '{"type": ["assistant"]}\n', '{"type": "assistant"}\n',
                '{"type": "assistant", "isApiErrorMessage": "yes", "message": []}\n', "\n", "\x00\x00\n"]
        p = self.transcript("s1", *junk, stop_at(T0), *junk[:5])
        self.assertIsNotNone(stopped_turn(p))

    def test_a_stop_line_cut_in_half_at_the_end_is_not_a_stop_and_not_an_error(self):
        full = stop_at(T0)
        p = self.transcript("s1", user(T0 - 5))
        p.write_text(p.read_text() + full[: len(full) // 2])
        self.assertIsNone(stopped_turn(p))

    def test_a_missing_or_directory_transcript_is_none(self):
        self.assertIsNone(stopped_turn(self.dir / "nope.jsonl"))
        d = self.dir / "dir.jsonl"
        d.mkdir()
        self.assertIsNone(stopped_turn(d))

    def test_odd_timestamps_give_no_time_and_no_error(self):
        for when in ("", "yesterday", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z", "2026-13-45T00:00:00Z", "2026-12-14", 5, None,
                     "2026-12-14T20:00:00.000+99:00", "\u0663"):
            with self.subTest(when=when):
                line = json.loads(stop_at(T0))
                line["timestamp"] = when
                p = self.transcript("s1", json.dumps(line) + "\n")
                s = stopped_turn(p)
                self.assertIsNotNone(s)
                self.assertTrue(s["at"] is None or isinstance(s["at"], float))

    def test_a_stop_far_up_a_long_file_is_found_and_a_line_nested_beyond_the_parser_is_skipped(self):
        deep = "[" * 30_000 + "\n"
        p = self.transcript("s1", stop_at(T0), deep, *bookkeeping_lines())
        self.assertIsNotNone(stopped_turn(p))


class MovedOn(Base):
    def test_a_line_at_exactly_the_stop_time_has_not_moved_on_and_a_later_one_has(self):
        p = self.transcript("s1", user(T0))
        self.assertFalse(moved_on_since(p, T0))
        self.assertTrue(moved_on_since(p, T0 - 0.001))
        self.assertFalse(moved_on_since(p, T0 + 0.001))

    def test_the_hook_time_is_after_the_prompt_line_and_before_the_answer(self):
        # the prompt's tool call is written at T0, the hook fires about six seconds later, the answer lands at T0 + 20
        p = self.transcript("s1", turn("assistant", T0))
        self.assertFalse(moved_on_since(p, T0 + 6))
        p.write_text(p.read_text() + turn("user", T0 + 20))
        self.assertTrue(moved_on_since(p, T0 + 6))

    def test_timestamps_without_a_zone_or_in_other_zones_compare_as_real_times(self):
        for stamp, at, expect in ((iso(T0).replace("Z", "+00:00"), T0 - 1, True), ("2026-12-14T20:00:00.000+02:00", 0, True)):
            with self.subTest(stamp=stamp):
                p = self.transcript("s1", json.dumps({"type": "user", "timestamp": stamp, "message": {}}) + "\n")
                self.assertEqual(moved_on_since(p, at), expect)

    def test_a_last_turn_line_with_no_readable_time_falls_back_to_an_earlier_one_without_error(self):
        line = json.dumps({"type": "user", "message": {"content": "x"}}) + "\n"
        p = self.transcript("s1", user(T0), line)
        self.assertFalse(moved_on_since(p, T0))
        self.assertTrue(moved_on_since(p, T0 - 1))

    def test_a_file_replaced_by_an_empty_one_or_gone_has_not_got_anyone_waiting(self):
        p = self.transcript("s1", user(T0))
        p.write_text("")
        self.assertFalse(moved_on_since(p, T0))  # nothing newer: a truncated file is still "waiting"
        p.unlink()
        self.assertTrue(moved_on_since(p, T0))


class Waiting(Base):
    def test_a_transcript_a_day_old_is_left_and_one_a_second_younger_is_waiting(self):
        now = time.time()
        p = self.transcript("s1", stop_at(now - 100))
        os.utime(p, (now - QUESTION_MAX_AGE_S, now - QUESTION_MAX_AGE_S))
        self.assertEqual(len(self.watcher().waiting_stalls(now=now)), 1)  # exactly a day: still listed
        self.assertEqual(self.watcher().waiting_stalls(now=now + 1), [])
        os.utime(p, (now - QUESTION_MAX_AGE_S + 1, now - QUESTION_MAX_AGE_S + 1))
        self.assertEqual(len(self.watcher().waiting_stalls(now=now + 1)), 1)

    def test_a_prompt_a_day_old_is_left(self):
        now = time.time()
        p = self.transcript("s1", turn("assistant", now - QUESTION_MAX_AGE_S - 10))
        pp.record(self.home, event(p), now=now - QUESTION_MAX_AGE_S)
        self.assertEqual(len(self.watcher().waiting_permissions(now=now)), 1)
        self.assertEqual(self.watcher().waiting_permissions(now=now + 1), [])

    # Open (low): the id of a stop with no readable time is built from the file's modified time, which the bookkeeping
    # lines Claude Code writes after a stop move. Real stop lines carry a time, so this needs a damaged line.
    @unittest.expectedFailure
    def test_a_stop_without_a_timestamp_keeps_the_same_team_id_while_nothing_moves(self):
        line = json.loads(stop_at(T0))
        del line["timestamp"]
        p = self.transcript("s1", json.dumps(line) + "\n")
        now = time.time()
        w = self.watcher()
        first = w.waiting_stalls(now=now)[0]
        with p.open("a") as f:
            f.writelines(bookkeeping_lines())  # only bookkeeping: the session did not move on
        os.utime(p, (now + 50, now + 50))
        second = w.waiting_stalls(now=now + 60)[0]
        self.assertEqual(T.stop_id(first["session"], first["at"]), T.stop_id(second["session"], second["at"]),
                         "the stop's id moves with the file's modified time")

    def test_two_sessions_stopping_in_the_same_second_are_two_stops(self):
        now = time.time()
        self.transcript("s1", stop_at(now - 30, "u1", session="s1"))
        self.transcript("s2", stop_at(now - 30, "u2", session="s2"))
        got = self.watcher().waiting_stalls(now=now)
        self.assertEqual(len({T.stop_id(s["session"], s["at"]) for s in got}), 2)

    def test_a_stop_with_a_prompt_for_the_same_session_is_two_stops_with_two_ids(self):
        now = time.time()
        p = self.transcript("s1", turn("assistant", now - 300), stop_at(now - 100))
        pp.record(self.home, event(p, session="s1"), now=now - 290)
        w = self.watcher()
        ids = {T.stop_id(s["session"], s["at"]) for s in w.waiting_stalls(now=now) + w.waiting_permissions(now=now)}
        self.assertEqual(len(ids), len(w.waiting_stalls(now=now)) + len(w.waiting_permissions(now=now)))

    # A transcript can hold a copy of another one's stop line, same uuid (seen twice in real worktree transcripts on
    # 25 Nov 2026). Alex, 17 Dec 2026: list that stop once, under the transcript touched last.
    def test_a_resumed_copy_of_a_stopped_session_is_not_a_second_stop(self):
        now = time.time()
        line = stop_at(now - 700, "u1", session="s1")
        old = self.transcript("s1", user(now - 800), line)
        new = self.transcript("s1-resumed", user(now - 800), line)
        os.utime(old, (now - 600, now - 600))
        os.utime(new, (now - 300, now - 300))
        got = self.watcher().waiting_stalls(now=now)
        self.assertEqual([g["session"] for g in got], ["s1-resumed"])
        os.utime(old, (now - 100, now - 100))
        self.assertEqual([g["session"] for g in self.watcher().waiting_stalls(now=now)], ["s1"])

    def test_two_stops_with_their_own_uuids_stay_two(self):
        now = time.time()
        self.transcript("s1", user(now - 800), stop_at(now - 700, "u1", session="s1"))
        self.transcript("s2", user(now - 800), stop_at(now - 600, "u2", session="s2"))
        self.assertEqual([g["session"] for g in self.watcher().waiting_stalls(now=now)], ["s2", "s1"])

    def test_the_same_stop_line_read_again_after_a_truncation_raises_one_alert(self):
        got = []
        w = self.watcher()
        w.alerter = Alerter(got.append, None, None)
        p = self.dir / "s1.jsonl"
        p.write_text("")
        w.poll()
        line = stop_at(T0, "same-uuid")
        for _ in range(3):
            p.write_text(line)  # rewritten whole: the tail reads it from the start each time
            w.poll()
            p.write_text("")
            w.poll()
        self.assertEqual(len([e for e in got if e.get("type") == "alert"]), 1)

    def test_a_stop_without_a_uuid_or_message_id_or_with_a_huge_one_does_not_break_the_poll(self):
        got = []
        w = self.watcher()
        w.alerter = Alerter(got.append, None, None)
        p = self.dir / "s1.jsonl"
        p.write_text("")
        w.poll()
        a = json.loads(stop_at(T0))
        del a["uuid"]
        a["message"].pop("id")
        b = json.loads(stop_at(T0, "x" * 5000))
        with p.open("a") as f:
            f.write(json.dumps(a) + "\n" + json.dumps(b) + "\n")
        w.poll()
        alerts = [e for e in got if e.get("type") == "alert"]
        self.assertLessEqual(len(alerts), 2)

    def test_stop_lines_of_every_odd_shape_never_break_the_readers(self):
        rng = random.Random(7)  # noqa: S311
        values = [None, True, 0, -1, 1e999, "", "x", [], {}, ["a"], {"a": 1}, "usage_limit_reached", 2 ** 80]
        for i in range(120):
            r = {"type": rng.choice(["assistant", "user", values[rng.randrange(len(values))]] if False else ["assistant", "user"]),
                 "isApiErrorMessage": rng.choice([True, True, "true", 1, None]), "uuid": rng.choice(values + ["u"]),
                 "apiError": rng.choice(values), "cwd": rng.choice(values), "sessionId": rng.choice(values),
                 "timestamp": rng.choice(values + [iso(T0)]),
                 "message": rng.choice([None, [], "x", {"content": rng.choice(values + [[{"text": 5}, {"text": "t"}, "x", None]])}])}
            p = self.transcript("s1", json.dumps(r, allow_nan=True, default=str) + "\n")
            w = self.watcher()
            w.alerter = Alerter(lambda e: None, None, None)
            with self.subTest(i=i, r=json.dumps(r, allow_nan=True, default=str)[:160]):
                stopped_turn(p)
                moved_on_since(p, T0)
                w.waiting_stalls(now=T0)
                w.poll()
                w.waiting_permissions(now=T0)


if __name__ == "__main__":
    unittest.main()
