# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Sync between computers, 22 Dec 2026 hunt: same names, a folder that is away, a setup that fails, damaged files."""
import base64
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from lunete import sync as S
from lunete.auth import Owner
from lunete.redact import redact
from lunete.settings import DEPARTMENTS, SCHEMA, VIEWS, Settings

PASS = "a long passphrase"


# What Lunete 0.8.3 accepts, leaf by leaf: (kind, limits). It refuses a whole copy whose settings hold anything else.
VIEWS_083 = ["live", "replay", "details", "terminal", "alerts", "nodes", "log", "dashboard"]
DEPARTMENTS_083 = ["engineering", "data", "security", "operations", "finance", "legal", "learning", "product", "design",
                   "research", "sales", "marketing", "support", "people", "leadership", "other"]
SCHEMA_083 = {
    "setup_done": ("bool",), "profile.department": ("enum", [None, *DEPARTMENTS_083]), "look.mode": ("enum", ["system", "light",
    "dark", "sun"]), "look.brightness": ("int", 0, 100), "look.place.city": ("place_name",), "look.place.lat": ("coord", -90, 90),
    "look.place.lon": ("coord", -180, 180), "look.contrast": ("bool",), "look.font_size": ("int", 12, 20), "look.density":
    ("enum", ["compact", "comfortable", "spacious"]), "look.animations": ("bool",), "layout.nav_position": ("enum", ["top",
    "bottom", "left", "right"]), "layout.nav_labels": ("bool",), "layout.views": ("views",), "layout.hidden": ("viewset",),
    "layout.default_view": ("enum", VIEWS_083), "features.terminal": ("bool",), "features.terminal_root": ("bool",),
    "alerts.ai_commands": ("bool",), "alerts.stalls": ("bool",), "alerts.refused_access": ("bool",), "alerts.persistence":
    ("bool",), "alerts.system_log": ("bool",), "alerts.cost": ("bool",), "alerts.view": ("enum", ["grouped", "timeline",
    "compact"]), "alerts.toast_min": ("enum", ["info", "medium", "high", "critical"]), "alerts.notify": ("bool",), "alerts.sound":
    ("bool",), "sources.trioditis_log": ("path",), "sources.claude_code": ("bool",), "sources.skip_dirs": ("names", 50),
    "sources.git_folder_only": ("bool",), "nodes.ninshubur_url": ("local_url",), "runs.remote_repos": ("paths", 10),
    "security.session_minutes": ("int", 5, 10080), "approvals.wait_seconds": ("int", 10, 1800), "approvals.other_gates": ("names",
    20), "usage.fresh_threshold": ("int", 10000, 1000000), "usage.week_anchor": ("datetime",),
}


class Alerts:
    def __init__(self):
        self.titles, self.details = [], []

    def raise_(self, severity, source, title, detail="", **kw):
        self.titles.append(title)
        self.details.append(redact(detail, 2000))  # as the real alerter keeps it



