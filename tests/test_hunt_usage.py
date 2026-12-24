# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Bug hunt, usage and caps (22 Dec 2026): `usage.budget`, `CostWatcher` and `ClaudeUsage` on files a person edits by
hand or a crash cut short. One bad value costs that value, never the whole page or the cap alerts."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import __main__ as lunete_main
from lunete import usage
from lunete.alerts import Alerter
from lunete.cost_alerts import CostWatcher
from lunete.sources import load_prices
from lunete.usage import ClaudeUsage, budget

NODE = shutil.which("node")


def metrics(home: Path, *costs: float) -> None:
    con = sqlite3.connect(home / "metrics.db")
    con.execute("CREATE TABLE calls (ts REAL, model TEXT, local INTEGER, status INTEGER, cost REAL, provider TEXT)")
    con.executemany("INSERT INTO calls VALUES (?, 'm', 0, 200, ?, 'openrouter')", [(time.time(), c) for c in costs])
    con.commit()
    con.close()


class Alerts:
    def __init__(self):
        self.raised = []

    def enabled(self, _kind):
        return True

    def raise_(self, severity, _kind, title, *_, **__):
        self.raised.append((severity, title))


class BudgetFile(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())

    def write(self, text: str) -> None:
        (self.home / "budget.json").write_text(text, encoding="utf-8")

    def held(self) -> list:
        """The alerts from one poll of a fresh watcher."""
        alerts = Alerts()
        with mock.patch.object(usage, "trioditis_home", lambda _: self.home):
            CostWatcher(self.home, alerts).poll()
        return [title for _, title in alerts.raised]

    def test_a_byte_order_mark_is_read_as_trioditis_reads_it(self):
        metrics(self.home, 1.2)
        (self.home / "budget.json").write_text('{"daily_usd": 20, "monthly_usd": 200}', encoding="utf-8-sig")
        self.assertEqual(budget(self.home)["caps"], {"daily_usd": 20.0, "monthly_usd": 200.0})
        self.assertEqual(self.held(), [])
        (self.home / "prices.json").write_text('{"m": {"input": 1, "output": 2}}', encoding="utf-8-sig")
        self.assertEqual(load_prices(self.home / "prices.json"), {"m": {"input": 1, "output": 2}})
        self.assertNotIn("problem", budget(self.home))

    def test_a_file_trioditis_refuses_says_cloud_calls_are_held(self):
        metrics(self.home, 0.5)
        for text in ('{"daily_usd": "5", "monthly_usd": 50}', '{"daily_usd": 5,}', "", "[1]", '{"daily_usd": NaN}',
                     '{"monthly_usd": true}', '{"providers": ["openrouter"]}', '{"providers": {"openrouter": 5}}',
                     '{"providers": {"openrouter": {"daily_usd": "1"}}}', '{"assume_unpriced_usd": -1}',
                     '{"assume_output_tokens": Infinity}'):
            with self.subTest(text=text):
                self.write(text)
                b = budget(self.home)
                self.assertIn("budget.json can't be used", b.get("problem", ""))
                self.assertEqual(b["caps"], {"daily_usd": 0.0, "monthly_usd": 0.0})  # no call passes, as in Trioditis
                self.assertEqual(self.held(), ["Cloud calls are held: budget.json can't be used"])

    def test_a_price_file_trioditis_refuses_says_so_and_keeps_the_caps(self):
        metrics(self.home, 0.5)
        (self.home / "prices.json").write_text('{"m": {"input": 1},}', encoding="utf-8")
        b = budget(self.home)
        self.assertIn("prices.json can't be used (line 1", b.get("problem", ""))
        self.assertEqual(b["caps"]["daily_usd"], 1.0)
        self.assertEqual(self.held(), ["Cloud calls are held: prices.json can't be used"])

    def test_unpriced_calls_count_at_the_assumed_price_as_trioditis_counts_them(self):
        con = sqlite3.connect(self.home / "metrics.db")
        con.execute("CREATE TABLE calls (ts REAL, model TEXT, local INTEGER, status INTEGER, cost REAL, provider TEXT, unpriced INTEGER)")
        con.executemany("INSERT INTO calls VALUES (?, 'm', ?, 200, ?, 'openrouter', ?)",
                        [(time.time(), 0, None, 1)] * 30 + [(time.time(), 0, 0.25, 0), (time.time(), 0, None, 0), (time.time(), 1, 0.0, 0)])
        con.commit()
        con.close()
        self.write('{"daily_usd": 1, "assume_unpriced_usd": 0.05, "providers": {"openrouter": {"daily_usd": 1}}}')
        b = budget(self.home)
        self.assertAlmostEqual(b["today"], 1.75)
        self.assertAlmostEqual(b["month"], 1.75)
        self.assertAlmostEqual(b["providers"]["openrouter"]["today"], 1.75)
        self.assertAlmostEqual(b["providers"]["openrouter"]["month"], 1.75)
        self.assertIn("Daily cap reached ($1.75 of $1.00)", self.held())

    def test_a_folder_with_a_hash_or_a_question_mark_in_its_name_is_read_and_nothing_is_made_beside_it(self):
        for name in ("x#y",) if os.name == "nt" else ("x#y", "x?y"):  # Windows takes no ? in a name
            with self.subTest(name):
                top = Path(tempfile.mkdtemp())
                (top / name).mkdir()
                metrics(top / name, 0.5)
                self.assertEqual(budget(top / name).get("today"), 0.5)
                self.assertEqual(os.listdir(top), [name])

    def test_status_says_why_cloud_calls_are_held(self):
        metrics(self.home, 0.5)
        self.write('{"daily_usd": "5"}')
        with mock.patch.dict(os.environ, {"TRIODITIS_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home / "claude")}), \
                mock.patch("lunete.autostart.status", lambda *a, **k: {}):
            text = lunete_main.status_text(self.home)
        self.assertIn('daily_usd is "5", not a number', text)

    def test_a_cap_that_is_no_ordinary_number_means_no_cap_as_it_does_to_trioditis(self):
        metrics(self.home, 0.5)
        for bad in ("Infinity", "9" * 400):
            with self.subTest(bad=bad[:10]):
                self.write('{"daily_usd": BAD, "monthly_usd": 7, "providers": {"openrouter": {"daily_usd": BAD, "monthly_usd": 3}}}'.replace("BAD", bad))
                b = budget(self.home)
                self.assertEqual(b["caps"], {"daily_usd": None, "monthly_usd": 7.0})
                self.assertEqual(b["providers"]["openrouter"]["caps"], {"monthly_usd": 3.0})
                json.dumps(b, allow_nan=False)  # what the page can parse

    def test_status_prints_without_a_cap(self):
        metrics(self.home, 0.5)
        self.write('{"daily_usd": Infinity}')
        with mock.patch.dict(os.environ, {"TRIODITIS_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home / "claude")}):
            text = lunete_main.status_text(self.home)
        self.assertRegex(text, r"today +\$0\.50 \(no cap\)")
        self.assertRegex(text, r"this month +\$0\.50 of \$15\.00")


@unittest.skipIf(not NODE and not os.environ.get("CI"), "Node is not installed here, so the page's meter can't run (CI has it)")
class CapMeter(unittest.TestCase):
    """`meter` in app.js, cut out of the file and run in Node with stand-ins that keep only the text."""

    def said(self, value, cap) -> str:
        app = (Path(usage.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        meter = re.search(r"^function meter\(.*?^}$", app, re.M | re.S).group(0)
        script = ("const money = v => '$' + v.toFixed(2); const h = (t, a, ...kids) => [(a || {}).text || '', ...kids].filter(Boolean).join(' | ');"
                  f"{meter}\nprocess.stdout.write(meter('Today', {json.dumps(value)}, {json.dumps(cap)}, 'today'));")
        out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_a_cap_of_zero_says_cloud_is_off_not_under_the_cap(self):
        self.assertIn("The cap is $0: cloud models are skipped", self.said(0, 0))
        self.assertIn("Under the cap", self.said(0.2, 1))
        self.assertIn("Cap reached", self.said(1, 1))

    def test_no_cap_says_so(self):
        self.assertIn("No cap", self.said(0.2, None))


class OncePerPeriod(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.sent = []
        self.watcher = CostWatcher(self.home, Alerter(self.sent.append), every_s=0)
        self.now = time.time()

    def poll(self, later: float = 0.0) -> None:
        with mock.patch.object(usage, "trioditis_home", lambda _: self.home), mock.patch.object(time, "time", lambda: self.now + later):
            self.watcher.poll()

    def test_a_reached_cap_alerts_once_and_again_after_the_cap_is_changed(self):
        metrics(self.home, 1.2)
        for later in (0, 301, 902):  # past the Alerter's five minutes of folding repeats
            self.poll(later)
        self.assertEqual([e["title"] for e in self.sent], ["Daily cap reached ($1.20 of $1.00)"])
        (self.home / "budget.json").write_text('{"daily_usd": 1.1}', encoding="utf-8")
        self.poll(903)
        self.assertEqual(self.sent[-1]["title"], "Daily cap reached ($1.20 of $1.10)")
        self.assertEqual(len(self.sent), 2)


class NoAlertLost(unittest.TestCase):
    setUp, poll = OncePerPeriod.setUp, OncePerPeriod.poll

    def budget_file(self, text: str) -> None:
        (self.home / "budget.json").write_text(text, encoding="utf-8")

    def restart(self) -> None:
        self.watcher = CostWatcher(self.home, Alerter(self.sent.append), every_s=0)

    def titles(self) -> list:
        return [e["title"] for e in self.sent]

    def test_a_cap_put_back_to_what_it_was_alerts_again_when_it_is_reached(self):
        metrics(self.home, 1.2)
        for later, cap in ((0, 1), (60, 5), (120, 1), (180, 1)):
            self.budget_file(json.dumps({"daily_usd": cap}))
            self.poll(later)
        self.assertEqual(self.titles(), ["Daily cap reached ($1.20 of $1.00)"] * 2)

    def test_a_cap_changed_while_lunete_was_off_counts_as_changed(self):
        metrics(self.home, 1.2)
        self.poll()
        self.budget_file('{"daily_usd": 5}')
        self.restart()
        self.poll(10)
        self.budget_file('{"daily_usd": 1}')
        self.poll(20)
        self.assertEqual(len(self.sent), 2, self.titles())

    def test_a_file_broken_again_within_five_minutes_alerts_again(self):
        metrics(self.home, 0.1)
        for later, text in ((0, ""), (60, "{}"), (120, ""), (180, "")):
            self.budget_file(text)
            self.poll(later)
        self.assertEqual(self.titles(), ["Cloud calls are held: budget.json can't be used"] * 2)

    def test_a_restart_repeats_nothing_that_has_not_changed(self):
        con = sqlite3.connect(self.home / "metrics.db")
        con.execute("CREATE TABLE calls (ts REAL, model TEXT, local INTEGER, status INTEGER, cost REAL, provider TEXT)")
        con.executemany("INSERT INTO calls VALUES (?, 'm', 0, 200, ?, 'openrouter')", [(self.now, 1.2), (self.now, None)])
        con.execute("CREATE TABLE provider_limits (provider TEXT, name TEXT, lim INTEGER, remaining INTEGER, reset_at REAL, seen REAL)")
        con.execute("INSERT INTO provider_limits VALUES ('openrouter', 'requests', 10, 0, ?, ?)", (self.now + 3600, self.now))
        con.commit()
        con.close()
        (self.home / "prices.json").write_text("", encoding="utf-8")
        self.poll()
        self.assertEqual(len(self.sent), 4, self.titles())  # held, cap, no price, limit
        self.restart()
        self.poll(600)
        self.assertEqual(len(self.sent), 4, self.titles())

    def test_a_file_that_breaks_and_is_repaired_does_not_repeat_the_reached_cap(self):
        metrics(self.home, 1.2)
        for later, text in ((0, "{}"), (60, ""), (120, "{}")):
            self.budget_file(text)
            self.poll(later)
        self.assertEqual(self.titles(), ["Daily cap reached ($1.20 of $1.00)", "Cloud calls are held: budget.json can't be used"])

    def test_a_damaged_memory_of_what_was_raised_costs_one_repeat_not_the_alerts(self):
        metrics(self.home, 1.2)
        self.poll()
        saved = json.loads((self.home / "cost-alerts.json").read_text(encoding="utf-8"))
        for text in ("{cut", "[1]", json.dumps({k: {"n": "x", "cap": 7} for k in saved})):
            with self.subTest(text=text[:20]):
                (self.home / "cost-alerts.json").write_text(text, encoding="utf-8")
                self.sent.clear()
                self.restart()
                self.poll(600)
                self.assertEqual(self.titles(), ["Daily cap reached ($1.20 of $1.00)"])

    def test_an_alert_that_was_not_published_is_tried_again(self):
        metrics(self.home, 1.2)
        published = self.watcher.alerter.publish
        self.watcher.alerter.publish = mock.Mock(side_effect=RuntimeError("no page"))
        with self.assertRaises(RuntimeError):
            self.poll()
        self.watcher = CostWatcher(self.home, Alerter(published), every_s=0)
        self.poll(10)
        self.assertEqual(self.titles(), ["Daily cap reached ($1.20 of $1.00)"])

    def test_status_says_calls_are_held_with_no_call_recorded_yet(self):
        self.budget_file("[1]")
        with mock.patch.dict(os.environ, {"TRIODITIS_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home / "claude")}), \
                mock.patch("lunete.autostart.status", lambda *a, **k: {}):
            text = lunete_main.status_text(self.home)
        self.assertIn("cloud calls are held: budget.json can't be used", text)


class CopiedLines(unittest.TestCase):
    def test_a_line_copied_into_another_transcript_counts_once_in_the_plan_windows(self):
        d = Path(tempfile.mkdtemp())
        line = {"type": "assistant", "timestamp": "2026-12-22T05:00:00Z",
                "message": {"id": "m1", "model": "claude-opus-5-6", "content": [], "usage": {"input_tokens": 100, "output_tokens": 50}}}
        own = {**line, "timestamp": "2026-12-22T05:10:00Z", "message": {**line["message"], "id": "m2"}}
        for name, lines in (("s1", [line]), ("resumed", [line, own])):
            (d / f"{name}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        w = ClaudeUsage(d).windows(now=usage._epoch("2026-12-22T06:00:00Z"))
        for key in ("session", "week"):
            self.assertEqual((w[key]["turns"], w[key]["in"], w[key]["out"], w[key]["by_family"]), (2, 200, 100, {"opus": 300}), key)


class WeeklyReset(unittest.TestCase):
    def test_a_reset_typed_weeks_ahead_still_gives_the_window_that_runs_now(self):
        d = Path(tempfile.mkdtemp())
        line = {"type": "assistant", "timestamp": "2026-12-22T05:00:00Z",
                "message": {"id": "m1", "model": "claude-opus-5-6", "content": [], "usage": {"input_tokens": 10, "output_tokens": 5}}}
        (d / "s1.jsonl").write_text(json.dumps(line) + "\n")
        now = usage._epoch("2026-12-22T06:00:00Z")
        week = ClaudeUsage(d).windows(now=now, week_anchor=now + 3 * 86400 + 14 * 86400)["week"]
        self.assertEqual((week["turns"], week["resets_at"]), (1, now + 3 * 86400))


class DamagedTranscripts(unittest.TestCase):
    def test_a_damaged_line_costs_only_itself(self):
        good = {"type": "assistant", "timestamp": "2026-12-22T05:00:00Z",
                "message": {"id": "m1", "model": "claude-opus-5-6", "content": [], "usage": {"input_tokens": 10, "output_tokens": 5}}}
        for name, message in {"message is text": "cut", "content is a number": {**good["message"], "id": "m2", "content": 5},
                              "usage is a list": {**good["message"], "id": "m2", "usage": [1]},
                              "tokens are text": {**good["message"], "id": "m2", "usage": {"input_tokens": "10"}},
                              "id is a list": {**good["message"], "id": ["m2"]}}.items():
            with self.subTest(name):
                d = Path(tempfile.mkdtemp())
                (d / "s1.jsonl").write_text("".join(json.dumps(x) + "\n" for x in ({**good, "message": message}, good)))
                s = ClaudeUsage(d).report()["sessions"]
                self.assertEqual([(x["id"], x["out"]) for x in s if x["out"]], [("s1", s[0]["out"])])
                self.assertGreaterEqual(s[0]["out"], 5)


if __name__ == "__main__":
    unittest.main()
