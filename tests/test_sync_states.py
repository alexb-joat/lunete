# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Settings sync in random orders of what can happen to a computer: join, switch off, join again, restart, update, a full
disk, the shared folder away. Two rules hold in every order:
1. No newer setting is overwritten by an older one. Each computer changes one setting of its own, always upwards, so in the
   shared copy none of them may ever go down, and what only a newer Lunete knows may never vanish.
2. No computer stays stuck once the cause is gone: at the end all hold the same settings, with every change that was due."""
import contextlib
import functools
import os
import random
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import settings as C
from lunete import sync as S
from tests.test_hunt_sync_round2 import PASS, Alerts, Owner

FUTURE = "a-view-of-the-future"
OWN = (("look", "brightness", 50), ("usage", "fresh_threshold", 150_000), ("approvals", "wait_seconds", 300))
FULL = OSError(28, "No space left on device")
# The model needs a third number that travels; approvals.wait_seconds stays put outside this file.
TRAVELS = mock.patch.object(S, "MACHINE_ONLY", tuple(p for p in S.MACHINE_ONLY if p != ("approvals", "wait_seconds")))


def setUpModule():
    TRAVELS.start()


def tearDownModule():
    TRAVELS.stop()


class Computer:
    def __init__(self, world, n):
        self.world, self.n, self.home = world, n, world.root / f"pc{n}"
        self.home.mkdir()
        Owner(self.home)
        self.group, self.key, self.value = OWN[n]
        self.knows_future = self.disk_full = False
        self.behind = world.rng.choice(world.clocks)
        self.due = None  # the value that must arrive everywhere: set while sync was on here
        self.start()

    @contextlib.contextmanager
    def on(self):
        """This computer's own clock, disk and version of Lunete."""
        with contextlib.ExitStack() as s:
            s.enter_context(mock.patch.object(time, "time", return_value=self.world.now - self.behind))
            if self.knows_future:
                s.enter_context(mock.patch.object(S, "__version__", "99.0"))
                views = [*C.VIEWS, FUTURE]
                s.enter_context(mock.patch.object(C, "VIEWS", views))
                s.enter_context(mock.patch.dict(C.SCHEMA["layout"], {"views": ("views", views)}))
            if self.disk_full:
                s.enter_context(mock.patch.object(C, "write_private", side_effect=FULL))
                s.enter_context(mock.patch.object(S, "write_private", side_effect=FULL))
            yield

    def start(self):
        with self.on():
            self.sync = S.Syncer(self.home, C.Settings(self.home / "settings.json"), Alerts(), device=f"pc{self.n}")

    def held(self):
        d = self.sync.settings.data
        return {**{k: d[g][k] for g, k, _ in OWN}, "font_size": d["look"]["font_size"], "hidden": d["layout"]["hidden"]}


class World:
    def __init__(self, test, root, seed, clocks=(0,)):
        self.test, self.root, self.rng, self.now, self.clocks = test, root, random.Random(seed), time.time(), clocks  # noqa: S311 -- a test
        self.folder, self.away = root / "shared", root / "away"
        self.folder.mkdir()
        self.log, self.top, self.text, self.secret = [], {k: v for _, k, v in OWN}, None, None
        self.computers = [Computer(self, n) for n in range(self.rng.choice((2, 3)))]
        self.last = self.computers[0]
        if self.rng.random() < 0.7:  # all in step; otherwise nobody has joined yet
            for c in self.computers:
                self.join(c)
            self.run(330, self.computers)

    def copy(self):
        """What the shared copy holds; checks rule 1 on every new one."""
        f = (self.folder if self.folder.is_dir() else self.away) / S.BLOB_NAME
        text = f.read_text() if f.exists() else None
        if text is None or text == self.text:
            return
        self.text, header = text, S.peek(text)
        self.secret = self.secret or S.derive_key(PASS, header["salt"])
        d = S.open_blob(self.secret, text)["settings"]
        for g, k, _ in OWN:
            self.test.assertGreaterEqual(d[g][k], self.top[k], f"an older {k} went over a newer one: {self.log}")
            self.top[k] = d[g][k]
        self.test.assertGreaterEqual(FUTURE in d["layout"]["hidden"], self.top.get("future", False), f"the newer setting is gone: {self.log}")
        self.top["future"] = FUTURE in d["layout"]["hidden"]

    def run(self, seconds, computers):
        for _ in range(0, seconds, 15):
            self.now += 15
            for c in computers:
                with c.on():
                    c.sync.tick()
                self.copy()

    def join(self, c):
        fine = self.folder.is_dir() and not c.disk_full and (c.knows_future or not self.top.get("future"))
        with c.on():
            try:
                c.sync.setup("folder", PASS, path=str(self.folder))
            except (S.SyncError, OSError) as e:
                self.test.assertFalse(fine, f"joining failed with {e}: {self.log}")
        self.copy()

    def step(self):
        c = self.last = self.last if self.rng.random() < 0.5 else self.rng.choice(self.computers)  # often two steps in a row
        what = self.rng.choices(("change", "same setting", "run", "all run", "off", "join", "restart", "update", "future", "disk", "folder"),
                                (6, 1, 7, 1, 3, 4, 1, 1, 1, 3, 2))[0]
        self.log.append((what, c.n))
        if what == "change" and not c.disk_full:
            c.value = max(c.value, self.top[c.key]) + 1
            with c.on():
                c.sync.settings.update({c.group: {c.key: c.value}})
            if c.sync.configured:
                c.due = c.value
            if self.rng.random() < 0.6:  # and sends it, while the others know nothing of it yet
                self.run(45, [c])
        elif what == "same setting" and not c.disk_full:  # everyone changes this one: any of them may win
            with c.on():
                c.sync.settings.update({"look": {"font_size": self.rng.randint(12, 20)}})
        elif what == "run":
            self.run(self.rng.choice((15, 330)), [c])
        elif what == "all run":
            self.run(self.rng.choice((15, 45, 330)), self.computers)
        elif what == "off" and c.sync.configured:
            with c.on():
                c.sync.disconnect()
            c.due = None  # what wasn't sent yet gives way to the copy when it joins again
            self.copy()
        elif what == "join" and not c.sync.configured:
            self.join(c)
        elif what == "restart":
            c.start()
        elif what == "update":
            c.knows_future = True
            c.start()
        elif what == "future" and c.knows_future and not c.disk_full:
            with c.on():
                c.sync.settings.update({"layout": {"hidden": [FUTURE]}})
        elif what == "disk":
            c.disk_full = not c.disk_full
        elif what == "folder":
            os.rename(*((self.folder, self.away) if self.folder.is_dir() else (self.away, self.folder)))

    def causes_gone(self):
        self.log.append("all is well again")
        if not self.folder.is_dir():
            self.away.rename(self.folder)
        future = self.top.get("future") or any(c.held()["hidden"] for c in self.computers)
        for c in self.computers:
            c.disk_full = False
            if future:  # the cause for some; without it a computer must get well with no update or restart
                c.knows_future = True
                c.start()
            if not c.sync.configured:
                self.join(c)
        self.run(1000, self.computers)
        first = self.computers[0].held()
        for c in self.computers:
            self.test.assertEqual(c.held(), first, f"pc{c.n} differs: {self.log}")
            with c.on():  # an older version would find a setting it can't use in settings.json
                self.test.assertIsNone(c.sync.status()["last_error"], self.log)
            self.test.assertGreaterEqual(first[c.key], max(self.top[c.key], c.due or 0), f"a change of pc{c.n} is lost: {self.log}")


