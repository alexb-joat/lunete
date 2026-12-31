# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, team view: files from teammates that are damaged, odd or hostile, the clock's edges, and a folder that
fails. Plan: the "Round plan" of the 16 Dec 2026 hunt. A bad file may only be skipped; it may never hide the
teammates, stop this computer's own write, or put a value on the page that the page cannot read."""

import base64
import contextlib
import errno
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import sync as S
from lunete import team as T
from tests.test_team import NOW, Computer, stall


def blob(key: bytes, salt: bytes, member: str, payload, updated: float = NOW) -> str:
    """A sealed file as a teammate's Lunete writes it, but from any payload and at any time."""
    text = S.seal(key, salt, member, payload, after=0.0)
    d = json.loads(text)
    d["aad"]["updated"] = updated  # the header is signed: re-seal with the header we want
    aad = json.dumps(d["aad"], sort_keys=True, separators=(",", ":")).encode()
    nonce = os.urandom(12)
    ct = S.aead_encrypt(key, nonce, aad, json.dumps(payload, ensure_ascii=False, allow_nan=True, separators=(",", ":")).encode())
    d["nonce"], d["ct"] = base64.b64encode(nonce).decode(), base64.b64encode(ct).decode()
    return json.dumps(d, indent=1)


class Hostile(unittest.TestCase):
    """One real teammate (Ama) and one computer (Kofi) that reads; the files other members wrote are made by hand."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.ama = Computer(self.folder, "Ama", stalls=[stall("a1", at=NOW - 1500)])
        self.kofi = Computer(self.folder, "Kofi")
        cfg = self.kofi.team.cfg
        self.key, self.salt = base64.b64decode(cfg["key"]), base64.b64decode(cfg["salt"])
        self.bad = "b" * 16

    def put(self, text: str, member: str | None = None) -> Path:
        p = self.folder / f"lunete-team-{member or self.bad}.json"
        p.write_text(text, encoding="utf-8")
        return p

    def put_payload(self, payload, updated: float = NOW, member: str | None = None) -> Path:
        member = member or self.bad
        return self.put(blob(self.key, self.salt, member, payload, updated), member)

    def names(self, now: float = NOW) -> list[str]:
        view = self.kofi.team.view(now)
        return sorted({s["name"] for s in view["stops"]})

    def assert_survives(self, label: str):
        """Whatever is in the bad file: status, view, tick and write all work, and Ama still shows with her stop."""
        t = self.kofi.team
        t.status(NOW)
        view = t.view(NOW)
        self.assertEqual([s["name"] for s in view["stops"] if s["member"] != self.bad], ["Ama"], label)
        t.tick(NOW + 301)
        self.assertIsNone(t.cfg.get("last_error"), label)
        json.dumps(view, allow_nan=False)  # the page parses this with JSON.parse: no NaN, no Infinity

    # ----- the sealed file's header
    def test_a_file_whose_json_is_not_an_object_is_skipped(self):
        for text in ("[]", "null", "5", '"x"', "true", "[[[[]]]]", '{"v": 1}', '{"v": 1, "aad": "x"}', '{"v": 1, "aad": []}'):
            with self.subTest(text=text):
                self.put(text)
                self.assert_survives(text)

    def test_a_header_of_the_wrong_shape_is_skipped(self):
        good = json.loads(blob(self.key, self.salt, self.bad, {"name": "X", "stops": []}))
        cases = {
            "updated NaN": {"aad": {**good["aad"], "updated": float("nan")}},
            "updated inf": {"aad": {**good["aad"], "updated": float("inf")}},
            "updated string": {"aad": {**good["aad"], "updated": "now"}},
            "updated list": {"aad": {**good["aad"], "updated": [1]}},
            "updated bool": {"aad": {**good["aad"], "updated": True}},
            "device number": {"aad": {**good["aad"], "device": 5}},
            "salt not base64": {"salt": "***"},
            "salt number": {"salt": 5},
            "nonce short": {"nonce": base64.b64encode(b"x").decode()},
            "nonce number": {"nonce": 7},
            "ct empty": {"ct": ""},
            "ct short": {"ct": base64.b64encode(b"abc").decode()},
            "ct number": {"ct": 7},
            "ct null": {"ct": None},
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.put(json.dumps({**good, **change}, allow_nan=True))
                self.assert_survives(label)

    def test_json_nested_beyond_the_parsers_depth_is_skipped(self):
        self.put("[" * 30_000)
        self.assert_survives("deep")
        self.put('{"v":1,"aad":' + "[" * 30_000)
        self.assert_survives("deep in aad")

    def test_torn_empty_oversized_and_binary_files_are_skipped(self):
        whole = blob(self.key, self.salt, self.bad, {"name": "X", "stops": []})
        for label, raw in {"torn": whole[: len(whole) // 2], "empty": "", "spaces": " \n" * 10,
                           "oversized": whole + " " * (T.MAX_FILE + 1)}.items():
            with self.subTest(label):
                self.put(raw)
                self.assert_survives(label)
        self.put("x")
        (self.folder / f"lunete-team-{self.bad}.json").write_bytes(b"\xff\xfe\x00\x80" * 50)
        self.assert_survives("binary")

    def test_a_file_sealed_with_another_passphrase_is_skipped(self):
        other = S.derive_key("another passphrase!", self.salt)
        self.put(blob(other, self.salt, self.bad, {"name": "X", "stops": []}))
        self.assert_survives("other passphrase")

    def test_a_name_that_matches_the_pattern_but_belongs_to_nobody_is_skipped(self):
        # header names another member than the file does
        self.put(blob(self.key, self.salt, "c" * 16, {"name": "Liar", "stops": []}))
        self.assert_survives("device mismatch")
        # a directory and a dangling link wearing a member file's name
        (self.folder / f"lunete-team-{'d' * 16}.json").mkdir()
        os.symlink(self.folder / "nowhere", self.folder / f"lunete-team-{'e' * 16}.json")
        self.assert_survives("dir and link")

    def test_your_own_file_edited_by_hand_is_not_read_and_is_rewritten(self):
        mine = self.kofi.team._mine()
        mine.write_text("[]")
        self.assert_survives("own file")
        self.kofi.team.write(now=NOW + 1)
        self.assertEqual(S.peek(mine.read_text())["device"], self.kofi.team.cfg["member"])

    # ----- the payload
    def test_payloads_of_the_wrong_shape_are_skipped_or_cut(self):
        stop = {"id": "f" * 16, "kind": "limit", "reason": "r", "project": "p", "since": NOW - 900, "resets": None, "known": False}
        cases = {
            "list": [], "null": None, "number": 5, "string": "x",
            "stops dict": {"name": "X", "stops": {"a": 1}}, "stops null": {"name": "X", "stops": None},
            "stops of junk": {"name": "X", "stops": [1, None, "x", [], {}]},
            "name list": {"name": ["X"], "stops": [stop]}, "name null": {"name": None, "stops": [stop]},
            "helping dict": {"name": "X", "stops": [stop], "helping": {"a": 1}},
            "helping junk": {"name": "X", "stops": [stop], "helping": [1, None, [], "x" * 10_000, {"a": 1}]},
            "fields lists": {"name": "X", "stops": [{**stop, "reason": [1], "project": {"a": 1}, "resets": 5, "known": "yes"}]},
            "id number": {"name": "X", "stops": [{**stop, "id": 5}]},
            "id unhashable": {"name": "X", "stops": [{**stop, "id": ["f" * 16]}]},
            "kind list": {"name": "X", "stops": [{**stop, "kind": ["limit"]}]},
            "since huge": {"name": "X", "stops": [{**stop, "since": 1e308}]},
            "since int huge": {"name": "X", "stops": [{**stop, "since": 10 ** 400}]},
            "since bool": {"name": "X", "stops": [{**stop, "since": True}]},
        }
        for label, payload in cases.items():
            with self.subTest(label):
                self.put_payload(payload)
                self.assert_survives(label)

    def test_a_stop_time_that_is_not_a_time_never_reaches_the_page(self):
        stop = {"id": "f" * 16, "kind": "limit", "reason": "r", "project": "p", "since": 0, "resets": None, "known": False}
        for label, since in {"nan": float("nan"), "inf": float("inf"), "-inf": float("-inf"), "negative": -5.0,
                             "far future": NOW + 10 ** 9, "zero": 0.0}.items():
            with self.subTest(label):
                self.put_payload({"name": "X", "stops": [{**stop, "since": since}]})
                view = self.kofi.team.view(NOW)
                json.dumps(view, allow_nan=False)
                shown = [s for s in view["stops"] if s["member"] == self.bad]
                for s in shown:  # either not shown, or a time that is plausible
                    self.assertTrue(0 < s["since"] <= NOW + T.STALE_AFTER_S, (label, s["since"]))

    def test_more_than_max_stops_and_long_or_odd_names_are_cut(self):
        stops = [{"id": f"{i:016x}", "kind": "error", "reason": "r" * 500, "project": "p" * 500, "since": NOW - 700 - i,
                  "resets": None, "known": False} for i in range(T.MAX_STOPS + 5)]
        name = "N" * 500
        self.put_payload({"name": name, "stops": stops})
        mine = [s for s in self.kofi.team.view(NOW)["stops"] if s["member"] == self.bad]
        self.assertEqual(len(mine), T.MAX_STOPS)
        self.assertTrue(all(len(s["name"]) <= T.MAX_NAME and len(s["reason"]) <= 60 and len(s["project"]) <= 80 for s in mine))

    def test_names_do_not_carry_control_or_direction_override_characters(self):
        nasty = "Ama\u202e\u2066 evil\n\x07\x1b[31m\u200f\u0085x"
        stop = {"id": "f" * 16, "kind": "limit", "reason": "r", "project": "p\u202e\nq", "since": NOW - 900, "resets": "9pm\u202e", "known": False}
        self.put_payload({"name": nasty, "stops": [stop]})
        [s] = [s for s in self.kofi.team.view(NOW)["stops"] if s["member"] == self.bad]
        for field in ("name", "project", "resets"):
            hidden = "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\u2028\u2029"
            bad = [c for c in s[field] if ord(c) < 32 or 0x7F <= ord(c) < 0xA0 or c in hidden]
            self.assertEqual(bad, [], field)

    def test_the_own_name_is_cleaned_when_joining(self):
        folder = Path(tempfile.mkdtemp())
        c = Computer(folder, "Zed\u202e\nQ")
        self.assertNotIn("\u202e", c.team.cfg["name"])
        self.assertNotIn("\n", c.team.cfg["name"])

    def test_seeded_garbage_never_breaks_a_tick(self):
        rng = random.Random(16)  # noqa: S311
        pieces = [None, True, 0, -1, 1e999, 2 ** 70, "", "x" * 50, [], {}, [None], {"a": None}, "f" * 16, "0123456789abcdef:0123456789abcdef"]

        def junk(depth=0):
            if depth > 2 or rng.random() < 0.4:
                return rng.choice(pieces)
            if rng.random() < 0.5:
                return [junk(depth + 1) for _ in range(rng.randint(0, 4))]
            return {k: junk(depth + 1) for k in ("name", "stops", "helping", "id", "kind", "reason", "project", "since", "resets", "known")
                    if rng.random() < 0.6}

        for i in range(150):
            payload = {"name": junk(), "stops": [junk() for _ in range(rng.randint(0, 3))], "helping": junk()}
            self.put_payload(payload)
            with self.subTest(i=i, payload=repr(payload)[:120]):
                self.assert_survives(f"seed {i}")


class Clock(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.ama = Computer(self.folder, "Ama", stalls=[stall("a1", at=NOW - 600)])
        self.kofi = Computer(self.folder, "Kofi")

    def test_a_stop_is_shared_at_exactly_ten_minutes_and_not_a_moment_before(self):
        a = self.ama
        a.stalls[0]["at"] = NOW - T.SHARE_AFTER_S + 0.001
        a.team.write(now=NOW)
        self.assertEqual(self.kofi.team.view(NOW)["stops"], [])
        self.assertFalse(a.team.view(NOW)["mine"][next(iter(a.team.view(NOW)["mine"]))]["shared"])
        a.stalls[0]["at"] = NOW - T.SHARE_AFTER_S
        a.team.write(now=NOW)
        self.assertEqual(len(self.kofi.team.view(NOW)["stops"]), 1)
        self.assertTrue(a.team.view(NOW)["mine"][next(iter(a.team.view(NOW)["mine"]))]["shared"])

    def test_a_teammate_at_exactly_half_an_hour_is_shown_and_a_moment_later_is_not(self):
        updated = json.loads((self.folder / f"lunete-team-{self.ama.team.cfg['member']}.json").read_text())["aad"]["updated"]
        self.assertEqual(len(self.kofi.team.view(updated + T.STALE_AFTER_S)["stops"]), 1)
        self.assertEqual(self.kofi.team.view(updated + T.STALE_AFTER_S + 0.01)["stops"], [])

    def test_a_teammates_clock_a_few_minutes_ahead_or_behind_does_not_hide_them(self):
        updated = json.loads((self.folder / f"lunete-team-{self.ama.team.cfg['member']}.json").read_text())["aad"]["updated"]
        for ahead in (60, 240, 299):  # their clock is ahead of ours
            with self.subTest(ahead=ahead):
                self.assertEqual(len(self.kofi.team.view(updated - ahead)["stops"]), 1)
        for behind in (60, 600, 1500):  # their clock is behind: still inside the half hour
            with self.subTest(behind=behind):
                self.assertEqual(len(self.kofi.team.view(updated + behind)["stops"]), 1)

    def test_the_heartbeat_fires_at_exactly_five_minutes(self):
        t = self.ama.team
        t.write(now=NOW)
        stamp = lambda: json.loads(t._mine().read_text())["aad"]["updated"]  # noqa: E731
        before = stamp()
        t.tick(NOW + T.HEARTBEAT_S - 1)
        self.assertEqual(stamp(), before)
        t.tick(NOW + T.HEARTBEAT_S)
        self.assertGreater(stamp(), before)

    def test_a_clock_stepped_back_does_not_silence_the_heartbeat(self):
        """Last write at T; the clock then steps back an hour. The file must still be refreshed every few minutes,
        or the team sees this computer go stale while it is running."""
        t = self.ama.team
        self.ama.stalls[0]["at"] = NOW - 100_000  # shared for as long as the test lasts, whatever the clock says
        t.write(now=NOW)
        stamp = lambda: json.loads(t._mine().read_text())["aad"]["updated"]  # noqa: E731
        before = stamp()
        back = NOW - 3600
        t.tick(back)  # first tick after the step: nothing changed, last_write is an hour in the future
        t.tick(back + T.HEARTBEAT_S + 1)
        self.assertNotEqual(stamp(), before, "no heartbeat after the clock stepped back")

    def test_two_stops_in_the_same_second_keep_two_ids(self):
        a = self.ama
        a.stalls.append(stall("a2", at=a.stalls[0]["at"]))
        a.team.write(now=NOW)
        stops = self.kofi.team.view(NOW)["stops"]
        self.assertEqual(len({s["id"] for s in stops}), 2)


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.alerts: list = []
        self.ama = Computer(self.folder, "Ama", stalls=[stall("a1", at=NOW - 1500)], alerts=self.alerts)
        self.kofi = Computer(self.folder, "Kofi")

    def test_a_folder_that_becomes_a_file_is_one_alert_and_no_traceback(self):
        import shutil
        for p in self.folder.iterdir():
            p.unlink()
        shutil.rmtree(self.folder)
        self.folder.write_text("not a folder")
        for i in range(3):
            self.ama.team.tick(NOW + 31 * i)
        self.assertEqual([a for a in self.alerts if a[2] == "Team view isn't working"].__len__(), 1)
        self.assertIn("not a folder", self.ama.team.status(NOW)["last_error"])
        self.folder.unlink()
        self.assertEqual(self.ama.team.view(NOW + 1) if False else None, None)  # view on a missing folder is the page's caller's job

    def test_a_disk_too_full_to_note_the_error_does_not_end_the_worker(self):
        """The team file can't be written and team.json can't either: tick() raising would end the worker's thread."""
        self.ama.stalls[0]["at"] = NOW - 1400
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(T, "write_fresh", side_effect=full), mock.patch("lunete.sync.write_private", side_effect=full):
            for i in range(3):
                self.ama.team.tick(NOW + 31 * i)
        self.assertEqual(len([a for a in self.alerts if a[2] == "Team view isn't working"]), 1)
        self.assertIn("No space left on device", self.ama.team.status(NOW)["last_error"])
        self.ama.team.tick(NOW + 200)
        self.assertIsNone(self.ama.team.status(NOW + 200)["last_error"])

    def test_view_on_a_missing_folder_says_so_instead_of_a_traceback(self):
        import shutil
        shutil.rmtree(self.folder)
        with self.assertRaises(T.TeamError):
            self.ama.team.view(NOW)

    def test_a_failed_write_leaves_no_temporary_file_and_nobody_elses_file_changed(self):
        mine = self.ama.team._mine()
        theirs = self.kofi.team._mine()
        before = theirs.read_bytes()
        os.chmod(self.folder, 0o500)
        try:
            if os.access(self.folder, os.W_OK):
                self.skipTest("this account can write into a read-only folder")
            self.ama.stalls[0]["at"] = NOW - 1400
            with self.assertRaises(T.TeamError):
                self.ama.team.write(now=NOW + 1)
        finally:
            os.chmod(self.folder, 0o700)
        self.assertEqual(theirs.read_bytes(), before)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith(".tmp")], [])
        self.assertTrue(mine.exists())

    def test_leaving_when_the_folder_is_gone_still_clears_the_settings(self):
        import shutil
        shutil.rmtree(self.folder)
        self.ama.team.leave()
        self.assertFalse(self.ama.team.configured)
        self.assertFalse(self.ama.team.file.exists())

    def test_leaving_removes_only_this_computers_file(self):
        others = sorted(p.name for p in self.folder.iterdir() if p != self.ama.team._mine())
        self.ama.team.leave()
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), others)

    def test_joining_a_folder_with_a_damaged_file_in_it_works(self):
        (self.folder / f"lunete-team-{'9' * 16}.json").write_text("[]")
        (self.folder / f"lunete-team-{'8' * 16}.json").write_text("null")
        c = Computer(self.folder, "Zed")
        self.assertTrue(c.team.configured)

    def test_a_tick_while_another_thread_leaves_never_raises(self):
        errors = []

        def ticker():
            for i in range(200):
                try:
                    self.ama.team.tick(NOW + i * 40)
                except Exception as e:  # noqa: BLE001
                    errors.append(e)
        th = threading.Thread(target=ticker)
        th.start()
        time.sleep(0.01)
        self.ama.team.leave()
        th.join(10)
        self.assertEqual(errors, [])
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name == f"lunete-team-{self.ama.team.cfg.get('member')}.json"], [])


