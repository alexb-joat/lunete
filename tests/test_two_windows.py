# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Two Lunetes on one computer (two projects, two ports): both use the same ~/.lunete. What the user switches off in one
window is off in the other too, and nothing but the user switches it on again."""
import inspect
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from lunete import __main__ as main
from lunete import sync as S
from lunete import team as T
from lunete.auth import Owner
from lunete.settings import Settings
from lunete.sources import ClaudeCodeWatcher, claude_code_project_dir
from tests.test_team import NOW, PASS, Computer, stall


class Alerts:
    def __init__(self):
        self.raised = []

    def raise_(self, severity, source, title, detail="", fingerprint=None, expected=True, data=None):
        self.raised.append((title, data))


class TeamInTwoWindows(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.mei = Computer(self.folder, "Mei")
        self.one = self.window("shop", [stall("s1", cwd="/w/shop")], home=None)
        self.one.setup(str(self.folder), PASS, "Sam", now=NOW)
        self.two = self.window("side-job", [stall("s2", at=NOW - 1400, cwd="/w/side-job")], home=self.one.home)

    def window(self, name, stalls, home):
        return T.Team(home or Path(tempfile.mkdtemp()), stalls=lambda **_: stalls, folder=Path("/w") / name)

    def seen(self, now):
        return [s["project"] for s in self.mei.team.view(now)["stops"]]

    def files(self):
        return len(list(self.folder.glob("lunete-team-*.json")))

    def test_leaving_in_one_window_holds_in_the_other(self):
        self.two.tick(NOW + 30)
        self.one.leave()
        self.two.tick(NOW + 400)
        self.assertEqual((self.files(), (self.one.home / "team.json").exists()), (1, False))  # Mei's own file only
        self.assertEqual((self.two.configured, self.two.status(NOW)), (False, {"configured": False}))

    def test_leaving_while_the_other_window_is_writing_holds(self):
        """The other window is in the middle of its write: leaving waits for it, or its file is not written back."""
        inside, go = threading.Event(), threading.Event()
        real = T.write_fresh

        def slow(tmp, text):
            inside.set()
            go.wait(10)
            real(tmp, text)
        with mock.patch.object(T, "write_fresh", slow):
            w = threading.Thread(target=self.two.tick, args=(NOW + 400,))
            w.start()
            self.assertTrue(inside.wait(10))
            leaving = threading.Thread(target=self.one.leave)
            leaving.start()
            time.sleep(0.2)
            go.set()
            w.join(10)
            leaving.join(10)
        self.assertEqual((self.files(), (self.one.home / "team.json").exists()), (1, False))

    def test_names_hidden_in_one_window_are_hidden_by_the_other(self):
        self.two.tick(NOW + 30)
        self.one.set_hide(True, now=NOW + 40)
        self.two.tick(NOW + 400)
        self.assertEqual(self.seen(NOW + 400), [None, None])
        self.assertTrue(self.two.status(NOW)["hide_project"])

    def test_names_hidden_while_the_team_folder_is_away_stay_hidden(self):
        away = self.folder.with_name(self.folder.name + "-away")
        self.folder.rename(away)
        with self.assertRaises(T.TeamError):
            self.one.set_hide(True, now=NOW + 40)
        away.rename(self.folder)
        self.two.tick(NOW + 400)
        self.assertEqual(set(self.seen(NOW + 400)), {None})

    def test_the_team_sees_the_stops_of_both_windows(self):
        for k in range(1, 5):
            self.one.tick(NOW + 30 * k)
            self.two.tick(NOW + 30 * k + 10)
        self.assertEqual(self.seen(NOW + 200), ["shop", "side-job"])

    def test_i_know_in_one_window_is_not_dropped_by_the_other(self):
        self.two.tick(NOW + 30)
        self.one.know(T.stop_id("s1", NOW - 1500), True, now=NOW + 40)
        self.two.tick(NOW + 400)
        self.assertEqual([s["known"] for s in self.mei.team.view(NOW + 400)["stops"]], [True, False])

    def test_the_stops_of_a_window_that_was_closed_drop_off(self):
        self.two.tick(NOW + 30)
        for k in range(1, 5):
            self.one.tick(NOW + 300 * k)
        self.assertEqual(self.seen(NOW + 1200), ["shop"])

    def test_team_json_from_084_is_taken_over(self):
        cfg = json.loads(self.one.file.read_text())
        cfg.pop("windows")
        self.one.file.write_text(json.dumps(cfg))
        again = self.window("shop", [stall("s1", cwd="/w/shop")], home=self.one.home)
        again.tick(NOW + 30)
        self.assertEqual((again.status(NOW + 30)["last_error"], self.seen(NOW + 30)), (None, ["shop"]))


class WhichName(unittest.TestCase):
    def test_a_teammate_reads_the_watched_folders_name_and_no_worktrees_or_subfolders(self):
        root = Path(tempfile.mkdtemp()) / "shop"
        claude, shared, now = root.parent / ".claude", root.parent / "shared", time.time()
        tree, sub = root / ".claude" / "worktrees" / "fix-acme-leak", root / "clients" / "acme-merger"
        for d in (shared, tree, sub):
            d.mkdir(parents=True)
        for sid, folder, cwd in (("aaaa", root, sub), ("bbbb", tree, tree)):
            d = claude_code_project_dir(folder, claude)
            d.mkdir(parents=True)
            stamp = datetime.fromtimestamp(now - 700, timezone.utc).isoformat()
            (d / f"{sid}.jsonl").write_text(json.dumps({
                "type": "assistant", "uuid": sid, "sessionId": sid, "cwd": str(cwd), "isApiErrorMessage": True,
                "apiError": "rate_limit", "timestamp": stamp,
                "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "API Error"}]}}) + "\n")
        mei = T.Team(Path(tempfile.mkdtemp()))
        mei.setup(str(shared), PASS, "Mei", new_team=True)
        sam = T.Team(Path(tempfile.mkdtemp()), stalls=ClaudeCodeWatcher(root, claude).waiting_stalls, folder=root)
        sam.setup(str(shared), PASS, "Sam")
        self.assertEqual([s["project"] for s in mei.view()["stops"]], ["shop", "shop"])

    def test_lunete_tells_the_team_view_which_folder_it_watches(self):
        self.assertRegex(inspect.getsource(main.watch), r"team_view\.Team\([^;]*?folder=root\)")


class SyncInTwoWindows(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "shared").mkdir()
        self.one = self.window("desk")
        self.one.setup("folder", PASS, path=str(self.root / "shared"))
        self.two = self.window("desk")

    def window(self, name):
        h = self.root / name
        h.mkdir(exist_ok=True)
        Owner(h)
        return S.Syncer(h, Settings(h / "settings.json"), Alerts(), device=name)

    def run_workers(self, start, end, *syncers):
        t0 = time.time()
        for t in range(start, end, S.TICK_S):
            with mock.patch.object(S.time, "time", return_value=t0 + t):
                for s in syncers:
                    s.tick()

    def test_sync_switched_off_in_one_window_stays_off(self):
        self.two.tick()
        self.one.disconnect()
        self.run_workers(300, 700, self.two)
        self.assertFalse((self.root / "desk" / "sync.json").exists())
        self.assertFalse(self.window("desk").configured)
        self.assertFalse(self.two.status()["configured"])

    def test_the_other_window_does_not_send_the_settings_it_still_holds(self):
        """Each window has its own copy of the settings in memory: the older one must not go out over the newer."""
        laptop = self.window("laptop")
        laptop.setup("folder", PASS, path=str(self.root / "shared"))
        self.one.pull()
        self.one.settings.update({"look": {"font_size": 19}})
        self.run_workers(5, 900, self.one, self.two, laptop)
        self.assertEqual([s.settings.data["look"]["font_size"] for s in (self.one, self.two, laptop)], [19, 19, 19])

    def test_the_running_lunete_takes_up_what_sync_now_in_a_terminal_brought(self):
        laptop = self.window("laptop")
        laptop.setup("folder", PASS, path=str(self.root / "shared"))
        self.run_workers(5, 30, self.one, laptop)
        self.one.settings.update({"look": {"font_size": 19}})
        self.one.push()
        page = self.window("laptop")  # the running Lunete, started before that
        page.settings.data["look"]["font_size"] = 16
        terminal = S.Syncer(laptop.home, Settings(laptop.home / "settings.json"))
        terminal.sync_now()
        self.run_workers(5, 30, page)
        self.assertEqual(page.settings.data["look"]["font_size"], 19)
        self.assertEqual(page.alerter.raised, [("Settings changed outside this window", {"reload": True})])


class BrowsersInTwoWindows(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)
        self.one, self.two = Owner(self.home), Owner(self.home)

    def test_a_browser_paired_in_either_window_is_paired_after_a_restart(self):
        a, b = self.one.start_session(), self.two.start_session()
        again = Owner(self.home)
        self.assertEqual((again.check(a), again.check(b)), (True, True))

    def test_a_browser_signed_out_in_one_window_is_not_brought_back_by_the_other(self):
        a = self.one.start_session()
        self.two._load_sessions()  # it started, or read the file, after that pairing
        self.one.end_session(a)
        self.two.start_session()
        self.assertEqual((self.two.check(a), Owner(self.home).check(a)), (False, False))


if __name__ == "__main__":
    unittest.main()