@unittest.skipUnless(os.name == "posix", "pipes and devices by name are POSIX")
class NotAFile(unittest.TestCase):
    """Something other than a regular file under the copy's name: opening or reading it may never end."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.backend = S.FolderBackend(str(self.folder))

    def test_a_pipe_named_like_the_copy_is_an_error_and_not_a_wait(self):
        for name in (S.BLOB_NAME, S.OLD_BLOB_NAME):
            with self.subTest(name):
                pipe = self.folder / name
                os.mkfifo(pipe)
                said = []

                def look(said=said):
                    try:
                        said.append(self.backend.read())
                    except S.SyncError as e:
                        said.append(str(e))
                th = threading.Thread(target=look, daemon=True)
                th.start()
                th.join(10)
                ended = not th.is_alive()
                while th.is_alive():  # let a hung reader go: a writer that opens and closes is the end of the file
                    with contextlib.suppress(OSError):
                        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
                    th.join(0.05)
                pipe.unlink()
                self.assertTrue(ended, "sync waits for a pipe that nobody writes to")
                self.assertEqual(said, [f"can't read {pipe}: it isn't a regular file"])

    @unittest.skipUnless(sys.platform == "linux", "the memory limit that keeps this test safe holds on Linux")
    def test_a_link_to_a_device_that_never_ends_is_an_error(self):
        copy = self.folder / S.BLOB_NAME
        copy.symlink_to("/dev/zero")
        code = ("import resource, sys\nfrom lunete import sync as S\n"  # a child: it may eat memory
                "resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))\n"
                "try:\n    S.FolderBackend(sys.argv[1]).read()\nexcept S.SyncError as e:\n    print(e)")
        r = subprocess.run([sys.executable, "-c", code, str(self.folder)], capture_output=True, text=True, timeout=30,
                           cwd=Path(__file__).resolve().parent.parent)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, f"can't read {copy}: it isn't a regular file"), r.stderr[-300:])

    def test_a_copy_over_the_limit_is_an_error_and_one_at_the_limit_is_read(self):
        copy = self.folder / S.BLOB_NAME
        with copy.open("wb") as f:
            f.truncate(S.MAX_COPY + 1)  # a sparse file: it takes no room on the disk
        with self.assertRaisesRegex(S.SyncError, "it is too large"):
            self.backend.read()
        with copy.open("wb") as f:
            f.truncate(S.MAX_COPY)
        self.assertEqual(len(self.backend._read(copy)), S.MAX_COPY)


class SyncHuntTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.folder = self.root / "shared"
        self.folder.mkdir()

    def computer(self, home, name, setup=True):
        h = self.root / home
        h.mkdir(exist_ok=True)
        Owner(h)  # makes the owner key, as the server does
        s = S.Syncer(h, Settings(h / "settings.json"), Alerts(), device=name)
        if setup:
            s.setup("folder", PASS, path=str(self.folder))
        return s

    def brightness(self, s, value=None):
        if value is not None:
            s.settings.update({"look": {**s.settings.data["look"], "brightness": value}})
        return s.settings.data["look"]["brightness"]

    def tick(self, s, at):
        with mock.patch.object(S.time, "time", return_value=at):
            s.tick()

    @unittest.skipUnless(os.name == "posix", "symlinks need a right of their own on Windows")
    def test_a_link_left_where_a_copy_is_first_written_is_not_followed(self):
        a = self.computer("a", "laptop")
        other = self.root / "notes.txt"
        other.write_text("keep me")
        names = (S.BLOB_NAME, S.OLD_BLOB_NAME)
        for name in names:
            (self.folder / (name + ".tmp")).symlink_to(other)
        self.brightness(a, 33)
        a.push()
        self.assertEqual(other.read_text(), "keep me")
        self.assertEqual([(self.folder / n).is_symlink() for n in names], [False, False])

    def test_two_computers_with_one_name_still_exchange_settings(self):
        a, b = self.computer("a", "MacBook-Pro"), self.computer("b", "MacBook-Pro")
        self.assertEqual((a.cfg["device"], b.cfg["device"]), ("MacBook-Pro", "MacBook-Pro 2"))
        a.pull()  # as the sync loop does before it writes: the second computer's copy can carry the same clock tick
        self.brightness(a, 33)
        a.push()
        self.assertTrue(b.pull())
        self.assertEqual(self.brightness(b), 33)
        b.cfg["device"] = "MacBook-Pro"  # set up by an older version, which let both have it
        self.brightness(a, 34)
        a.push()
        b.pull()
        self.assertEqual(self.brightness(b), 34)

    def frozen(self):
        """One tick of a coarse clock (Windows moves in steps of ~16 ms): every copy written here carries one time."""
        return mock.patch.object(S.time, "time", return_value=1_800_000_000.0)

    def not_arrived(self, s):
        """The carrier has not brought the other computer's copy to `s` yet, so its push can't stamp itself after it."""
        return mock.patch.object(s.backend, "read", return_value=None)

    def copy(self, text=None):
        """What the shared folder holds, or put `text` back there."""
        for name in (S.BLOB_NAME, S.OLD_BLOB_NAME):
            if text is not None:
                (self.folder / name).write_text(text, encoding="utf-8")
        return (self.folder / S.BLOB_NAME).read_text(encoding="utf-8")

    def test_another_computers_copy_of_the_same_moment_is_taken_once(self):
        with self.frozen():
            a, b = self.computer("a", "A"), self.computer("b", "B")
            self.brightness(a, 33)
            with self.not_arrived(a):
                a.push()
            self.assertEqual(S.peek(self.copy())["updated"], b.cfg["seen_updated"])  # the case: one time, two writers
            self.assertFalse(a.pull())  # its own copy
            self.assertTrue(b.pull())
            self.assertEqual(self.brightness(b), 33)
            self.brightness(b, 44)  # not sent yet
            self.assertFalse(b.pull())
            self.assertEqual(self.brightness(b), 44)

    def test_two_copies_of_one_moment_are_not_taken_back_and_forth(self):
        with self.frozen():
            a, b = self.computer("a", "A"), self.computer("b", "B")
            of_b = self.copy()
            self.brightness(a, 33)
            with self.not_arrived(a):
                a.push()
            of_a = self.copy()
            self.assertEqual(S.peek(of_a)["updated"], S.peek(of_b)["updated"])
            self.assertTrue(b.pull())
            self.copy(of_b)  # a carrier brings the earlier one back
            self.assertFalse(b.pull())
            self.copy(of_a)
            self.assertFalse(b.pull())
            self.assertEqual(self.brightness(b), 33)

    def test_an_older_copy_put_back_is_still_refused(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        self.brightness(a, 33)
        a.push()
        older = self.copy()
        self.brightness(a, 34)
        a.push()
        b.pull()
        self.copy(older)
        self.assertFalse(b.pull())
        self.assertEqual(self.brightness(b), 34)

    def test_after_an_upgrade_the_copy_already_seen_is_not_taken_again(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        a.push()
        b.pull()
        b.cfg.pop("seen_at", None)  # sync.json as 0.8.3 left it: the time it saw, not whose copy that was
        self.brightness(b, 44)
        self.assertFalse(b.pull())
        self.assertEqual(self.brightness(b), 44)

    def test_two_computers_within_one_tick_settle(self):
        with self.frozen():
            a, b = self.computer("a", "A"), self.computer("b", "B")
            self.brightness(a, 33)
            a.push()
            self.brightness(b, 44)
            b.push()
            self.assertEqual([a.pull(), b.pull(), a.pull(), b.pull()], [True, False, False, False])
            self.assertEqual((self.brightness(a), self.brightness(b)), (44, 44))

    T = 1_800_000_000

    def run_workers(self, computers, start, end):
        """Both workers from `start` to `end`, seconds after T; each computer's clock is off by its own amount."""
        for t in range(start, end, 5):
            for s, off in computers:
                self.tick(s, self.T + t + off)

    def apart(self, off_a):
        """Two computers that have been running for a while, A's clock `off_a` seconds from B's."""
        with mock.patch.object(S.time, "time", return_value=self.T):
            b = self.computer("b", "B")
        with mock.patch.object(S.time, "time", return_value=self.T + off_a):
            a = self.computer("a", "A")
        self.run_workers(((b, 0), (a, off_a)), 0, 700)  # the next scheduled pull is at 900
        return a, b

    def test_the_later_change_wins_when_its_computers_clock_is_behind(self):
        for behind in (20, 60, 600):
            with self.subTest(behind=behind):
                self.setUp()
                a, b = self.apart(-behind)
                both = ((b, 0), (a, -behind))
                self.brightness(b, 44)
                self.run_workers(both, 700, 711)  # B sends
                self.brightness(a, 33)
                self.run_workers(both, 711, 731)  # A sends, without having pulled B's
                self.run_workers(both, 731, 1000)
                self.assertEqual((self.brightness(a), self.brightness(b)), (33, 33))

    def test_sync_now_after_that_does_not_bring_the_earlier_change_back(self):
        a, b = self.apart(-60)
        self.brightness(b, 44)
        self.run_workers(((b, 0),), 700, 716)
        self.brightness(a, 33)
        self.run_workers(((a, -60),), 716, 731)
        with mock.patch.object(S.time, "time", return_value=self.T + 735):
            b.sync_now()
        self.run_workers(((b, 0), (a, -60)), 740, 1100)
        self.assertEqual((self.brightness(a), self.brightness(b)), (33, 33))

    def test_a_restart_with_nothing_changed_does_not_put_old_settings_over_newer_ones(self):
        a, b = self.apart(-60)
        start = self.brightness(a)
        self.brightness(b, 44)
        self.run_workers(((b, 0),), 700, 716)
        a = S.Syncer(a.home, Settings(a.home / "settings.json"), Alerts(), device="A")  # sends again 10 s after a start
        self.run_workers(((b, 0), (a, -60)), 716, 1000)
        self.assertEqual(self.brightness(b), 44)
        self.assertIn(self.brightness(a), (start, 44))

    def test_an_upgrade_with_nothing_changed_does_not_put_old_settings_over_newer_ones(self):
        strip = S._strip

        def older(settings):  # a version that doesn't know one of today's settings
            out = strip(settings)
            out["sources"].pop("codex", None)
            return out

        for carried in ({}, {"later_settings": {"sources": {"codex": False}}}):  # new here, or carried unread until now
            with self.subTest(carried=carried):
                self.setUp()
                with mock.patch.object(S, "__version__", "0.0.1"), mock.patch.object(S, "_strip", older):
                    a, b = self.apart(-60)
                a.cfg["carried"] = carried
                a._save()
                self.brightness(b, 44)
                self.run_workers(((b, 0),), 700, 716)
                a = S.Syncer(a.home, Settings(a.home / "settings.json"), Alerts(), device="A")
                a.adopt_carried()
                self.run_workers(((b, 0), (a, -60)), 716, 1000)
                self.assertEqual(self.brightness(b), 44)

    def test_a_forged_time_in_the_folder_moves_no_clock(self):
        a, b = self.apart(0)
        forged = json.loads(self.copy())
        forged["aad"]["updated"] = self.T + 10_000_000
        self.copy(json.dumps(forged))
        self.brightness(a, 33)
        self.run_workers(((a, 0),), 700, 716)
        self.assertLess(S.peek(self.copy())["updated"], self.T + 1000)

    def test_a_change_waits_while_the_copy_cannot_be_read(self):
        """Someone else's change may be in it: sending over it would undo that, unseen. It goes out once reading works."""
        a, b = self.apart(0)
        self.brightness(b, 44)
        self.run_workers(((b, 0),), 700, 716)
        before = self.copy()
        a.settings.update({"look": {"font_size": 20}})
        with mock.patch.object(S.FolderBackend, "read", side_effect=S.SyncError("can't read")):
            self.run_workers(((a, 0),), 716, 800)
            self.assertEqual(self.copy(), before)
            self.assertIn("Nothing is sent from here until", a.status()["last_error"])
            self.assertEqual(a.alerter.titles.count("Sync isn't working"), 1)
            with self.assertRaisesRegex(S.SyncError, "Nothing is sent from here until"):
                a.push()
        self.run_workers(((a, 0),), 800, 830)
        self.assertIsNone(a.status()["last_error"])
        self.run_workers(((b, 0), (a, 0)), 830, 1200)
        for s in (a, b):
            self.assertEqual((self.brightness(s), s.settings.data["look"]["font_size"]), (44, 20))

    # ----- a join that fails

    def test_a_join_that_cannot_write_leaves_the_settings_as_they_were(self):
        a, b = self.computer("a", "A"), self.computer("b", "B", setup=False)
        a.settings.update({"look": {"font_size": 20}, "sources": {"claude_code": True}})
        a.push()
        b.settings.update({"look": {"font_size": 13}, "sources": {"claude_code": False, "skip_dirs": ["client-work"]}})
        before, on_disk = b.settings.data, (b.home / "settings.json").read_text()

        def no_room(backend, text):
            b.settings.update({"look": {"density": "compact"}})  # the owner changes another setting while the join runs
            raise S.SyncError("can't write")

        with mock.patch.object(S.FolderBackend, "write", no_room), self.assertRaisesRegex(S.SyncError, "can't write"):
            b.setup("folder", PASS, path=str(self.folder))
        want = {**before, "look": {**before["look"], "density": "compact"}}
        self.assertEqual(b.settings.data, want)
        self.assertEqual(Settings(b.home / "settings.json").data, want)
        self.assertNotEqual((b.home / "settings.json").read_text(), on_disk)
        self.assertEqual((b.configured, b.alerter.titles), (False, []))
        b.setup("folder", PASS, path=str(self.folder))
        self.assertEqual(b.settings.data["look"]["font_size"], 20)
        self.assertIn("Settings arrived from 'A'", b.alerter.titles)

    def test_a_failed_join_that_cannot_put_the_settings_back_says_that_they_changed(self):
        a, b = self.computer("a", "A"), self.computer("b", "B", setup=False)
        self.brightness(a, 33)
        a.push()

        def full(backend, text):
            stop.start()
            raise S.SyncError("can't write")

        stop = mock.patch("lunete.settings.write_private", side_effect=OSError(28, "No space left on device"))
        self.addCleanup(mock.patch.stopall)
        with mock.patch.object(S.FolderBackend, "write", full), self.assertRaisesRegex(S.SyncError, "can't write"):
            b.setup("folder", PASS, path=str(self.folder))
        self.assertEqual(self.brightness(b), 33)
        self.assertEqual(b.alerter.titles, ["Settings arrived from 'A'"])

    def private_team(self):
        """A is in the team and switched reading Claude Code off; B isn't in it yet and still has the defaults."""
        a, b = self.computer("a", "A"), self.computer("b", "B", setup=False)
        a.settings.update({"sources": {"claude_code": False}, "usage": {"fresh_threshold": 450000}})
        a.push()
        return a, b

    def assertPrivate(self, *computers):
        for s in computers:
            self.assertEqual((s.settings.data["sources"]["claude_code"], s.settings.data["usage"]["fresh_threshold"]), (False, 450000))

    def answer_lost(self):
        """The next copy is saved, but this computer is told that it wasn't."""
        write = S.FolderBackend.write

        def lost(backend, text):
            write(backend, text)
            raise S.SyncError("the answer was lost")
        return mock.patch.object(S.FolderBackend, "write", lost)

    def test_a_join_tried_again_after_its_copy_was_written_leaves_the_teams_settings(self):
        a, b = self.private_team()
        with self.answer_lost(), self.assertRaisesRegex(S.SyncError, "answer was lost"):
            b.setup("folder", PASS, path=str(self.folder))
        self.assertTrue(b.settings.data["sources"]["claude_code"])  # its own again: it isn't in the team
        b.setup("folder", PASS, path=str(self.folder))
        self.assertEqual(b.cfg["device"], "B")  # not "B 2"
        a.pull()
        self.assertPrivate(a, b)
        a.disconnect()
        a.setup("folder", PASS, path=str(self.folder))
        self.assertEqual(a.cfg["device"], "A")

    def test_setting_up_again_that_fails_late_leaves_the_teams_settings(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        a.settings.update({"sources": {"claude_code": False}, "usage": {"fresh_threshold": 450000}})
        a.push()
        with self.answer_lost(), self.assertRaisesRegex(S.SyncError, "answer was lost"):
            b.setup("folder", PASS, path=str(self.folder))
        b.pull()
        b.settings.update({"look": {"font_size": 18}})
        b.sync_now()
        a.pull()
        self.assertPrivate(a, b)
        self.assertEqual(a.settings.data["look"]["font_size"], 18)

    def test_a_change_that_arrives_while_a_computer_joins_is_kept(self):
        a, b = self.private_team()
        derive = S.derive_key

        def meanwhile(*args):
            a.settings.update({"look": {"font_size": 18}})
            a.push()
            return derive(*args)
        with mock.patch.object(S, "derive_key", meanwhile), self.answer_lost(), self.assertRaises(S.SyncError):
            b.setup("folder", PASS, path=str(self.folder))
        self.assertNotEqual(b.settings.data["look"]["font_size"], 18)  # all of it is put back
        b.setup("folder", PASS, path=str(self.folder))
        a.pull()
        self.assertPrivate(a, b)
        self.assertEqual([s.settings.data["look"]["font_size"] for s in (a, b)], [18, 18])

    def test_a_change_that_waited_is_not_undone_by_this_computers_own_earlier_one(self):
        """B's first change is saved, but no answer comes. B changes it again, and can't send that for ten minutes. A, which
        changed something else, has passed the first one on meanwhile."""
        for first_retry_looks in (False, True):
            for restart in (False, True):
                with self.subTest(first_retry_looks=first_retry_looks, restart=restart):
                    self.setUp()
                    a, b = self.apart(0)
                    with mock.patch.object(S.time, "time", return_value=self.T + 700):
                        b.settings.update({"sources": {"claude_code": False}, "usage": {"fresh_threshold": 300000}})
                        with self.answer_lost(), self.assertRaises(S.SyncError):
                            b.push()
                        b.settings.update({"usage": {"fresh_threshold": 450000}})
                        b._note_changes()
                        if first_retry_looks:
                            with mock.patch.object(S.FolderBackend, "write", side_effect=S.SyncError("no")), self.assertRaises(S.SyncError):
                                b.push()
                    if restart:
                        b = S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B")
                    with mock.patch.object(S.time, "time", return_value=self.T + 720):
                        a.settings.update({"look": {"font_size": 18}})
                        a.sync_now()
                    with mock.patch.object(S.time, "time", return_value=self.T + 1400):
                        b.sync_now()
                        a.sync_now()
                    self.assertPrivate(a, b)
                    self.assertEqual(b.settings.data["look"]["font_size"], 18)

    # ----- settings saved, but not where they came from

    def stopped_between(self, fail):
        """A switches reading on, and B takes that; `fail` is how B's saves go. B starts again, and A switches it off."""
        a, b = self.computer("a", "A"), self.computer("b", "B")
        for on in (False, True):
            if on:
                b.pull()
            a.settings.update({"sources": {"claude_code": on}})
            a.sync_now()
        with fail, self.assertRaises((S.SyncError, OSError)):
            b.pull()
        b = S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B")
        a.settings.update({"sources": {"claude_code": False}})
        a.sync_now()
        b.sync_now()
        a.sync_now()
        self.assertEqual([s.settings.data["sources"]["claude_code"] for s in (a, b)], [False, False])

    def test_a_full_disk_while_settings_arrive_does_not_make_them_a_change_made_here(self):
        self.stopped_between(mock.patch.object(S, "write_private", side_effect=OSError(28, "No space left on device")))

    def test_a_stop_between_the_two_saves_does_not_make_what_arrived_a_change_made_here(self):
        real, saves = S.write_private, []

        def once(file, text):
            saves.append(file)
            if len(saves) > 1:
                raise OSError(28, "No space left on device")
            real(file, text)
        self.stopped_between(mock.patch.object(S, "write_private", once))
        self.assertEqual(len(saves), 2)

    # ----- a settings.json that is gone

    def without_its_file(self, b, forget=False):
        """B's settings.json is deleted, and B starts again. `forget`: sync.json is from 0.8.4, which kept no settings."""
        (b.home / "settings.json").unlink()
        if forget:
            cfg = json.loads((b.home / "sync.json").read_text())
            del cfg["base"]
            (b.home / "sync.json").write_text(json.dumps(cfg))
        return S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B")

    def test_a_deleted_settings_file_does_not_send_the_defaults(self):
        for forget, last in ((False, "a"), (False, "b"), (True, "a"), (True, "b")):
            for go in ("sync_now", "push", "worker"):
                with self.subTest(forget=forget, last=last, go=go):
                    self.setUp()
                    a, b = self.private_team()
                    b.setup("folder", PASS, path=str(self.folder))
                    (a if last == "a" else b).sync_now()  # who wrote the copy
                    b = self.without_its_file(b, forget)
                    self.assertEqual("Your settings were put back" in b.alerter.titles, not forget)
                    if go == "worker":
                        now = S.time.time()
                        self.tick(b, now)
                        self.tick(b, now + 20)
                    else:
                        getattr(b, go)()
                    a.sync_now()
                    self.assertPrivate(a, b)
                    self.assertPrivate(S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B"))

    def test_the_settings_last_synced_stay_when_sync_is_switched_off_after_the_file_was_deleted(self):
        a, b = self.private_team()
        b.setup("folder", PASS, path=str(self.folder))
        b = self.without_its_file(b)
        b.disconnect()
        self.assertPrivate(S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B"))

    # ----- a settings.json that can't be used

    def broken(self, text=None, **change):
        """Two computers with the same settings; then B's settings.json is edited by hand, and B starts again."""
        a, b = self.apart(0)
        a.settings.update({"sources": {"claude_code": False, "skip_dirs": ["client-work"]}, "look": {"font_size": 20}})
        self.run_workers(((a, 0), (b, 0)), 700, 1100)
        file = b.home / "settings.json"
        saved = file.read_text()
        file.write_text(text if text is not None else self.edited(saved, change))
        b = S.Syncer(b.home, Settings(file), Alerts(), device="B")
        return a, b, file, saved

    @staticmethod
    def edited(saved, change):
        data = json.loads(saved)
        for group, values in change.items():
            data[group].update(values)
        return json.dumps(data)

    def test_a_settings_file_that_cannot_be_read_sends_no_defaults(self):
        for what in ('{"version": 2,, "look": {}}', "[]", ""):
            with self.subTest(what):
                self.setUp()
                a, b, file, saved = self.broken(what)
                before = self.copy()
                self.assertIn("settings.json can't be read", b.status()["last_error"])  # `sync status`, with no Lunete running
                self.assertEqual(b.settings.data["sources"]["skip_dirs"], ["client-work"])  # as last synced, not the defaults
                self.assertFalse(b.settings.data["sources"]["claude_code"])
                self.run_workers(((b, 0),), 1100, 1800)
                self.assertEqual((self.copy(), file.read_text()), (before, what))
                self.assertIn("settings.json can't be read", b.status()["last_error"])
                self.assertEqual(b.alerter.titles, ["Sync isn't working"])
                for send in (b.sync_now, b.push, b.pull):
                    with self.assertRaisesRegex(S.SyncError, "settings.json can't be read"):
                        send()
                self.brightness(a, 33)
                self.run_workers(((a, 0), (b, 0)), 1800, 2200)
                file.write_text(saved)  # repaired by hand
                self.run_workers(((a, 0), (b, 0)), 2200, 2230)
                self.assertIsNone(b.status()["last_error"])
                self.assertEqual((self.brightness(b), b.settings.data["look"]["font_size"]), (33, 20))
                self.assertEqual((self.brightness(a), a.settings.data["look"]["font_size"]), (33, 20))

    def test_one_value_that_cannot_be_used_is_not_sent_as_its_default(self):
        a, b, file, _ = self.broken(look={"font_size": 500}, sources={"skip_dirs": "client-work"})
        before = self.copy()
        self.assertEqual((b.settings.data["look"]["font_size"], b.settings.data["sources"]["skip_dirs"]), (20, ["client-work"]))
        self.run_workers(((b, 0),), 1100, 1800)
        self.assertEqual(self.copy(), before)
        self.assertIn("look.font_size, sources.skip_dirs", b.status()["last_error"])

    def test_a_save_from_the_page_over_a_broken_file_sends_only_that_change(self):
        a, b, file, _ = self.broken("{")
        self.run_workers(((b, 0),), 1100, 1200)
        self.brightness(b, 33)
        self.run_workers(((b, 0), (a, 0)), 1200, 1900)
        self.assertIsNone(b.status()["last_error"])
        for s in (a, b):
            data = s.settings.data
            self.assertEqual((self.brightness(s), data["look"]["font_size"], data["sources"]["skip_dirs"]), (33, 20, ["client-work"]))

    def test_a_change_not_sent_yet_outlives_a_broken_file(self):
        a, b = self.apart(0)
        self.brightness(b, 33)
        self.tick(b, self.T + 700)  # noted, not sent
        file = b.home / "settings.json"
        file.write_text("{")
        b = S.Syncer(b.home, Settings(file), Alerts(), device="B")
        self.tick(b, self.T + 720)
        self.assertEqual(self.brightness(b), 33)
        b.settings.update({"look": {"font_size": 20}})
        self.run_workers(((b, 0), (a, 0)), 720, 1200)
        self.assertEqual((self.brightness(a), a.settings.data["look"]["font_size"]), (33, 20))

    def test_a_broken_settings_file_is_not_shared_by_setting_sync_up(self):
        b = self.computer("b", "B", setup=False)
        (b.home / "settings.json").write_text("{")
        b = S.Syncer(b.home, Settings(b.home / "settings.json"), Alerts(), device="B")
        with self.assertRaisesRegex(S.SyncError, "settings.json can't be read"):
            b.setup("folder", PASS, path=str(self.folder))
        self.assertEqual((list(self.folder.iterdir()), (b.home / "settings.json").read_text()), ([], "{"))

    # ----- a computer still on 0.8.3

    def codex(self, s, value=None):
        if value is not None:
            s.settings.update({"sources": {"codex": value}})
        return s.settings.data["sources"]["codex"]

    def sent(self, s):
        """The copy in the folder, opened."""
        return S.open_blob(base64.b64decode(s.cfg["key"]), self.copy())

    def write_copy(self, s, payload, device):
        header = S.peek(self.copy())
        self.copy(S.seal(base64.b64decode(s.cfg["key"]), header["salt"], device, payload, after=header["updated"], writer=device))

    def passed_on_by_083(self, s, brightness):
        """What 0.8.3 sends after taking the copy: its own settings (no codex), and every other key as it found it."""
        payload = self.sent(s)
        payload["settings"]["sources"].pop("codex", None)
        payload["settings"]["look"]["brightness"] = brightness
        self.write_copy(s, payload, "old-one")

    def test_every_setting_is_known_to_083_or_travels_beside_the_settings(self):
        def leaves(schema, path=()):
            for k, v in schema.items():
                if isinstance(v, dict):
                    yield from leaves(v, (*path, k))
                else:
                    yield (*path, k), (v[0], *v[2:])
        for path, spec in leaves(SCHEMA):
            if path in S.LATER or path in S.MACHINE_ONLY:
                continue
            with self.subTest(".".join(path)):
                self.assertEqual(spec, SCHEMA_083.get(".".join(path)),
                                 "0.8.3 refuses every synced setting over this one: list it in sync.LATER")
        self.assertEqual((VIEWS, DEPARTMENTS), (VIEWS_083, DEPARTMENTS_083), "0.8.3 refuses a list it doesn't know")

    def test_the_settings_in_a_copy_hold_only_what_083_knows(self):
        a = self.computer("a", "A")
        for value in (False, True):
            self.codex(a, value)
            a.push()
            payload = self.sent(a)
            self.assertNotIn("codex", payload["settings"]["sources"])
            self.assertNotIn("single_keys", payload["settings"]["layout"])
            self.assertEqual(payload["later_settings"], {"sources": {"codex": value}, "layout": {"single_keys": True}})

    def test_a_newer_setting_arrives_both_ways_also_back_to_its_default(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        for writer, reader, value in ((a, b, False), (a, b, True), (b, a, False), (b, a, True)):
            self.codex(writer, value)
            writer.push()
            self.assertTrue(reader.pull())
            self.assertIs(self.codex(reader), value)

    def test_a_newer_setting_survives_a_083_computer_in_the_middle(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        for value, brightness in ((False, 31), (True, 32)):
            self.codex(a, value)
            a.push()
            self.passed_on_by_083(a, brightness)
            self.assertTrue(b.pull())
            self.assertEqual((self.codex(b), self.brightness(b)), (value, brightness))

    def test_a_copy_with_the_setting_among_the_others_is_still_read(self):
        a = self.computer("a", "A")
        payload = self.sent(a)
        del payload["later_settings"]
        payload["settings"]["sources"]["codex"] = False
        self.write_copy(a, payload, "main")
        self.assertTrue(a.pull())
        self.assertIs(self.codex(a), False)
        payload["settings"]["sources"]["codex"] = True
        payload["later_settings"] = {"sources": {"codex": False}}  # carried along unread by that computer: stale
        self.write_copy(a, payload, "main")
        self.assertTrue(a.pull())
        self.assertIs(self.codex(a), True)

    def test_a_bad_value_beside_the_settings_is_refused_like_one_among_them(self):
        a = self.computer("a", "A")
        payload = self.sent(a)
        payload["later_settings"] = {"sources": {"codex": "no"}}
        payload["settings"]["look"]["brightness"] = 12
        self.write_copy(a, payload, "other")
        a.pull()
        self.assertEqual((self.codex(a), self.brightness(a)), (True, 50))
        self.assertEqual(a.alerter.titles[-1], "Settings from another computer couldn't be applied")

    def test_a_setting_newer_than_this_version_is_passed_on(self):
        a = self.computer("a", "A")
        payload = self.sent(a)
        payload["later_settings"]["sources"].update({"codex": False, "next_one": 7})
        payload["later_settings"]["another"] = {"thing": True}
        self.write_copy(a, payload, "newer")
        a.pull()
        self.assertIs(self.codex(a), False)
        self.assertNotIn("Settings from another computer couldn't be applied", a.alerter.titles)
        self.codex(a, True)
        a.push()
        self.assertEqual(self.sent(a)["later_settings"], {"sources": {"codex": True, "next_one": 7}, "another": {"thing": True},
                                                           "layout": {"single_keys": True}})

    def test_after_an_upgrade_from_083_what_it_carried_is_taken_up_and_not_overwritten(self):
        a = self.computer("a", "A")
        a.cfg["carried"] = {"later_settings": {"sources": {"codex": False}}}  # as 0.8.3 keeps it: unread
        a._save()
        a = S.Syncer(a.home, Settings(a.home / "settings.json"), Alerts(), device="A")
        a.adopt_carried()
        self.assertIs(self.codex(a), False)
        a.push()
        self.assertEqual(self.sent(a)["later_settings"], {"sources": {"codex": False}, "layout": {"single_keys": True}})
        self.codex(a, True)  # changed here: what was carried has no say any more
        a.push()
        a.adopt_carried()
        self.assertIs(self.codex(a), True)

    def test_setting_sync_up_again_keeps_the_name_and_this_computers_settings(self):
        a = self.computer("a", "laptop")
        self.computer("b", "desktop")
        a.pull()
        a.push()
        a.disconnect()
        self.brightness(a, 21)
        a.setup("folder", PASS, path=str(self.folder))
        self.assertEqual((a.cfg["device"], self.brightness(a)), ("laptop", 21))

    def test_a_copy_that_changes_nothing_raises_no_alert(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        b.alerter.titles.clear()
        a.pull()
        a.push()  # what a restart does
        self.assertTrue(b.pull())
        self.assertEqual(b.alerter.titles, [])
        self.brightness(a, 12)
        a.push()
        b.pull()
        self.assertEqual(b.alerter.titles, ["Settings arrived from 'A'"])

    def test_a_folder_that_is_away_is_an_error_until_it_is_back(self):
        a = self.computer("a", "A")
        t = a.cfg["last_pull"] or a.cfg["last_push"]
        self.folder.rename(self.root / "away")
        self.tick(a, t + 400)
        self.assertIn("is not a folder", a.status()["last_error"])
        (self.root / "away").rename(self.folder)
        self.tick(a, t + 405)
        self.assertIsNone(a.status()["last_error"])

    def test_a_push_that_keeps_failing_stays_an_error(self):
        a = self.computer("a", "A")
        t = a.cfg["last_push"]
        self.tick(a, t + 301)
        self.brightness(a, 44)
        seen = []
        with mock.patch.object(S.FolderBackend, "write", side_effect=S.SyncError("can't write")):
            for i in range(0, 60, 5):
                self.tick(a, t + 305 + i)
                seen.append(a.status()["last_error"])
        first = seen.index("can't write")
        self.assertEqual(set(seen[first:]), {"can't write"})
        for i in range(0, 20, 5):
            self.tick(a, t + 370 + i)
        self.assertIsNone(a.status()["last_error"])

    def test_a_setup_that_fails_sets_nothing_up(self):
        a = self.computer("a", "A", setup=False)
        with mock.patch.object(S.FolderBackend, "write", side_effect=S.SyncError("can't write")):
            with self.assertRaises(S.SyncError):
                a.setup("folder", PASS, path=str(self.folder))
        self.assertFalse(a.status()["configured"])
        a.setup("folder", PASS, path=str(self.folder))
        with mock.patch.object(S.FolderBackend, "write", side_effect=S.SyncError("can't write")):
            with self.assertRaises(S.SyncError):
                a.setup("folder", PASS, device="other", path=str(self.folder))
        self.assertEqual((a.status()["configured"], a.status()["device"]), (True, "A"))  # the sync it had goes on

    def test_a_damaged_configuration_never_stops_lunete_from_starting(self):
        h = self.root / "a"
        h.mkdir()
        for text in ("[]", '"x"', "5", '{"kind": "folder", "path": 5}', '{"kind": "folder", "path": "/tmp"}', "{", "[" * 100_000):
            (h / "sync.json").write_text(text)
            s = self.computer("a", "A", setup=False)
            s.tick()
            self.assertFalse(s.configured, text[:40])
            self.assertEqual(s.alerter.titles, ["Sync is off: its configuration can't be read"], text[:40])
            self.assertIn("sync.json", s.alerter.details[0])  # a full path would be masked

    def test_setup_says_what_is_wrong_with_the_folder_or_the_words_typed(self):
        a = self.computer("a", "A", setup=False)
        (self.folder / S.BLOB_NAME).write_bytes(b"\xff\xfe\x00not text")
        for kw, words in (({"path": str(self.folder)}, "isn't a Lunete sync copy"), ({"path": "~nobody-by-this-name/x"}, "is not a folder"),
                          ({"path": 5}, "is not a folder")):
            with self.assertRaisesRegex(S.SyncError, words):
                a.setup("folder", PASS, **kw)
        (self.folder / S.BLOB_NAME).unlink()
        with self.assertRaisesRegex(S.SyncError, "type it again"):
            a.setup("folder", "\ud800" * 10, path=str(self.folder))

    def test_a_folder_typed_without_its_full_path_is_kept_as_the_full_path(self):
        with mock.patch.object(S.os.path, "abspath", side_effect=lambda p: str(self.root / p)):
            s = self.computer("a", "A", setup=False)
            s.setup("folder", PASS, path="shared")
        self.assertEqual(json.loads((self.root / "a" / "sync.json").read_text())["path"], str(self.folder))


if __name__ == "__main__":
    unittest.main()
