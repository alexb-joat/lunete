# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, gate round 1 (16 Dec 2026): signatures, replay, answers and the request store.

Temporary folders only; no network.
"""
from __future__ import annotations

import json
import random
import threading
import time
import unittest
from unittest import mock

from lunete import gate
from tests.test_gate import ask_body, temp_home

TOKEN = "k" * 43
BODY = b'{"command": "rm -rf x"}'


class VerifyRequestShapesTest(unittest.TestCase):
    """A header of any shape is refused with False, never an exception (an exception is a 500, not a refusal)."""

    def test_odd_headers_are_refused_not_raised(self):
        now = time.time()
        good = gate.sign_request(TOKEN, BODY, now=now)
        stamp = good.split(".")[0]
        odd = ["", ".", "..", "...", "a.b.c", "1.2", "-5.aa.bb", "1.5.aa.bb", "\u0661\u0662.aa.bb", " " + good, good + " ",
               good + "\0", good.upper(), f"{stamp}.aa.\u00e9\u00e9", f"{stamp}..", f"{stamp}.{'a' * 100000}.{'b' * 64}",
               None, 5, 5.5, b"1.aa.bb", ["a"], {"a": 1}, True]
        for header in odd:
            self.assertIs(gate.verify_request(TOKEN, header, BODY, now=now), False, repr(header)[:40])

    def test_a_timestamp_too_long_for_a_number_is_refused_not_raised(self):
        for digits in ("9" * 400, "1" * 5000, "9" * 4301, "0" * 5000):
            header = f"{digits}.aa.{'0' * 64}"
            self.assertIs(gate.verify_request(TOKEN, header, BODY), False, len(digits))

    def test_the_window_is_exact_and_both_ways(self):
        now = time.time()
        for offset, ok in ((0, True), (119, True), (120, True), (121, False), (-119, True), (-121, False), (86400 * 365, False)):
            header = gate.sign_request(TOKEN, BODY, now=now + offset)
            self.assertIs(gate.verify_request(TOKEN, header, BODY, now=now), ok, offset)

    def test_one_byte_of_the_body_the_key_or_the_stamp_breaks_it(self):
        now = time.time()
        header = gate.sign_request(TOKEN, BODY, now=now)
        self.assertTrue(gate.verify_request(TOKEN, header, BODY, now=now))
        self.assertFalse(gate.verify_request(TOKEN, header, BODY + b" ", now=now))
        self.assertFalse(gate.verify_request(TOKEN, header, b"", now=now))
        self.assertFalse(gate.verify_request("j" + TOKEN[1:], header, BODY, now=now))
        stamp, nonce, mac = header.split(".")
        self.assertFalse(gate.verify_request(TOKEN, f"{int(stamp) + 1}.{nonce}.{mac}", BODY, now=now))
        self.assertFalse(gate.verify_request(TOKEN, f"{stamp}.{nonce[:-1]}{'0' if nonce[-1] != '0' else '1'}.{mac}", BODY, now=now))
        self.assertFalse(gate.verify_request(TOKEN, f"{stamp}.{nonce}.{mac[:-1]}{'0' if mac[-1] != '0' else '1'}", BODY, now=now))

    def test_a_short_or_empty_key_signs_nothing_that_verifies(self):
        for short in ("", "short", "k" * 39):
            self.assertFalse(gate.verify_request(short, gate.sign_request(short, BODY), BODY), short)

    def test_a_key_with_non_ascii_text_does_not_raise(self):
        key = "\u00e9" * 50
        self.assertTrue(gate.verify_request(key, gate.sign_request(key, BODY), BODY))

    def test_seeded_noise_in_the_header_is_never_accepted_and_never_raises(self):
        rng = random.Random(1613)  # noqa: S311
        now = time.time()
        good = gate.sign_request(TOKEN, BODY, now=now)
        for _ in range(500):
            chars = list(good)
            for _ in range(rng.randint(1, 4)):
                chars[rng.randrange(len(chars))] = rng.choice("0123456789abcdef.-+ \u00e9\u0661\0")
            header = "".join(chars)
            if header != good:
                self.assertFalse(gate.verify_request(TOKEN, header, BODY, now=now), header)


class VerifyReplyShapesTest(unittest.TestCase):
    def test_a_reply_signature_of_any_shape_is_refused_not_raised(self):
        header = gate.sign_request(TOKEN, BODY)
        reply = b'{"decision": "allow"}'
        good = gate.sign_reply(TOKEN, header, reply)
        self.assertTrue(gate.verify_reply(TOKEN, header, reply, good))
        for mac in (None, "", b"x", good.encode(), 1, "\u00e9", good.upper(), good[:-1], good + "0", [good]):
            self.assertIs(gate.verify_reply(TOKEN, header, reply, mac), False, repr(mac)[:30])

    def test_a_reply_made_for_another_request_or_body_is_refused(self):
        a, b = gate.sign_request(TOKEN, BODY), gate.sign_request(TOKEN, BODY)
        reply = b'{"decision": "allow"}'
        self.assertNotEqual(a, b)
        self.assertFalse(gate.verify_reply(TOKEN, b, reply, gate.sign_reply(TOKEN, a, reply)))
        self.assertFalse(gate.verify_reply(TOKEN, a, reply + b" ", gate.sign_reply(TOKEN, a, reply)))
        self.assertFalse(gate.verify_reply(TOKEN, a, reply, gate.sign_request(TOKEN, reply)))  # a request's MAC is not a reply's

    def test_a_request_signature_cannot_pass_as_a_reply_or_the_other_way(self):
        header = gate.sign_request(TOKEN, BODY)
        mac = header.split(".")[2]
        self.assertFalse(gate.verify_reply(TOKEN, header, BODY, mac))


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.gate = gate.Gate(self.home)
        self.token = gate.read_token(self.home)

    def test_a_signed_request_is_taken_once(self):
        header = gate.sign_request(self.token, BODY)
        self.assertTrue(self.gate.authorise(header, BODY))
        self.assertFalse(self.gate.authorise(header, BODY))

    def test_the_same_nonce_with_another_time_or_body_is_not_a_second_chance(self):
        now = time.time()
        first = gate.sign_request(self.token, BODY, now=now)
        self.assertTrue(self.gate.authorise(first, BODY))
        nonce = first.split(".")[1]
        stamp = f"{int(now) + 1}.{nonce}"
        forged = f"{stamp}.{gate._mac(self.token, b'request', stamp, BODY)}"  # signed with the real key: the nonce is what repeats
        self.assertFalse(self.gate.authorise(forged, BODY))

    def test_a_refused_request_does_not_use_up_its_nonce(self):
        header = gate.sign_request(self.token, BODY)
        self.assertFalse(self.gate.authorise(header, BODY + b" "))
        self.assertTrue(self.gate.authorise(header, BODY))

    def test_the_same_request_sent_from_many_threads_is_taken_by_exactly_one(self):
        header = gate.sign_request(self.token, BODY)
        taken, errors = [], []

        def go():
            try:
                taken.append(self.gate.authorise(header, BODY))
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=go) for _ in range(32)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((errors, taken.count(True)), ([], 1))

    def test_a_flood_of_requests_does_not_grow_the_record_without_end(self):
        old = time.time() - 3 * gate.SIGN_WINDOW_S
        self.gate._seen = {f"n{i}": old for i in range(5000)}
        self.assertTrue(self.gate.authorise(gate.sign_request(self.token, BODY), BODY))
        self.assertLessEqual(len(self.gate._seen), 1)

    def test_an_old_key_does_not_authorise_after_the_file_changes(self):
        header = gate.sign_request(self.token, BODY)
        gate.write_private(gate.token_path(self.home), "z" * 43)
        self.assertFalse(self.gate.authorise(header, BODY))

    def test_a_missing_or_short_key_file_authorises_nothing(self):
        header = gate.sign_request(self.token, BODY)
        gate.token_path(self.home).write_text("short")
        self.assertFalse(self.gate.authorise(header, BODY))
        gate.token_path(self.home).unlink()
        self.assertFalse(self.gate.authorise(header, BODY))
        self.assertFalse(self.gate.authorise(gate.sign_request("", BODY), BODY))


class AnswersTest(unittest.TestCase):
    """Answers to a request: once, from the head of its session, never for an id that isn't waiting."""

    def setUp(self):
        self.home = temp_home(self)
        self.gate = gate.Gate(self.home)

    def submit(self, command="rm -rf x", session="s1"):
        req = self.gate.submit(ask_body(command, session=session))
        self.assertIsNotNone(req)
        return req

    def test_ids_that_never_existed_or_are_of_the_wrong_type_are_refused(self):
        self.submit()
        for rid in ("nope", "", None, 5, ["x"], {"id": 1}, "0" * 16):
            with self.assertRaises(gate.GateError) as caught:
                self.gate.decide(rid, "allow")
            self.assertIn(caught.exception.status, (404, 400), repr(rid))
        self.assertEqual(len(self.gate.pending()), 1)

    def test_a_decision_of_the_wrong_type_is_refused_and_leaves_the_request_waiting(self):
        req = self.submit()
        for decision in (None, 1, ["allow"], {"allow": 1}, "ALLOW", " allow", "allow\n", "yes", True, b"allow"):
            with self.assertRaises(gate.GateError):
                self.gate.decide(req.id, decision)
        for reason in (5, ["x"], {"a": 1}, b"x", True):
            with self.assertRaises(gate.GateError):
                self.gate.decide(req.id, "deny", reason)
        self.assertIsNone(req.result)
        self.assertEqual(len(self.gate.pending()), 1)

    def test_a_second_answer_is_refused_and_the_first_stands(self):
        req = self.submit()
        first = self.gate.decide(req.id, "deny", "no")
        with self.assertRaises(gate.GateError) as caught:
            self.gate.decide(req.id, "allow")
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(req.result["decision"], "deny")
        self.assertEqual(first["decision"], "deny")

    def test_an_answer_after_the_timeout_is_refused_and_the_fallback_stands(self):
        req = self.submit()
        req.deadline = time.time() - 1
        out = self.gate.wait(req)
        self.assertTrue(out["fallback"])
        with self.assertRaises(gate.GateError):
            self.gate.decide(req.id, "allow")
        self.assertNotEqual(req.result["decision"], "allow")

    def test_two_answers_at_the_same_moment_give_one_outcome_row(self):
        for _ in range(20):
            req = self.submit()
            results, errors = [], []

            def answer(kind, rid=req.id, results=results, errors=errors):
                try:
                    results.append(self.gate.decide(rid, kind)["decision"])
                except gate.GateError:
                    errors.append(kind)
            threads = [threading.Thread(target=answer, args=(kind,)) for kind in ("allow", "deny", "allow", "deny")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(len(results) + len(errors), 4)
            self.assertEqual(len(set(results)), 1, results)  # whoever won, everyone who got an answer got the same one
            self.assertEqual(req.result["decision"], results[0])
        rows = [json.loads(line) for line in self.gate.log_path.read_text().splitlines()]
        outcomes = [r["id"] for r in rows if r["event"] == "outcome"]
        self.assertEqual(len(outcomes), len(set(outcomes)))  # no request has two outcome rows

    def test_an_answer_that_lost_to_another_one_is_told_so(self):
        """25 Dec 2026: an Allow first looks at the transcripts. A Deny from another device, or the end of the wait, could
        land in that moment; the page then said "Lunete won't stop this command", although Claude had been told no."""
        for how in ("denied", "no answer"):
            req = self.submit(session=how)

            def look(_, req=req, how=how):
                self.gate._finish(req, how, None, None)
            with mock.patch.object(self.gate, "_followable", look), self.assertRaises(gate.GateError) as caught:
                self.gate.decide(req.id, "allow")
            self.assertEqual(caught.exception.status, 404)
            self.assertNotEqual(req.result["decision"], "allow")

    def test_a_queued_request_cannot_be_answered_before_the_one_ahead(self):
        first, second = self.submit("rm -rf a"), self.submit("rm -rf b")
        with self.assertRaises(gate.GateError) as caught:
            self.gate.decide(second.id, "allow")
        self.assertEqual(caught.exception.status, 409)
        self.gate.decide(first.id, "deny")
        self.assertEqual(self.gate.decide(second.id, "deny")["decision"], "deny")

    def test_a_flood_stops_at_the_limit_and_frees_up_when_answered(self):
        reqs = [self.submit(f"rm -rf {i}", session=f"s{i}") for i in range(gate.MAX_PENDING)]
        with self.assertRaises(gate.GateError) as caught:
            self.gate.submit(ask_body("rm -rf over"))
        self.assertEqual(caught.exception.status, 429)
        self.gate.decide(reqs[0].id, "deny")
        self.assertIsNotNone(self.gate.submit(ask_body("rm -rf again", session="fresh")))


class StoreSurvivesOddTextTest(unittest.TestCase):
    """Text from the hook is JSON, so it can hold what a file can't: lone surrogates, NUL, very long text."""

    def setUp(self):
        self.home = temp_home(self)
        self.gate = gate.Gate(self.home)

    def test_a_command_with_a_lone_surrogate_is_held_and_leaves_nothing_stuck(self):
        req = None
        try:
            req = self.gate.submit(ask_body("rm -rf x \ud800 y"))
        except Exception as e:  # noqa: BLE001
            self.fail(f"submit raised {type(e).__name__}; pending={len(self.gate.items)}")
        self.assertIsNotNone(req)
        self.assertEqual(len(self.gate.pending()), 1)
        self.gate.decide(req.id, "deny")
        self.assertEqual(self.gate.pending(), [])
        self.assertTrue(self.gate.log_rows()["rows"])

    def test_a_reason_with_a_lone_surrogate_still_answers(self):
        req = self.gate.submit(ask_body("rm -rf x"))
        out = self.gate.decide(req.id, "deny", "no \udc80 way")
        self.assertEqual(out["decision"], "deny")
        self.assertEqual(self.gate.pending(), [])

    def test_nul_and_control_characters_and_long_text_are_kept_safe(self):
        for command in ("rm -rf x\0y", "rm -rf \x1b[31mred", "rm -rf " + "é" * 50_000, "rm -rf \u202eevil"):
            req = self.gate.submit(ask_body(command))
            self.assertIsNotNone(req, command[:20])
            self.assertLessEqual(len(req.command), gate.SHOWN_COMMAND + 5)
            self.gate.decide(req.id, "deny")
        self.assertEqual(self.gate.pending(), [])

    def test_the_whole_command_is_judged_even_when_only_the_start_is_shown(self):
        req = self.gate.submit(ask_body("echo " + "a " * 3000 + "\nsudo ls"))
        self.assertTrue(req.truncated)
        self.assertTrue(any("administrator" in text for _, text in req.rules))

    def test_a_log_file_that_cannot_be_written_does_not_stop_the_answer(self):
        self.gate.log_path.mkdir()  # a folder where the file should be
        req = self.gate.submit(ask_body("rm -rf x"))
        self.assertEqual(self.gate.decide(req.id, "deny")["decision"], "deny")


class LogHasEveryCommandTest(unittest.TestCase):
    """Bug hunt, 25 Dec 2026: a command that was held when Lunete stopped never showed in the Log."""

    def setUp(self):
        self.home = temp_home(self)

    def rows(self, g: gate.Gate) -> list[tuple[str, str]]:
        return [(r["what"], r["outcome"]) for r in g.log_rows()["rows"]]

    def test_a_command_held_when_lunete_stopped_is_a_row_after_the_next_start(self):
        first = gate.Gate(self.home, wait=lambda: 300)
        first.decide(first.submit(ask_body("rm -rf a", session="a")).id, "deny")
        asked = time.time()
        first.submit(ask_body("rm -rf b", session="b"))
        first.close()
        again = gate.Gate(self.home, wait=lambda: 300)
        again.settle()
        self.assertEqual(self.rows(again), [("rm -rf b", "stopped"), ("rm -rf a", "denied")])
        row = again.log_rows()["rows"][0]
        self.assertEqual((row["who"]["name"], row["session"]), ("not known", "b"))
        self.assertAlmostEqual(row["at"] / 1000, asked, delta=5)  # when it was asked: when Lunete stopped isn't known
        third = gate.Gate(self.home, wait=lambda: 300)
        third.settle()
        self.assertEqual(len(self.rows(third)), 2)  # said once, not at every start

    def test_an_allow_that_could_not_be_saved_is_not_called_unanswered(self):
        """The disk fills up after the question was saved: the next start can't tell this from a stop, and must not guess."""
        first = gate.Gate(self.home, wait=lambda: 300)
        req = first.submit(ask_body("rm -rf a"))
        with mock.patch.object(gate.os, "open", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(first.decide(req.id, "allow")["decision"], "allow")
        first.close()
        again = gate.Gate(self.home, wait=lambda: 300)
        again.settle()
        [row] = again.log_rows()["rows"]
        self.assertEqual((row["outcome"], row["who"]["name"]), ("stopped", "not known"))

    def test_a_second_lunete_on_the_same_data_does_not_end_a_command_the_first_still_holds(self):
        first = gate.Gate(self.home, wait=lambda: 300)
        req = first.submit(ask_body("rm -rf a"))
        gate.Gate(self.home, wait=lambda: 300).settle()
        first.decide(req.id, "allow")
        self.assertEqual(self.rows(first), [("rm -rf a", "allowed")])  # the person's answer, once

    def test_a_log_that_cannot_be_saved_is_said_once_until_it_works_again(self):
        said = []
        g = gate.Gate(self.home, wait=lambda: 300, warn=lambda *a: said.append(a))
        g.log_path.mkdir()  # a folder where the file should be
        for _ in range(2):
            self.assertEqual(g.decide(g.submit(ask_body("rm -rf a")).id, "allow")["decision"], "allow")
        self.assertEqual(len(said), 1, said)
        severity, title, detail, _ = said[0]
        self.assertEqual((severity, title), ("medium", "The Log can't save what you allow or deny"))
        self.assertIn("gate.jsonl", detail)
        g.log_path.rmdir()
        g.submit(ask_body("rm -rf b", session="b"))  # saved again
        g.log_path.unlink()
        g.log_path.mkdir()
        g.submit(ask_body("rm -rf c", session="c"))
        self.assertEqual(len(said), 2)

    def test_a_warning_that_fails_does_not_stop_the_answer(self):
        def broken(*_):
            raise RuntimeError("bug")
        g = gate.Gate(self.home, wait=lambda: 300, warn=broken)
        g.log_path.mkdir()
        self.assertEqual(g.decide(g.submit(ask_body("rm -rf a")).id, "deny")["decision"], "deny")

    def test_a_damaged_log_does_not_stop_the_start(self):
        g = gate.Gate(self.home, wait=lambda: 300)
        g.log_path.write_text('{"event": "request"}\n{"event": "request", "id": ["x"]}\nnot json\n'
                              '{"event": "request", "id": "x", "ts": "soon", "rules": 5}\n', encoding="utf-8")
        g.settle()
        self.assertEqual([o for _, o in self.rows(g)], ["stopped"])


if __name__ == "__main__":
    unittest.main()
