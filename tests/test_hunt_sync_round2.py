# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sync, 24 Dec 2026 hunt: a restart, computers whose clocks disagree, a carrier that keeps failing, odd input."""
import base64
import http.client
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import sync as S
from lunete.auth import Owner
from lunete.settings import Settings

PASS = "a long passphrase"


class Alerts:
    def __init__(self):
        self.titles = []

    def raise_(self, severity, source, title, detail="", **kw):
        self.titles.append(title)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.folder = self.root / "shared"
        self.folder.mkdir()

    def computer(self, home, name, setup=True):
        h = self.root / home
        h.mkdir(exist_ok=True)
        Owner(h)
        s = S.Syncer(h, Settings(h / "settings.json"), Alerts(), device=name)
        if setup:
            s.setup("folder", PASS, path=str(self.folder))
        return s

    def brightness(self, s, value=None):
        if value is not None:
            s.settings.update({"look": {**s.settings.data["look"], "brightness": value}})
        return s.settings.data["look"]["brightness"]

    def at(self, when):
        return mock.patch.object(S.time, "time", return_value=when)

    def tick(self, s, at):
        with self.at(at):
            s.tick()

    def in_the_copy(self, s):
        text = s.backend.read()
        return S.open_blob(base64.b64decode(s.cfg["key"]), text)["settings"]["look"]["brightness"]


class SlowClockAndRestart(Base):
    def test_a_slow_clock_keeps_its_resends_old_sends_nothing_after_a_restart_and_is_heard_on_a_change(self):
        a = self.computer("a", "A")
        start = time.time()
        slow = start - 3600
        with self.at(slow):
            b = self.computer("b", "B")
        with self.at(start + 1):
            self.brightness(a, 11)
            a.push()
        with self.at(slow + 2):
            b.pull()
        with self.at(start + 3):
            self.brightness(a, 22)
            a.push()
        # B sends back what it took: nothing changed here, so it must not pass for newer than A's last change
        self.tick(b, slow + 3)
        self.tick(b, slow + 3 + S.PUSH_AFTER_S)
        with self.at(start + 20):
            a.pull()
        self.assertEqual(self.brightness(a), 22)
        with self.at(start + 21):
            a.push()
        # B restarts with nothing changed: nothing is sent over A's copy
        again = self.computer("b", "B", setup=False)
        held = a.backend.read()
        self.tick(again, slow + 30)
        self.tick(again, slow + 30 + S.PUSH_AFTER_S)
        self.assertEqual(a.backend.read(), held)
        # a change made on B is taken by A, though B's clock is an hour behind
        self.brightness(again, 33)
        self.tick(again, slow + 60)
        self.tick(again, slow + 60 + S.PUSH_AFTER_S)
        with self.at(start + 100):
            a.pull()
        self.assertEqual(self.brightness(a), 33)


