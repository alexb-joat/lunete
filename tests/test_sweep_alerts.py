# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Alerts that stayed silent when something was wrong, or spoke up when nothing was. Invented data, a fake clock."""
import contextlib
import json
import os
import random
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import alerts, cost_alerts, usage
from lunete.poller import Poller


class Clock:
    def __init__(self, now=1_790_000_000.0):
        self.now, self.mono = now, 1000.0

    def __call__(self):
        return mock.patch.multiple(time, time=lambda: self.now, monotonic=lambda: self.mono)

    def go(self, s):
        self.now += s
        self.mono += s


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        for k in ("TRIODITIS_HOME", "XDG_CONFIG_HOME"):
            os.environ.pop(k, None)
        p = mock.patch.object(Path, "home", lambda: self.home)
        p.start()
        self.addCleanup(p.stop)
        self.out = []
        self.alerter = alerts.Alerter(self.out.append)
        self.clock = Clock()


class Folding(Case):
    def test_a_clock_set_back_does_not_silence_a_repeat(self):
        with self.clock():
            self.alerter.raise_("high", "x", "t")
            self.clock.now -= 3600
            self.clock.mono += 400
            self.assertIsNotNone(self.alerter.raise_("high", "x", "t"))

    def test_the_count_of_repeats_says_when_they_were(self):
        with self.clock():
            self.alerter.raise_("high", "x", "t")
            self.clock.go(60)
            self.alerter.raise_("high", "x", "t")
            self.clock.go(9 * 3600)
            self.alerter.raise_("high", "x", "t")
        self.assertEqual("(and 1 more time in the 5 minutes after the previous alert)", self.out[-1]["detail"])


