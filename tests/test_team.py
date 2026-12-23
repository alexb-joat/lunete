# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The team view: each computer shares its stopped agents through a shared folder, sealed with a team passphrase, and
teammates offer help (lunete/team.py)."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate as G
from lunete import server
from lunete import sync as S
from lunete import team as T
from lunete.auth import Owner, issue_pair_code
from lunete.server import Hub, serve
from lunete.settings import Settings
from tests.test_gate import free_port

NOW = 4_000_000_000.0  # in 2096: a file is stamped with the later of this and the real time, so it has to stay ahead
PASS = "correct horse battery"


def stall(session="sess-1", at=NOW - 1500, kind="usage_limit_reached", cwd="/home/kofi/work/lunete-docs", resets="9:10pm (Europe/Belgrade)"):
    """One item as ClaudeCodeWatcher.waiting_stalls lists it."""
    return {"session": session, "worktree": None, "cwd": cwd, "kind": kind, "reason": "usage limit reached",
            "detail": "You've hit your 5-hour limit · resets 9:10pm · token sk-secret", "resets": resets, "at": at}


def prompt(session="sess-2", at=NOW - 720, cwd="/home/kofi/work/billing-api"):
    """One item as ClaudeCodeWatcher.waiting_permissions lists it."""
    return {"session": session, "worktree": None, "cwd": cwd, "message": "Claude needs your permission to use Bash", "at": at}


class Computer:
    """One person's Lunete: its own home, its own stops."""

    def __init__(self, folder: Path, name: str, stalls=(), prompts=(), passphrase=PASS, hide=False, alerts=None):
        self.home = Path(tempfile.mkdtemp())
        self.stalls, self.prompts = list(stalls), list(prompts)
        self.alerts = alerts if alerts is not None else []
        self.team = T.Team(self.home, stalls=lambda **_: self.stalls, permissions=lambda **_: self.prompts, alerter=self)
        self.team.setup(str(folder), passphrase, name, hide_project=hide, now=NOW, new_team=True)

    def raise_(self, severity, source, title, detail="", fingerprint=None, expected=True, data=None):
        self.alerts.append((severity, source, title))