class RandomOrders(unittest.TestCase):
    def go(self, seed, **kw):
        with tempfile.TemporaryDirectory() as t:
            w = World(self, Path(t), seed, **kw)
            for _ in range(w.rng.randint(3, 20)):  # short ones too: a later change hides that a computer was stuck
                w.step()
            w.causes_gone()

    def test_no_older_setting_wins_and_no_computer_stays_stuck(self):
        for seed in range(60):
            with self.subTest(seed=seed):
                self.go(seed)

    def test_joins_that_fail_late_change_nothing_for_the_team(self):
        """Found by a random run on 25 Dec 2026. Each computer raises a setting of its own, and one switches reading Claude
        Code off, once. Between that: the answer to a send is lost, sync is set up again, settings.json is deleted, a restart.
        No copy may ever hold an older value, or reading switched on again."""
        derive = functools.lru_cache(None)(S.derive_key)  # the slow part; the passphrase is always the same
        with mock.patch.object(S, "derive_key", derive):
            for seed in range(5, 17):
                with self.subTest(seed=seed), tempfile.TemporaryDirectory() as t:
                    self.late_failures(random.Random(seed), Path(t))  # noqa: S311 -- a test

    def late_failures(self, rng, root):
        (root / "shared").mkdir()
        write, now, log, newest, lose = S.FolderBackend.write, [time.time()], [], {}, [False]

        def values(d):
            return {**{k: d[g][k] for g, k, _ in OWN}, "reading off": not d["sources"]["claude_code"]}

        def carried(backend, text):
            write(backend, text)
            held = values(S.open_blob(S.derive_key(PASS, S.peek(text)["salt"]), text)["settings"])
            for k, v in held.items():
                self.assertGreaterEqual(v, newest.get(k, v), f"{k} went back in the shared copy: {log}")
            newest.update(held)
            if lose[0]:
                raise S.SyncError("the answer was lost")

        def start(home):
            return S.Syncer(home, C.Settings(home / "settings.json"), Alerts(), device=home.name)

        def send(s, act):
            with contextlib.suppress(S.SyncError):
                act()

        def join(s):
            s.setup("folder", PASS, path=str(root / "shared"))

        homes = [root / f"pc{n}" for n in range(3)]
        for h in homes:
            h.mkdir()
            Owner(h)
        with mock.patch.object(S.FolderBackend, "write", carried), mock.patch.object(time, "time", lambda: now[0]):
            pcs = [start(h) for h in homes]
            for _ in range(2):
                for s in pcs:
                    s.sync_now() if s.configured else join(s)
            for _ in range(25):
                n, what = rng.randrange(3), rng.choice(("change", "change", "sync", "sync", "again", "off and on", "restart", "deleted"))
                now[0] += rng.choice((1, 20, 400))
                lose[0] = rng.random() < 0.3
                log.append((n, what, "answer lost" if lose[0] else ""))
                s, (group, key, _) = pcs[n], OWN[n]
                if what == "change" and s.configured:
                    s.settings.update({group: {key: s.settings.data[group][key] + 1}, **({"sources": {"claude_code": False}} if n == 0 else {})})
                    send(s, s.sync_now)
                elif what == "off and on":
                    s.disconnect()
                    send(s, lambda s=s: join(s))
                elif what == "again" or not s.configured:
                    send(s, lambda s=s: join(s))
                elif what == "sync":
                    send(s, s.sync_now)
                else:
                    if what == "deleted":
                        (s.home / "settings.json").unlink(missing_ok=True)
                    pcs[n] = start(s.home)
            lose[0] = False
            for _ in range(2):
                for s in pcs:
                    now[0] += 400
                    s.sync_now() if s.configured else join(s)
            for s in pcs:
                self.assertEqual(values(s.settings.data), newest, log)


if __name__ == "__main__":
    unittest.main()