class Persistence(Case):
    def watcher(self, *targets):
        with mock.patch.object(alerts, "persistence_targets", lambda root, home: list(targets)):
            return alerts.PersistenceWatcher(self.home, self.alerter, every_s=0)

    def test_a_linked_file_is_watched_by_what_it_says(self):
        for name, kind, more in ((".bashrc", "text", "export EXAMPLE=1\n"),
                                 ("authorized_keys", "ssh", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGFiY2Rl me\n")):
            with self.subTest(name):
                self.out.clear()
                real = self.home / f"dot-{name}"
                real.write_text("# mine\n")
                (self.home / name).symlink_to(real)
                w = self.watcher(alerts.Target("T", "high", "why", self.home / name, kind=kind))
                w.poll()
                self.assertEqual([], self.out)
                real.write_text("# mine\n" + more)
                w.poll()
                self.assertEqual(1, len(self.out))

    def test_a_crontab_that_gives_no_answer_is_not_an_empty_one(self):
        ok = mock.Mock(returncode=0, stdout=b"0 9 * * * backup\n")
        for bad in (subprocess.TimeoutExpired("crontab", 5), OSError("no memory"), mock.Mock(returncode=-9, stdout=b"")):
            with self.subTest(bad), mock.patch.object(alerts, "which", lambda n: "/bin/" + n), \
                    mock.patch.object(subprocess, "run", side_effect=[ok, bad, ok]):
                w = self.watcher(alerts.Target("Jobs", "high", "why", command=["crontab", "-l"]))
                w.poll()
                w.poll()
                self.assertEqual([], [o["title"] for o in self.out])

    def test_scheduled_tasks_that_cannot_be_listed_are_not_all_gone(self):
        with mock.patch.object(alerts, "_system", lambda: "windows"):
            tasks = next(t for t in alerts.persistence_targets(self.home, self.home) if t.label == "Scheduled tasks")
        with mock.patch.object(alerts, "_schtasks", lambda: ""):
            self.assertIsNone(tasks.read())
        with mock.patch.object(alerts, "_schtasks", lambda: '"PC","\\Job","","","","","","me","run.exe"\n'):
            self.assertEqual({"schtasks:\\Job": b"run.exe"}, tasks.read())

    def test_a_file_name_that_holds_a_key_is_masked_everywhere(self):
        key = "sk-ant-api03-" + "Ab3" * 20
        w = self.watcher(alerts.Target("Hooks", "high", "why", self.home, glob="*"))
        (self.home / key).write_text("x")
        w.poll()
        self.assertEqual(1, len(self.out))
        self.assertNotIn(key, json.dumps(self.out))

    def test_two_names_masked_alike_give_two_alerts(self):
        names = [f"backup-of-the-shared-photo-archive-every-night-{n}.service" for n in ("one", "two")]
        w = self.watcher(alerts.Target("Login services", "high", "why", self.home, glob="*"))
        for change in ("added", "changed", "removed"):
            for name in names:
                if change == "removed":
                    (self.home / name).unlink()
                else:
                    (self.home / name).write_text(f"[Service] {change}\n")
            self.out.clear()
            w.poll()
            self.assertEqual([change] * 2, [o["data"]["change"] for o in self.out])
            self.assertEqual(2, len({o["uid"] for o in self.out}), "seen one by one on the page")

    def test_two_contents_masked_alike_give_two_alerts_and_the_same_change_one(self):
        f = self.home / ".profile"
        f.write_text("")
        w = self.watcher(alerts.Target("Startup", "high", "why", f))
        for fill in ("Ab3", "Cd4", "Ab3"):
            f.write_text(f"export API_KEY=sk-ant-api03-{fill * 20}\n")
            w.poll()
            f.write_text("")
            w.poll()
        self.assertEqual(4, len(self.out), "each key added and removed; the third round repeats the first")

    def test_the_fingerprint_does_not_give_the_name_away(self):
        """It is stored and sent to the page. A plain hash would let anyone who has it try names until one fits."""
        name = "backup-of-the-shared-photo-archive-every-night.service"
        seen = []
        for _ in range(2):  # Lunete started twice, the same thing each time
            self.alerter = alerts.Alerter(self.out.append)
            w = self.watcher(alerts.Target("Login services", "high", "why", self.home, glob="*"))
            (self.home / name).write_text("x")
            w.poll()
            (self.home / name).unlink()
            seen.append(self.out[-1]["fingerprint"])
        self.assertNotIn(name.removesuffix(".service"), json.dumps(self.out))
        self.assertNotEqual(*seen, "the same without a secret of its own: it can be computed from a guessed name")

    def test_a_very_long_path_names_the_file_not_a_folder(self):
        folder = self.home.joinpath(*["a-folder"] * 70)
        folder.mkdir(parents=True)
        w = self.watcher(alerts.Target("Login services", "high", "why", folder, glob="*"))
        (folder / "job.service").write_text("x")
        w.poll()
        self.assertEqual("Login services: added job.service", self.out[0]["title"])
        self.assertEqual(("a-folder", "job.service"), Path(self.out[0]["data"]["path"]).parts[-2:])

    @unittest.skipIf(os.name == "nt", "links need a right on Windows")
    def test_a_linked_git_hook_is_watched_by_what_it_says(self):
        hooks, scripts = self.home / ".git" / "hooks", self.home / "scripts"
        hooks.mkdir(parents=True)
        scripts.mkdir()
        (scripts / "check").write_text("echo one\n")
        (hooks / "pre-commit").symlink_to(scripts / "check")
        (hooks / "broken").symlink_to(scripts / "gone")
        (hooks / "folder").symlink_to(scripts, target_is_directory=True)
        os.mkfifo(scripts / "pipe")
        (hooks / "pipe").symlink_to(scripts / "pipe")  # reading it would wait for ever
        (scripts / "shut").write_text("x")
        (scripts / "shut").chmod(0)
        (hooks / "shut").symlink_to(scripts / "shut")  # one closed file must not blind the whole folder
        target = next(t for t in alerts.persistence_targets(self.home, self.home) if t.label == "Git hooks in this project")
        w = self.watcher(target)
        w.poll()
        self.assertEqual([], self.out)
        (scripts / "check").write_text("echo two\n")
        w.poll()
        self.assertEqual(["Git hooks in this project: changed pre-commit"], [o["title"] for o in self.out])
        self.assertIn("+echo two", self.out[0]["detail"])
        (hooks / "broken").unlink()
        w.poll()
        self.assertEqual("Git hooks in this project: removed broken", self.out[-1]["title"])


class History(Case):
    def test_an_alert_raised_while_the_history_is_trimmed_is_kept(self):
        self.alerter.history = f = self.home / "alerts.jsonl"
        f.write_text((json.dumps({"type": "alert", "title": "old", "detail": "word " * 400}) + "\n") * 4)
        real, others = alerts.write_private, []

        def slow(path, text):  # another thread raises an alert between the reading and the writing of the trim
            other = threading.Thread(target=self.alerter.raise_, args=("high", "x", "meanwhile"), daemon=True)
            others.append(other)
            other.start()
            other.join(0.3)
            real(path, text)
        with mock.patch.object(alerts, "HISTORY_MAX_LINES", 4), mock.patch.object(alerts, "write_private", slow):
            self.alerter.raise_("high", "x", "new")
            others[0].join(5)
        self.assertFalse(others[0].is_alive())
        self.assertEqual(["old", "new", "meanwhile"], [e["title"] for e in alerts.read_history(f)])


class Blind(Case):
    """A watcher that can't see says so: the page's stalled mark, not silence."""

    def health(self, source):
        p = Poller("s", source, 1, self.out.append, warn=lambda m: None)
        p._ok_mono = self.clock.mono
        for _ in range(35):
            p.once()
            self.clock.go(1)
        return p.health()

    def test_a_journal_that_cannot_be_read(self):
        for answer in (None, "Failed to seek to cursor: Invalid argument\n"):
            with self.subTest(answer), self.clock(), mock.patch.object(alerts, "_system", lambda: "linux"):
                w = alerts.SystemLogWatcher(self.alerter, runner=lambda args: "")
                self.assertFalse(self.health(w)["stalled"])
                w.run = lambda args, a=answer: a
                self.clock.go(10)
                health = self.health(w)
                self.assertTrue(health["stalled"])
                self.assertIn("journalctl", health["error"])
                w.run = lambda args: ""
                self.clock.go(10)
                self.assertFalse(self.health(w)["stalled"])

    def test_a_damaged_spend_database(self):
        (self.home / ".trioditis").mkdir()
        (self.home / ".trioditis/metrics.db").write_bytes(b"not a database, " * 99)
        with self.clock():
            health = self.health(cost_alerts.CostWatcher(self.home, self.alerter))
        self.assertTrue(health["stalled"])
        self.assertIn("metrics.db", health["error"])


class Spend(Case):
    def db(self, rows=(), limits=()):
        folder = self.home / ".trioditis"
        folder.mkdir(exist_ok=True)
        with contextlib.closing(sqlite3.connect(folder / "metrics.db")) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS calls (ts REAL, model TEXT, local INT, cost REAL, status INT, "
                        "provider TEXT, client TEXT, unpriced INT)")
            con.execute("CREATE TABLE IF NOT EXISTS provider_limits (provider TEXT, name TEXT, lim INT, remaining INT, "
                        "reset_at REAL, seen REAL, PRIMARY KEY (provider, name))")
            con.executemany("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?)", rows)
            con.executemany("INSERT OR REPLACE INTO provider_limits VALUES (?,?,?,?,?,?)", limits)
        return folder

    def test_a_used_up_limit_whose_refill_time_moves_alerts_once(self):
        with self.clock():
            w = cost_alerts.CostWatcher(self.home, self.alerter, every_s=0)
            end = self.clock.now + 3600

            def tell(left, more=0.0):
                self.db(limits=[("p", "requests", 100, left, end + more, self.clock.now)])
                w.poll()
                self.clock.go(60)
            for i in range(10):
                tell(0, i * 1.3)
            self.assertEqual(1, len(self.out))
            tell(40)
            tell(0)
            self.assertEqual(2, len(self.out), "used up again after some came back")

    def test_a_limit_that_refills_before_the_next_check_alerts_once(self):
        with self.clock():
            w = cost_alerts.CostWatcher(self.home, self.alerter, every_s=0)
            for _ in range(60):  # an hour of calls against a limit that is used up all the time
                self.db(limits=[("p", "requests", 100, 0, self.clock.now + 59.8, self.clock.now)])
                w.poll()
                self.clock.go(60)
            self.assertEqual(1, len(self.out))
            self.clock.go(600)
            w.poll()
            self.db(limits=[("p", "requests", 100, 0, self.clock.now + 59.8, self.clock.now)])
            w.poll()
            self.assertEqual(2, len(self.out), "used up again after a quiet time")

    def test_a_long_limit_used_up_again_soon_after_its_refill_is_news(self):
        with self.clock():
            w = cost_alerts.CostWatcher(self.home, self.alerter, every_s=0)
            self.db(limits=[("p", "requests", 100, 0, self.clock.now + 3600, self.clock.now)])
            w.poll()
            self.clock.go(3660)
            self.db(limits=[("p", "requests", 100, 0, self.clock.now + 86400, self.clock.now)])
            w.poll()
            self.assertEqual(2, len(self.out))

    def test_yesterdays_spend_is_not_todays_when_midnight_falls_inside_a_check(self):
        midnight = time.mktime((2026, 12, 25, 0, 0, 0, 0, 0, -1))
        self.db([(midnight - 3600, "m", 0, 5.0, 200, "p", "c", 0)])
        w = cost_alerts.CostWatcher(self.home, self.alerter, every_s=0)
        times, real = iter([midnight - 0.01]), time.strftime
        with mock.patch.object(time, "time", lambda: next(times, midnight + 0.01)), \
                mock.patch.object(time, "strftime", lambda f, t=None: real(f, t or time.localtime(midnight + 1))):
            w.poll()
            self.db([(midnight + 0.005, "m", 0, 2.0, 200, "p", "c", 0)])
            w.poll()
        self.assertEqual(["Daily cap reached ($5.00 of $1.00)", "Daily cap reached ($2.00 of $1.00)"],
                         [o["title"] for o in self.out if o["title"].startswith("Daily")])

    def test_the_tools_add_up_to_the_total_when_a_price_is_assumed(self):
        folder = self.db([(self.clock.now, "m", 0, None, 200, "p", "a", 1), (self.clock.now, "m", 0, 0.25, 200, "p", "b", 0)])
        (folder / "budget.json").write_text('{"assume_unpriced_usd": 0.5}')
        b = usage.budget(folder, self.clock.now + 1)
        self.assertEqual((0.75, 0.75), (b["today"], b["month"]))
        for k in ("today", "month"):
            self.assertEqual(b[k], sum(c[k] for c in b["by_client"]))


def turn(mid, tin=1, out=1, cached=0, written=0, at="2026-12-25T10:00:00Z", model="claude-opus-5-6"):
    return json.dumps({"type": "assistant", "timestamp": at, "message": {"id": mid, "model": model, "content": [], "usage": {
        "input_tokens": tin, "output_tokens": out, "cache_read_input_tokens": cached, "cache_creation_input_tokens": written}}}) + "\n"


class Tokens(Case):
    def test_an_answer_written_over_several_lines_counts_at_its_highest(self):
        (self.home / "s.jsonl").write_text(turn("m1", 10, 2) + turn("m1", 10, 900) + turn("m1", 10, 900))
        s = usage.ClaudeUsage(self.home).report()["sessions"][0]
        self.assertEqual((1, 10, 900), (s["turns"], s["in"], s["out"]))

    def test_a_stamp_from_a_clock_that_ran_ahead_does_not_open_a_window(self):
        (self.home / "s.jsonl").write_text(turn("m1", 10, 2) + turn("m2", at="2027-06-01T00:00:00Z"))
        now = usage._epoch("2026-12-25T10:30:00Z")
        w = usage.ClaudeUsage(self.home).windows(now=now)
        self.assertEqual((1, 10, now + 4.5 * 3600), (w["session"]["turns"], w["session"]["in"], w["session"]["resets_at"]))

    def test_the_totals_match_a_count_made_another_way(self):
        rnd = random.Random(1225)  # noqa: S311 (invented counts, the same every run)
        for n in range(40):
            d = self.home / f"p{n}"
            d.mkdir()
            best, lines = {}, []
            for i in range(rnd.randint(1, 30)):
                for _ in range(rnd.randint(1, 4)):
                    c = [rnd.randint(0, 5000) for _ in range(4)]
                    best[i] = [max(a, b) for a, b in zip(best.get(i, [0] * 4), c, strict=True)]
                    lines.append(turn(f"m{i}", *c))
            rnd.shuffle(lines)
            (d / "s.jsonl").write_text("".join(lines) + lines[0][:rnd.randint(1, 100)])  # and half a line at the end
            s = usage.ClaudeUsage(d).report()["sessions"][0]
            self.assertEqual((len(best), sum(b[0] + b[2] + b[3] for b in best.values()), sum(b[1] for b in best.values()),
                              sum(b[2] for b in best.values())), (s["turns"], s["in"], s["out"], s["cached"]))


if __name__ == "__main__":
    unittest.main()
