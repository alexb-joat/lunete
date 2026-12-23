# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sign-in, 22 Dec 2026 hunt: tries made at the same moment, codes typed with other digits, damaged files, a clock set back."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import auth as A

FULL_WIDTH = {48 + i: 0xFF10 + i for i in range(10)}


def at_once(n, f):
    barrier, out = threading.Barrier(n), []

    def go():
        barrier.wait()
        out.append(f())
    threads = [threading.Thread(target=go) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


class AuthHuntTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)
        self.owner = A.Owner(self.home)

    def two_factor(self):
        """Switches it on with the previous step's code, so the current one is still unused. Returns (secret, recovery codes)."""
        secret = self.owner.totp_begin("me")["secret"]
        return secret, self.owner.totp_confirm(A.totp_code(secret, int(time.time() // A.TOTP_STEP_S) - 1))

    def test_a_code_sent_many_times_at_once_counts_once(self):
        secret, recovery = self.two_factor()
        self.assertEqual(at_once(5, lambda: self.owner.totp_verify(recovery[0])).count(True), 1)
        self.owner._fails.clear()
        now = A.totp_code(secret, int(time.time() // A.TOTP_STEP_S))
        self.assertEqual(at_once(5, lambda: self.owner.totp_verify(now)).count(True), 1)

    def test_two_recovery_codes_used_at_once_are_both_used_up(self):
        _, recovery = self.two_factor()
        codes = iter(recovery[:2])
        self.assertEqual(at_once(2, lambda: self.owner.totp_verify(next(codes))), [True, True])
        self.assertEqual(len(json.loads((self.home / "totp.json").read_text())["recovery"]), len(recovery) - 2)

    def test_wrong_passwords_sent_at_once_still_lock_after_five(self):
        self.owner.set_password("the right one")
        tried, real = [], A.check_password_hash
        with mock.patch.object(A, "check_password_hash", side_effect=lambda s, p: (tried.append(p), real(s, p))[1]):
            at_once(30, lambda: self.owner.check_password("a wrong one"))
        self.assertEqual(len(tried), A.PASSWORD_TRIES)

    def test_a_code_typed_with_full_width_digits_is_read(self):
        secret, _ = self.two_factor()
        now = A.totp_code(secret, int(time.time() // A.TOTP_STEP_S))
        self.assertTrue(self.owner.totp_verify(now.translate(FULL_WIDTH)))
        self.assertFalse(self.owner.totp_verify("²²²²²²"))

    def test_text_that_is_not_text_is_refused_not_an_error(self):
        self.two_factor()
        self.assertFalse(self.owner.totp_verify("abcd\ud800ef"))
        self.assertFalse(self.owner.check("\ud800" * 30))
        self.owner.end_session("\ud800" * 30)

    def test_a_damaged_sessions_file_costs_only_the_damaged_sessions(self):
        token = self.owner.start_session()
        f = self.home / "web-sessions.json"
        d = json.loads(f.read_text())
        d["sessions"].update({"a": {"seen": "x", "created": 1}, "b": {"seen": 1, "created": None}, "c": {"seen": True, "created": 1}})
        f.write_text(json.dumps(d))
        again = A.Owner(self.home)
        self.assertTrue(again.check(token))
        self.assertTrue(again.start_session())

    def test_a_damaged_second_factor_file_refuses_every_code(self):
        for d in ({"secret": "!!!!"}, {"secret": "ABCDEFGH", "last_counter": "x"}, {"secret": "ABCDEFGH", "recovery": 5},
                  {"secret": "ABCDEFGH", "recovery": [5, None]}):
            (self.home / "totp.json").write_text(json.dumps(d))
            self.owner._fails.clear()
            self.assertTrue(self.owner.totp_enabled())
            for code in ("12345a", "1234-abcd", "123456" if d["secret"] == "!!!!" else "000000x"):
                self.assertFalse(self.owner.totp_verify(code), d)

    def test_a_clock_set_back_does_not_lengthen_the_lock(self):
        now = time.time()
        self.owner._fails = [now + 3600] * A.PASSWORD_TRIES
        self.assertLessEqual(self.owner.password_lock_s(), A.PASSWORD_LOCK_S + 1)


if __name__ == "__main__":
    unittest.main()