class TeamFolder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())

    def files(self):
        return sorted(p.name for p in self.folder.iterdir() if p.name.startswith("lunete-team-") and p.suffix == ".json")

    def test_joining_writes_one_sealed_file_whose_name_and_header_carry_no_person(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        files = self.files()
        self.assertEqual(len(files), 1)
        text = (self.folder / files[0]).read_text()
        self.assertNotIn("Kofi", text)
        self.assertNotIn("Kofi", files[0])
        self.assertEqual(S.peek(text)["device"], kofi.team.cfg["member"])
        if os.name == "posix":  # Windows has no mode bits: the folder's access list under the user's profile keeps it yours
            self.assertEqual(oct(os.stat(kofi.home / "team.json").st_mode & 0o777), "0o600")
        self.assertEqual(kofi.team.status()["configured"], True)
        self.assertEqual(kofi.alerts[-1][:2], ("info", "sync"))

    @unittest.skipUnless(os.name == "posix", "symlinks need a right of their own on Windows")
    def test_a_link_left_where_the_file_is_first_written_is_not_followed(self):
        kofi = Computer(self.folder, "Kofi")
        mine = self.folder / self.files()[0]
        other = Path(tempfile.mkdtemp()) / "notes.txt"
        other.write_text("keep me")
        (self.folder / f".{mine.name}.tmp").symlink_to(other)  # whoever shares the folder can leave one there
        self.assertTrue(kofi.team.write(now=NOW + 60))
        self.assertEqual(other.read_text(), "keep me")
        self.assertFalse(mine.is_symlink())

    def test_a_folder_with_no_team_file_is_not_joined_until_a_new_team_is_confirmed(self):
        ana = T.Team(Path(tempfile.mkdtemp()))
        self.assertEqual(ana.setup(str(self.folder), PASS, "Ana"), {"configured": False, "needs": "new_team"})
        self.assertEqual((list(self.folder.iterdir()), ana.configured), ([], False))
        self.assertEqual(ana.setup(str(self.folder), PASS, "Ana", new_team=True)["configured"], True)
        ben = T.Team(Path(tempfile.mkdtemp()))  # a teammate's file is there: no question
        self.assertEqual(ben.setup(str(self.folder), PASS, "Ben")["configured"], True)

    def test_a_join_whose_write_fails_leaves_the_team_as_it_was(self):
        kofi = Computer(self.folder, "Kofi")
        other, fresh = Path(tempfile.mkdtemp()), T.Team(Path(tempfile.mkdtemp()))
        before, mine, saved = dict(kofi.team.cfg), self.files(), (kofi.home / "team.json").read_text()

        def fail(*a, **k):
            raise OSError(28, "No space left on device")

        for target in ((T.os, "replace"), (T, "write_private")):  # the team folder, then this computer's settings
            for team in (kofi.team, fresh):
                with mock.patch.object(*target, fail), self.assertRaisesRegex(T.TeamError, "No space left"):
                    team.setup(str(other), PASS, "Kofi", new_team=True)
                self.assertEqual(list(other.iterdir()), [])
            self.assertEqual((kofi.team.cfg, self.files(), (kofi.home / "team.json").read_text()), (before, mine, saved))
            self.assertEqual((fresh.cfg, fresh.file.exists()), ({}, False))

    def test_a_folder_under_a_home_that_does_not_exist_is_a_team_error(self):
        with self.assertRaisesRegex(T.TeamError, "is not a folder"):
            T.Team(Path(tempfile.mkdtemp())).setup("~no-such-user-lunete/team", PASS, "Ana")

    def test_a_folder_whose_team_files_cannot_be_read_is_not_joined_until_a_new_team_is_confirmed(self):
        (self.folder / "lunete-team-0123456789abcdef.json").write_text("")  # created, not arrived yet
        (self.folder / "lunete-team-fedcba9876543210.json").write_text('{"v": 1, "aad"')
        ana = T.Team(Path(tempfile.mkdtemp()))
        self.assertEqual(ana.setup(str(self.folder), PASS, "Ana"), {"configured": False, "needs": "new_team", "unreadable": 2})
        self.assertEqual(len(self.files()), 2)
        self.assertEqual(ana.setup(str(self.folder), PASS, "Ana", new_team=True)["configured"], True)

    def test_a_second_computer_joins_with_the_passphrase_and_a_wrong_or_short_one_is_refused(self):
        Computer(self.folder, "Kofi")
        Computer(self.folder, "Mei")
        self.assertEqual(len(self.files()), 2)
        with self.assertRaisesRegex(T.TeamError, "wrong passphrase"):
            Computer(self.folder, "Ana", passphrase="not the team's one")
        with self.assertRaisesRegex(T.TeamError, "8 characters"):
            Computer(self.folder, "Ana", passphrase="short")
        with self.assertRaisesRegex(T.TeamError, "not a folder"):
            T.Team(Path(tempfile.mkdtemp())).setup(str(self.folder / "missing"), PASS, "Ana")
        with self.assertRaisesRegex(T.TeamError, "name"):
            T.Team(Path(tempfile.mkdtemp())).setup(str(self.folder), PASS, "  ")
        self.assertEqual(len(self.files()), 2)

    def test_a_name_a_teammate_already_uses_is_refused_but_an_existing_pair_keeps_working(self):
        ana = Computer(self.folder, "Ana")
        other = T.Team(Path(tempfile.mkdtemp()))
        for name in ("Ana", "  aNA "):
            with self.assertRaisesRegex(T.TeamError, "already uses the name"):
                other.setup(str(self.folder), PASS, name, now=NOW)
        self.assertEqual((other.configured, len(list(self.folder.glob("lunete-team-*.json")))), (False, 1))
        self.assertEqual(other.setup(str(self.folder), PASS, "Ana K.", now=NOW)["configured"], True)
        self.assertEqual(ana.team.setup(str(self.folder), PASS, "Ana", now=NOW)["name"], "Ana")  # this computer, joining again
        other.cfg["name"] = "Ana"  # a pair that already shares a name
        other.write(now=NOW)
        self.assertEqual([m["name"] for m in ana.team.members(now=NOW)["members"]], ["Ana"])

    def test_a_stop_reaches_the_team_after_ten_minutes_with_only_the_agreed_fields(self):
        young = stall(session="sess-young", at=NOW - 300)
        kofi = Computer(self.folder, "Kofi", stalls=[stall(), young], prompts=[prompt()])
        mei = Computer(self.folder, "Mei")
        kofi.team.write(now=NOW)
        stops = mei.team.view(now=NOW)["stops"]
        self.assertEqual(len(stops), 2)  # the five-minute-old stop stays home
        by_kind = {s["kind"]: s for s in stops}
        limit, perm = by_kind["limit"], by_kind["permission"]
        self.assertEqual((limit["name"], limit["project"], limit["since"], limit["resets"]),
                         ("Kofi", "lunete-docs", NOW - 1500, "9:10pm (Europe/Belgrade)"))
        self.assertEqual((perm["project"], perm["since"], perm["resets"]), ("billing-api", NOW - 720, None))
        # In the file itself: no paths, sessions, messages or error text, only the agreed fields.
        plain = S.open_blob(mei.team.key(), (self.folder / f"lunete-team-{kofi.team.cfg['member']}.json").read_text())
        self.assertEqual(set(plain), {"name", "stops", "helping"})
        self.assertEqual({k for s in plain["stops"] for k in s}, {"id", "kind", "reason", "project", "since", "resets", "known"})
        flat = json.dumps(plain)
        for never in ("/home/kofi", "sess-1", "sess-2", "sk-secret", "permission to use Bash", "5-hour"):
            self.assertNotIn(never, flat)

    def test_a_name_held_by_an_old_file_says_which_file_it_is(self):
        # Left while the folder was away, or Lunete installed again: the file in the way is this person's own.
        Computer(self.folder, "Ana")
        name = next(self.folder.glob("lunete-team-*.json")).name
        for later, named in ((60, False), (T.STALE_AFTER_S + 60, True)):
            with self.subTest(later=later), self.assertRaises(T.NameTaken) as e:
                T.Team(Path(tempfile.mkdtemp())).setup(str(self.folder), PASS, "Ana", now=NOW + later)
            self.assertEqual(name in str(e.exception), named, e.exception)

    def test_project_names_can_be_hidden(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()], hide=True)
        mei = Computer(self.folder, "Mei")
        kofi.team.write(now=NOW)
        self.assertIsNone(mei.team.view(now=NOW)["stops"][0]["project"])
        kofi.team.set_hide(False, now=NOW)
        self.assertEqual(mei.team.view(now=NOW)["stops"][0]["project"], "lunete-docs")

    def test_your_own_stops_are_not_in_your_team_list_but_carry_their_team_note(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall(), stall(session="sess-young", at=NOW - 60)])
        view = kofi.team.view(now=NOW)
        self.assertEqual(view["stops"], [])
        old, young = T.stop_id("sess-1", NOW - 1500), T.stop_id("sess-young", NOW - 60)
        self.assertEqual(view["mine"][old], {"shared": True, "from": NOW - 1500 + T.SHARE_AFTER_S, "known": False, "helpers": []})
        self.assertEqual(view["mine"][young]["shared"], False)
        self.assertEqual(view["mine"][young]["from"], NOW - 60 + T.SHARE_AFTER_S)

    def test_an_offer_of_help_reaches_the_owner_and_everyone_else_and_can_be_taken_back(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        mei, ana = Computer(self.folder, "Mei"), Computer(self.folder, "Ana")
        kofi.team.write(now=NOW)
        stop = mei.team.view(now=NOW)["stops"][0]
        self.assertEqual((stop["helpers"], stop["helping"]), ([], False))
        mei.team.help(stop["member"], stop["id"], True, now=NOW)
        self.assertEqual(ana.team.view(now=NOW)["stops"][0]["helpers"], ["Mei"])
        mine = mei.team.view(now=NOW)["stops"][0]
        self.assertEqual((mine["helpers"], mine["helping"]), ([], True))  # you are "You're helping", not a name
        self.assertEqual(kofi.team.view(now=NOW)["mine"][stop["id"]]["helpers"], ["Mei"])
        mei.team.help(stop["member"], stop["id"], False, now=NOW)
        self.assertEqual(kofi.team.view(now=NOW)["mine"][stop["id"]]["helpers"], [])

    def test_i_know_travels_with_the_stop_and_is_dropped_when_the_stop_ends(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        mei = Computer(self.folder, "Mei")
        sid = T.stop_id("sess-1", NOW - 1500)
        kofi.team.know(sid, True, now=NOW)
        self.assertEqual(mei.team.view(now=NOW)["stops"][0]["known"], True)
        self.assertEqual(kofi.team.view(now=NOW)["mine"][sid]["known"], True)
        kofi.stalls = []  # the session moved on
        kofi.team.write(now=NOW + 5)
        self.assertEqual(mei.team.view(now=NOW + 5)["stops"], [])
        self.assertEqual(kofi.team.cfg["known"], {})
        with self.assertRaisesRegex(T.TeamError, "no longer"):
            kofi.team.know(sid, True, now=NOW + 5)

    def test_an_offer_for_a_stop_that_ended_is_dropped(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        mei = Computer(self.folder, "Mei")
        stop = mei.team.view(now=NOW)["stops"][0]
        mei.team.help(stop["member"], stop["id"], True, now=NOW)
        kofi.stalls = []
        kofi.team.write(now=NOW + 5)
        mei.team.write(now=NOW + 5)
        self.assertEqual(mei.team.cfg["helping"], {})
        with self.assertRaisesRegex(T.TeamError, "no longer"):
            mei.team.help(stop["member"], stop["id"], True, now=NOW + 5)

    def test_a_computer_not_heard_from_for_half_an_hour_is_not_shown(self):
        Computer(self.folder, "Kofi", stalls=[stall()])
        mei = Computer(self.folder, "Mei")
        self.assertEqual(len(mei.team.view(now=NOW + T.STALE_AFTER_S - 1)["stops"]), 1)
        self.assertEqual(mei.team.view(now=NOW + T.STALE_AFTER_S + 1)["stops"], [])

    def test_a_teammate_whose_clock_is_ahead_is_counted_and_named_only_with_the_team_key(self):
        kofi = Computer(self.folder, "Kofi")
        mei, ana = Computer(self.folder, "Mei"), Computer(self.folder, "Ana")
        stranger = Computer(Path(tempfile.mkdtemp()), "Eve", passphrase="another passphrase")
        mei.team.write(now=NOW + T.CLOCK_SKEW_S + 3600)
        ana.team.write(now=NOW - T.STALE_AFTER_S - 60)  # old: she may simply be away
        stranger.team.write(now=NOW + 7200)
        stranger.team._mine().rename(self.folder / stranger.team._mine().name)
        status = kofi.team.status(now=NOW)
        self.assertEqual((status["clock_ahead"], status["teammates"]), (["Mei"], 0))
        mei.team.write(now=NOW + T.CLOCK_SKEW_S - 1)
        self.assertEqual(kofi.team.status(now=NOW)["clock_ahead"], [])

    def behind(self, team, writer, at, ahead=3600):
        """`writer` writes at `at` by its own clock; `team`, whose clock is `ahead` seconds further, looks then."""
        if writer:
            writer.team.write(now=at)
        return team.team.status(now=at + ahead)["clock_behind"]

    def test_a_teammate_whose_old_looking_file_keeps_changing_is_named_because_a_clock_is_wrong(self):
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        self.assertEqual(self.behind(kofi, mei, NOW), [])
        self.assertEqual(self.behind(kofi, mei, NOW + 300), [])  # one change may be a file that arrived late
        self.assertEqual(self.behind(kofi, mei, NOW + 600), ["Mei"])
        self.assertEqual(self.behind(kofi, None, NOW + 900), ["Mei"])  # between two heartbeats
        self.assertEqual(self.behind(kofi, None, NOW + 600 + T.MOVED_WITHIN_S + 1), [])  # it stopped changing: off
        self.assertEqual(self.behind(kofi, mei, NOW + 2000), [])
        self.assertEqual(self.behind(kofi, mei, NOW + 2300), ["Mei"])
        self.assertEqual(self.behind(kofi, mei, NOW + 2600, ahead=0), [])  # a fresh file: the clocks agree again
        self.assertEqual(self.behind(kofi, mei, NOW + 2900), [])

    def test_an_absent_teammate_is_never_reported_as_a_wrong_clock(self):
        kofi, mei = Computer(self.folder, "Kofi"), Computer(self.folder, "Mei")
        mei.team.write(now=NOW)
        for later in (3600, 3900, 4200, 86400):  # a file that stops changing
            self.assertEqual(kofi.team.status(now=NOW + later)["clock_behind"], [])
        for day in (1, 2, 3):  # her last file of each evening, arriving the next morning
            self.assertEqual(self.behind(kofi, mei, NOW + day * 86400, ahead=40000), [])
        for at in (NOW + 400_000, NOW + 400_010, NOW + 400_020):  # several writes within a minute are one change
            self.assertEqual(self.behind(kofi, mei, at), [])

    def test_a_file_the_team_key_does_not_open_is_never_named_for_its_clock(self):
        kofi = Computer(self.folder, "Kofi")
        stranger = Computer(Path(tempfile.mkdtemp()), "Eve", passphrase="another passphrase")
        for at in (NOW, NOW + 300, NOW + 600):
            stranger.team.write(now=at)
            (self.folder / stranger.team._mine().name).write_bytes(stranger.team._mine().read_bytes())
            self.assertEqual(kofi.team.status(now=at + 3600)["clock_behind"], [])

    def test_damaged_foreign_oversized_and_misnamed_files_are_skipped(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        mei = Computer(self.folder, "Mei")
        (self.folder / "lunete-team-00000000deadbeef.json").write_text("not a copy")
        other = os.urandom(16)
        (self.folder / "lunete-team-1111111111111111.json").write_text(
            S.seal(S.derive_key("another team's phrase", other), other, "1111111111111111", {"name": "X", "stops": [], "helping": []}))
        # Kofi's sealed file copied under another member's name: its header still names Kofi.
        (self.folder / "lunete-team-2222222222222222.json").write_text(
            (self.folder / f"lunete-team-{kofi.team.cfg['member']}.json").read_text())
        (self.folder / "lunete-team-3333333333333333.json").write_text(" " * (T.MAX_FILE + 1))
        self.assertEqual([s["name"] for s in mei.team.view(now=NOW)["stops"]], ["Kofi"])

    def test_fields_from_a_teammate_are_cut_and_checked(self):
        mei = Computer(self.folder, "Mei")
        member = "4444444444444444"
        stops = [{"id": "a" * 16, "kind": "limit", "reason": "r" * 500, "project": "p" * 500, "since": NOW - 900,
                  "resets": "x" * 500, "known": "yes"},
                 {"id": "not hex", "kind": "limit", "reason": "", "project": None, "since": NOW, "resets": None, "known": False},
                 {"id": "b" * 16, "kind": "rm -rf", "reason": "", "project": None, "since": NOW, "resets": None, "known": False}]
        (self.folder / f"lunete-team-{member}.json").write_text(
            S.seal(mei.team.key(), mei.team.salt(), member, {"name": "N" * 500, "stops": stops * 20, "helping": ["junk"] * 500}, after=NOW))
        got = mei.team.view(now=NOW)["stops"]
        self.assertEqual(len(got), 1)  # the same id twenty times is one stop; a bad id or kind is dropped
        s = got[0]
        self.assertEqual((len(s["name"]), len(s["reason"]), len(s["project"]), len(s["resets"]), s["known"]),
                         (T.MAX_NAME, 60, 80, 60, False))

    def test_leaving_removes_this_computers_file_and_its_settings(self):
        kofi = Computer(self.folder, "Kofi", stalls=[stall()])
        mei = Computer(self.folder, "Mei")
        kofi.team.leave()
        self.assertEqual(len(self.files()), 1)
        self.assertFalse((kofi.home / "team.json").exists())
        self.assertEqual(kofi.team.status()["configured"], False)
        self.assertEqual(mei.team.view(now=NOW)["stops"], [])
        self.assertEqual(kofi.alerts[-1][:2], ("info", "sync"))

    def test_the_worker_writes_when_something_changed_and_every_few_minutes_anyway(self):
        kofi = Computer(self.folder, "Kofi")
        f = self.folder / f"lunete-team-{kofi.team.cfg['member']}.json"
        first = S.peek(f.read_text())["updated"]
        kofi.team.tick(now=NOW + 30)
        self.assertEqual(S.peek(f.read_text())["updated"], first)  # nothing changed
        kofi.stalls = [stall(at=NOW - 600)]
        kofi.team.tick(now=NOW + 60)
        self.assertGreater(S.peek(f.read_text())["updated"], first)
        second = S.peek(f.read_text())["updated"]
        kofi.team.tick(now=NOW + 60 + T.HEARTBEAT_S + 1)
        self.assertGreater(S.peek(f.read_text())["updated"], second)

    def test_a_folder_that_stops_working_raises_one_alert_and_the_status_says_why(self):
        kofi = Computer(self.folder, "Kofi")
        kofi.team.cfg["path"] = str(self.folder / "gone")
        kofi.stalls = [stall()]
        kofi.team.tick(now=NOW + 60)
        kofi.team.tick(now=NOW + 120)
        self.assertEqual([a for a in kofi.alerts if a[0] == "medium"], [("medium", "sync", "Team view isn't working")])
        self.assertIn("not a folder", kofi.team.status()["last_error"])

    def test_a_folder_that_comes_back_is_written_at_once_and_the_problem_clears(self):
        shared = self.folder / "shared"
        shared.mkdir()
        kofi = Computer(shared, "Kofi")
        shared.rename(self.folder / "away")
        kofi.team.tick(now=NOW + 30)
        self.assertIn("not a folder", kofi.team.status()["last_error"])
        (self.folder / "away").rename(shared)
        kofi.team.tick(now=NOW + 60)
        self.assertIsNone(kofi.team.status()["last_error"])
        self.assertEqual(kofi.team.status()["last_write"], NOW + 60)

    def test_leaving_without_the_folder_does_not_claim_the_file_was_removed(self):
        shared = self.folder / "shared"
        shared.mkdir()
        kofi = Computer(shared, "Kofi")
        details = []
        kofi.team.alerter.raise_ = lambda severity, source, title, detail="", **_: details.append(detail)
        shared.rename(self.folder / "away")
        kofi.team.leave()
        self.assertFalse((kofi.home / "team.json").exists())
        self.assertIn("couldn't be removed", details[-1])
        self.assertNotIn("was removed", details[-1])

    def test_a_folder_typed_without_its_full_path_is_kept_as_the_full_path(self):
        (self.folder / "shared").mkdir()
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.folder)
        kofi = Computer(Path("shared"), "Kofi")
        os.chdir(before)  # as a later start at login would, from another folder
        self.assertTrue(os.path.isabs(kofi.team.status()["where"]))
        self.assertTrue(kofi.team.write(now=NOW + 30))

    def test_settings_names_a_missing_folder_at_once_and_says_what_to_do(self):
        shared = self.folder / "shared"
        shared.mkdir()
        kofi = Computer(shared, "Kofi")
        shared.rename(self.folder / "away")  # no tick yet: the page asks first
        error = kofi.team.status()["last_error"] or ""
        self.assertIn("not a folder", error)
        self.assertIn("join again", error)

    def test_a_team_json_from_a_broken_write_reads_as_not_set_up(self):
        home = Path(tempfile.mkdtemp())
        (home / "team.json").write_text("{half")
        self.assertEqual(T.Team(home).status()["configured"], False)


class StopId(unittest.TestCase):
    def test_the_id_is_stable_short_hex_and_names_no_session(self):
        a = T.stop_id("sess-1", 1.5)
        self.assertEqual(a, T.stop_id("sess-1", 1.5))
        self.assertNotEqual(a, T.stop_id("sess-1", 2.5))
        self.assertRegex(a, r"^[0-9a-f]{16}$")


class TeamEndpoints(unittest.TestCase):
    """The team view over real HTTP: a paired page only; setup and leaving like sync."""

    def setUp(self):
        self.home, self.folder, self.port = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), free_port()
        now = time.time()
        self.stopped = [stall(at=now - 1500)]
        self.gate = G.Gate(self.home, wait=lambda: 30, publish=lambda e: None, stalls=lambda: self.stopped)
        self.team = T.Team(self.home, stalls=lambda **_: self.stopped)
        self.owner = Owner(self.home)
        self.httpd = serve(Hub("demo", [], None, {}), self.home, self.port, None, self.owner, Settings(self.home / "settings.json"),
                           gate=self.gate, team=self.team)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.key = self.request("POST", "/api/pair", {"code": issue_pair_code(self.home)})[1]["token"]

    def request(self, method, path, body=None, key=None):
        h = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}", **({server.KEY_HEADER: key} if key else {})}
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}")
        c.close()
        return out

    def test_join_see_a_teammate_offer_help_say_i_know_hide_and_leave(self):
        k = self.key
        self.assertEqual(self.request("GET", "/api/team")[0], 401)
        self.assertEqual(self.request("GET", "/api/team", key=k), (200, {"configured": False}))
        self.assertIsNone(self.request("GET", "/api/gate", key=k)[1]["team"])
        self.assertEqual(self.request("POST", "/api/team/setup", {"path": str(self.folder), "passphrase": PASS, "name": "Kofi"})[0], 401)
        status, body = self.request("POST", "/api/team/setup", {"path": str(self.folder), "passphrase": "short", "name": "Kofi"}, k)
        self.assertEqual((status, "8 characters" in body["error"]), (400, True))
        status, body = self.request("POST", "/api/team/setup", {"path": str(self.folder), "passphrase": PASS, "name": "Kofi"}, k)
        self.assertEqual((status, body), (200, {"configured": False, "needs": "new_team"}))  # no teammate's file there yet
        status, body = self.request("POST", "/api/team/setup", {"path": str(self.folder), "passphrase": PASS, "name": "Kofi", "new_team": True}, k)
        self.assertEqual((status, body["configured"], body["name"]), (200, True, "Kofi"))
        mei = T.Team(Path(tempfile.mkdtemp()), stalls=lambda **_: [stall(session="m1", at=time.time() - 900, cwd="/w/billing-api")])
        mei.setup(str(self.folder), PASS, "Mei")
        other = {"path": str(self.folder), "passphrase": PASS, "name": "kofi "}
        self.team.cfg, kept = {}, self.team.cfg  # as another computer would ask
        status, body = self.request("POST", "/api/team/setup", other, k)
        self.team.cfg = kept
        self.assertEqual((status, "already uses the name 'Kofi'" in body["error"]), (409, True))
        status, body = self.request("GET", "/api/gate", key=k)
        stop = body["team"]["stops"][0]
        self.assertEqual((stop["name"], stop["project"], stop["helping"]), ("Mei", "billing-api", False))
        own = body["stalls"][0]["team"]
        self.assertEqual((own["shared"], own["known"], own["helpers"], own["id"]), (True, False, [], T.stop_id("sess-1", self.stopped[0]["at"])))
        self.assertEqual(self.request("POST", "/api/team/help", {"member": stop["member"], "stop": stop["id"], "on": True}, k)[0], 200)
        self.assertEqual(self.request("GET", "/api/gate", key=k)[1]["team"]["stops"][0]["helping"], True)
        self.assertEqual(self.request("POST", "/api/team/help", {"member": stop["member"], "stop": "0" * 16, "on": True}, k)[0], 400)
        sid = T.stop_id("sess-1", self.stopped[0]["at"])
        self.assertEqual(self.request("POST", "/api/team/know", {"stop": sid, "on": True}, k)[0], 200)
        self.assertEqual(self.request("GET", "/api/gate", key=k)[1]["stalls"][0]["team"]["known"], True)
        self.assertTrue(mei.view()["stops"][0]["known"])
        self.assertEqual(self.request("POST", "/api/team/know", {"stop": "nonsense", "on": True}, k)[0], 400)
        self.assertEqual(self.request("POST", "/api/team/hide", {"on": True}, k)[1]["hide_project"], True)
        self.assertIsNone(mei.view()["stops"][0]["project"])
        status, body = self.request("POST", "/api/team/off", {}, k)
        self.assertEqual((status, body["configured"]), (200, False))
        self.assertEqual(mei.view()["stops"], [])
        self.assertEqual(self.request("POST", "/api/team/help", {"member": stop["member"], "stop": stop["id"], "on": True}, k)[0], 400)


if __name__ == "__main__":
    unittest.main()