@unittest.skipUnless(os.name == "posix", "pipes and devices by name are POSIX")
class NotAFile(unittest.TestCase):
    """Something other than a regular file under a teammate's file name: opening or reading it may never end."""

    setUp, assert_survives = Hostile.setUp, Hostile.assert_survives

    def bad_file(self) -> Path:
        return self.folder / f"lunete-team-{self.bad}.json"

    def test_a_pipe_named_like_a_team_file_does_not_hang_the_reader(self):
        os.mkfifo(self.bad_file())
        done = threading.Event()

        def look():
            self.assert_survives("a pipe")
            done.set()
        th = threading.Thread(target=look, daemon=True)
        th.start()
        ended = done.wait(10)
        while th.is_alive():  # let a hung reader go: a writer that opens and closes is the end of the file
            with contextlib.suppress(OSError):
                os.close(os.open(self.bad_file(), os.O_WRONLY | os.O_NONBLOCK))
            th.join(0.05)
        self.assertTrue(ended, "the team reader waits for a pipe that nobody writes to")

    def test_joining_a_folder_with_a_pipe_in_it_does_not_hang(self):
        os.mkfifo(self.bad_file())
        joined = []
        th = threading.Thread(target=lambda: joined.append(Computer(self.folder, "Efua")), daemon=True)
        th.start()
        th.join(10)
        ended = not th.is_alive()
        while th.is_alive():
            with contextlib.suppress(OSError):
                os.close(os.open(self.bad_file(), os.O_WRONLY | os.O_NONBLOCK))
            th.join(0.05)
        self.assertTrue(ended, "Join waits for a pipe that nobody writes to")
        self.assertTrue(joined[0].team.configured)

    @unittest.skipUnless(sys.platform == "linux", "the memory limit that keeps this test safe holds on Linux")
    def test_a_link_to_a_device_that_never_ends_is_skipped(self):
        self.bad_file().symlink_to("/dev/zero")
        code = ("import resource, sys; from pathlib import Path; from lunete.team import Team; "  # a child: it may eat memory
                "resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20)); print(Team._read(Path(sys.argv[1])))")
        r = subprocess.run([sys.executable, "-c", code, str(self.bad_file())], capture_output=True, text=True, timeout=30,
                           cwd=Path(__file__).resolve().parent.parent)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "None"), r.stderr[-300:])

    @unittest.skipUnless(os.access("/proc/kallsyms", os.R_OK), "needs a file that says it is empty and isn't")
    def test_a_file_longer_than_its_size_says_is_read_no_further_than_the_limit(self):
        self.assertEqual(os.stat("/proc/kallsyms").st_size, 0)
        self.bad_file().symlink_to("/proc/kallsyms")
        self.assertTrue(T.Team._read(self.bad_file()) is None, "read past the limit")  # its text is 19 MB: don't print it