class RestartAfterAnUpgrade(Base):
    def test_a_newer_version_here_looks_at_the_copy_before_it_sends_over_it(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        self.brightness(a, 5)
        a.push()
        b.pull()
        self.brightness(b, 6)
        b.push()
        a.pull()
        self.brightness(a, 22)
        a.push()  # B hasn't looked since
        now, real = time.time(), S.Syncer.fingerprint
        # the next version has a setting this one didn't, so what it holds differs from what was sent though nobody touched it
        with mock.patch.object(S, "__version__", "99.0"), mock.patch.object(S.Syncer, "fingerprint", lambda y: real(y) + "+new"):
            again = self.computer("b", "B", setup=False)
            self.tick(again, now + 1)
            self.tick(again, now + 1 + S.PUSH_AFTER_S)
        a.pull()
        self.assertEqual((self.brightness(a), self.brightness(again)), (22, 22))


class Coverage(Base):
    def test_a_change_made_just_before_a_restart_is_still_sent(self):
        a = self.computer("a", "A")
        self.brightness(a, 17)
        again = self.computer("a", "A", setup=False)
        t = again.cfg["last_push"]
        self.tick(again, t + 20)
        self.tick(again, t + 35)
        self.assertEqual(self.in_the_copy(again), 17)


class Restart(Base):
    def test_a_restart_with_nothing_changed_leaves_the_other_computers_change(self):
        a = self.computer("a", "A")
        b = self.computer("b", "B")
        a.pull()
        self.brightness(b, 30)
        b.push()
        again = self.computer("a", "A", setup=False)  # restarted soon after its last pull
        t = again.cfg["last_pull"]
        for later in (5, 20, 35):
            self.tick(again, t + later)
        self.assertEqual(self.in_the_copy(b), 30)
        self.tick(again, t + 301)
        self.assertEqual(self.brightness(again), 30)

    def test_the_first_start_after_an_update_takes_the_newer_copy_before_it_sends(self):
        a = self.computer("a", "A")
        b = self.computer("b", "B")
        a.pull()
        self.brightness(b, 30)
        b.push()
        a.cfg.pop("pushed_fp", None)  # sync.json as an older Lunete left it
        a._save()
        again = self.computer("a", "A", setup=False)
        t = again.cfg["last_pull"]
        for later in (5, 20, 35):
            self.tick(again, t + later)
        self.assertEqual((self.brightness(again), self.in_the_copy(b)), (30, 30))


class ClockBehind(Base):
    def test_a_push_from_a_computer_whose_clock_is_behind_is_still_taken(self):
        a = self.computer("a", "A")
        b = self.computer("b", "B")
        now = time.time()
        self.brightness(a, 10)
        with self.at(now + 100):
            a.push()
        self.brightness(b, 30)
        with self.at(now - 3600):
            b.push()
        self.assertTrue(a.pull())
        self.assertEqual(self.brightness(a), 30)


class ClockSetBack(Base):
    def test_pulls_and_pushes_go_on_after_the_clock_is_set_back(self):
        a = self.computer("a", "A")
        b = self.computer("b", "B")
        self.tick(a, time.time() + 1)
        self.brightness(b, 30)
        b.push()
        back = time.time() - 7200
        self.tick(a, back)
        self.assertEqual(self.brightness(a), 30)
        self.tick(a, back + 15)
        self.brightness(a, 44)
        self.tick(a, back + 20)
        self.tick(a, back + 35)
        self.assertEqual(self.in_the_copy(a), 44)


class OddSetup(Base):
    def test_setup_words_that_are_not_text_are_refused_not_an_error(self):
        s = self.computer("a", "A", setup=False)
        folder = str(self.folder)
        for kw in (dict(kind="folder", path=5), dict(kind="folder", path=folder, device=5), dict(kind="gist", token=["t"]),
                   dict(kind="gist", token="t", gist_id=5)):
            with self.subTest(kw), self.assertRaises(S.SyncError):
                s.setup(passphrase=PASS, **kw)
        self.assertFalse(s.configured)

    def test_a_name_holding_half_a_character_is_kept_without_it(self):
        s = self.computer("a", "A", setup=False)
        st = s.setup("folder", PASS, device="lap\ud800top", path=str(self.folder))
        self.assertEqual(st["device"], "lap?top")


class GistToken(Base):
    def test_a_token_that_is_no_token_is_refused_without_being_repeated(self):
        s = self.computer("a", "A", setup=False)
        with self.assertRaises(S.SyncError) as e:
            s.setup("gist", PASS, token="ghp_first\r\nsecond", gist_id="abcdef0123456789")
        self.assertNotIn("ghp_first", str(e.exception))
        self.assertNotIn("second", str(e.exception))


class GistCut(Base):
    def test_an_answer_cut_off_or_of_the_wrong_shape_is_an_error_with_words(self):
        class Reply:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                if isinstance(self.body, Exception):
                    raise self.body
                return self.body

        backend = S.GistBackend("t", "abcdef0123456789")
        for body in (http.client.IncompleteRead(b"{"), b"[]", b'"x"', b"[" * 100_000):
            with self.subTest(str(body)[:40]), mock.patch.object(S.request, "urlopen", return_value=Reply(body)), \
                    self.assertRaises(S.SyncError):
                backend.read()
        truncated = {"truncated": True, "raw_url": "https://gist.githubusercontent.com/x/raw"}
        for body in (http.client.IncompleteRead(b"{"), b"\xff\xfe"):
            with self.subTest(str(body)[:40]), mock.patch.object(S.request, "urlopen", return_value=Reply(body)), \
                    self.assertRaises(S.SyncError):
                backend._content(truncated)


class GistFailing(Base):
    def test_a_gist_that_keeps_failing_is_not_asked_every_few_seconds(self):
        s = self.computer("a", "A")
        s.backend = S.GistBackend("t", "abcdef0123456789")
        t = s.cfg["last_push"] + 301
        with mock.patch.object(S.GistBackend, "read", side_effect=S.SyncError("GitHub refused")) as read:
            for later in range(0, 300, S.TICK_S):
                self.tick(s, t + later)
        self.assertLessEqual(read.call_count, 5)
        self.assertIn("GitHub refused. Nothing is sent from here until", s.cfg["last_error"])


class Worker(Base):
    def test_a_full_disk_while_sync_is_failing_does_not_stop_the_worker(self):
        s = self.computer("a", "A")
        t = s.cfg["last_push"] + 301
        with mock.patch.object(S.FolderBackend, "read", side_effect=S.SyncError("away")), \
                mock.patch.object(S, "write_private", side_effect=OSError(28, "No space left on device")):
            self.tick(s, t)
        self.assertIn("away. Nothing is sent from here until", s.cfg["last_error"])


class DamagedKey(Base):
    def test_a_damaged_key_in_the_configuration_is_said_at_the_start(self):
        a = self.computer("a", "A")
        cfg = json.loads(a.file.read_text())
        for field, value in (("key", "not base64!"), ("key", "c2hvcnQ="), ("salt", "x")):
            with self.subTest(value):
                a.file.write_text(json.dumps({**cfg, field: value}))
                again = self.computer("a", "A", setup=False)
                self.assertFalse(again.configured)
                self.assertEqual(again.alerter.titles, ["Sync is off: its configuration can't be read"])


if __name__ == "__main__":
    unittest.main()
