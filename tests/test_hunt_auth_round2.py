# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sign-in, 24 Dec 2026 hunt: replacing the second factor, codes after a rotation, damaged files, huge input, clocks."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import auth as A


class Round2(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)
        self.owner = A.Owner(self.home)

    def code(self, secret, step=0):
        return A.totp_code(secret, int(time.time() // A.TOTP_STEP_S) + step)

    def two_factor(self):
        """Switches it on with the previous step's code, so the current one is still unused."""
        secret = self.owner.totp_begin("me")["secret"]
        self.assertTrue(self.owner.totp_confirm(self.code(secret, -1)))
        return secret

    def at(self, when):
        return mock.patch.object(A.time, "time", return_value=when)


class Coverage(Round2):
    def test_a_pairing_code_that_is_empty_huge_or_not_text_is_refused(self):
        self.owner.launch_code()
        A.issue_pair_code(self.home)
        for code in (None, 0, b"x", [], "", "x" * 101, "x" * 10_000_000, "é" * 50):
            self.assertIsNone(self.owner.redeem(code))

    def test_a_password_as_long_as_allowed_works(self):
        self.owner.set_password("é" * 1000)
        self.assertTrue(self.owner.login("é" * 1000))


class SecondFactor(Round2):
    def test_a_second_factor_that_is_on_is_not_replaced_without_switching_it_off(self):
        old = self.two_factor()
        stolen = self.owner.start_session()  # paired, but never proved the second factor
        new = self.owner.totp_begin("intruder")["secret"]
        self.assertIsNone(self.owner.totp_confirm(self.code(new)))
        self.assertFalse(self.owner.fresh_factor(stolen))
        self.assertTrue(self.owner.totp_verify(self.code(old)))


class DamagedSecondFactor(Round2):
    def test_a_cut_file_keeps_the_second_factor_on_until_it_is_switched_off(self):
        self.owner.set_password("the right one")
        self.two_factor()
        f = self.home / "totp.json"
        for damaged in (f.read_text()[:20], "", "[]", '{"secret": 5}', "[" * 100_000, "\udcff"):
            with self.subTest(damaged[:20]):
                f.write_bytes(damaged.encode("utf-8", "surrogateescape"))
                self.assertTrue(self.owner.totp_enabled())
                self.assertIsNone(self.owner.login("the right one"))
                self.assertFalse(self.owner.totp_verify("123456"))
                self.owner._fails.clear()
        self.owner.totp_disable()  # `2fa off`, the way out
        self.assertTrue(self.owner.login("the right one"))

    def test_a_file_that_cannot_be_read_keeps_the_second_factor_on(self):
        self.two_factor()
        real = Path.read_text

        def read(path, *a, **kw):
            if path.name == "totp.json":
                raise PermissionError(13, "Permission denied")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "read_text", read):
            self.assertTrue(self.owner.totp_enabled())


class Rotation(Round2):
    def test_a_launch_link_issued_before_a_rotation_no_longer_pairs(self):
        code = self.owner.launch_code()
        A.rotate_key(self.home)
        self.assertIsNone(self.owner.redeem(code))

    def test_a_pair_code_issued_before_a_rotation_no_longer_pairs(self):
        code = A.issue_pair_code(self.home)
        A.rotate_key(self.home)
        self.assertIsNone(self.owner.redeem(code))
        self.assertTrue(self.owner.redeem(A.issue_pair_code(self.home)))


class OddInput(Round2):
    def test_half_a_character_as_a_pairing_code_is_refused_not_an_error(self):
        self.owner.launch_code()
        A.issue_pair_code(self.home)
        self.assertIsNone(self.owner.redeem("\ud800" * 20))


class LongPassword(Round2):
    def test_a_password_too_long_to_be_accepted_is_not_set(self):
        with self.assertRaises(ValueError):
            self.owner.set_password("x" * 1001)
        self.assertFalse(self.owner.has_password())


class DamagedSessions(Round2):
    def test_a_time_that_is_no_time_costs_only_that_session(self):
        token = self.owner.start_session()
        f = self.home / "web-sessions.json"
        d = json.loads(f.read_text())
        huge = "1" + "0" * 400
        bad = ", ".join(f'"{n}": {{"seen": {v}, "created": 1}}' for n, v in (("a", huge), ("b", "NaN"), ("c", "Infinity")))
        f.write_text(json.dumps(d).replace('"sessions": {', '"sessions": {' + bad + ", "))
        again = A.Owner(self.home)
        self.assertTrue(again.check(token))
        self.assertEqual(len(again._sessions), 1)

    def test_a_file_nested_too_deep_does_not_stop_the_start(self):
        (self.home / "web-sessions.json").write_text("[" * 100_000)
        self.assertTrue(A.Owner(self.home).start_session())


class ClockSetBack(Round2):
    """The clock goes back an hour: every limit counts from then on, not from a time in the future."""

    def test_an_idle_session_still_ends(self):
        token = self.owner.start_session()
        back = time.time() - 3600
        with self.at(back):
            self.assertTrue(self.owner.check(token))
        self.owner.ttl_provider = lambda: 600
        with self.at(back + 601):
            self.assertFalse(self.owner.check(token))

    def test_an_idle_session_ends_even_when_nothing_asked_in_between(self):
        token = self.owner.start_session()
        back = time.time() - 3600
        self.owner.ttl_provider = lambda: 600
        with self.at(back):
            self.owner.check("x" * 40)  # any request prunes
        with self.at(back + 601):
            self.assertFalse(self.owner.check(token))

    def test_a_fresh_second_factor_does_not_stay_fresh(self):
        self.two_factor()
        token = self.owner.start_session(second_factor=True)
        back = time.time() - 3600
        with self.at(back):
            self.owner.check(token)
        with self.at(back + A.STEP_UP_S + 1):
            self.assertFalse(self.owner.fresh_factor(token))

    def test_pairing_codes_do_not_outlive_their_time(self):
        launch, pair = self.owner.launch_code(), A.issue_pair_code(self.home)
        with self.at(time.time() - 3600):
            self.assertIsNone(self.owner.redeem(launch))
            self.assertIsNone(self.owner.redeem(pair))


if __name__ == "__main__":
    unittest.main()