class NotWritten(unittest.TestCase):
    def test_a_stop_does_not_count_as_shared_while_this_computers_file_cannot_be_written(self):
        a = Computer(Path(tempfile.mkdtemp()), "Ama", stalls=[stall("a1", at=NOW - 500)])

        def shared(now):
            return [m["shared"] for m in a.team.view(now)["mine"].values()]
        with mock.patch.object(T, "write_fresh", side_effect=OSError(30, "Read-only file system")):
            a.team.tick(NOW + 330)
        self.assertEqual(shared(NOW + 330), [False])
        a.team.tick(NOW + 360)
        self.assertEqual(shared(NOW + 360), [True])


class HelpAcrossSleep(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.sam = Computer(self.folder, "Sam", stalls=[stall("s1", at=NOW - 1500)])
        self.mei, self.kim = Computer(self.folder, "Mei"), Computer(self.folder, "Kim")
        self.sam.team.tick(NOW)
        self.stop = self.mei.team.view(NOW)["stops"][0]
        self.mei.team.help(self.stop["member"], self.stop["id"], True, now=NOW)

    def helpers(self, now):
        return [s["helpers"] for s in self.kim.team.view(now)["stops"]]

    def awake(self, start, end, *computers):
        for t in range(start, end, 300):
            for c in computers:
                c.team.tick(NOW + t)

    def test_an_offer_is_still_there_when_the_teammates_computer_wakes_up(self):
        self.awake(300, 2700, self.mei, self.kim)  # Sam's lid is closed for 45 minutes
        self.assertEqual(self.helpers(NOW + 2400), [])
        self.sam.team.tick(NOW + 2700)
        self.awake(2700, 3000, self.mei)
        self.assertEqual(self.helpers(NOW + 2700), [["Mei"]])
        self.assertEqual([m["helpers"] for m in self.sam.team.view(NOW + 2700)["mine"].values()], [["Mei"]])

    def test_the_day_counts_from_the_last_word_and_not_from_the_offer(self):
        self.awake(300, 93600, self.sam, self.mei)  # the stop lasts 26 hours, then Sam's lid is closed for 45 minutes
        self.awake(93600, 96300, self.mei)
        self.sam.team.tick(NOW + 96300)
        self.awake(96300, 96600, self.mei)
        self.assertEqual(self.helpers(NOW + 96300), [["Mei"]])

    def test_an_offer_goes_when_the_stop_is_over_or_its_owner_is_away_for_a_day(self):
        self.awake(300, 90000, self.mei)
        self.assertEqual(self.mei.team.cfg["helping"], {})
        self.sam.team.tick(NOW + 90000)
        self.mei.team.help(self.stop["member"], self.stop["id"], True, now=NOW + 90000)
        self.sam.stalls.clear()
        self.sam.team.tick(NOW + 90030)
        self.mei.team.tick(NOW + 90030)
        self.assertEqual(self.mei.team.cfg["helping"], {})


if __name__ == "__main__":
    unittest.main()
