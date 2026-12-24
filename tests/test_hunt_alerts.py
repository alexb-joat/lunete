# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Alerts whose names or text hold odd characters: each one is raised once and can be read back later."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from lunete import alerts
from lunete.alerts import Alerter, read_history
from tests.own_watcher import own_watcher


class OddCharactersTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name).resolve()
        self.history = self.root / "alerts.jsonl"
        self.got = []
        self.alerter = Alerter(self.got.append, history=self.history)

    def titles(self):
        return [a["title"] for a in read_history(self.history)]

    def test_a_new_hook_whose_name_is_not_utf8_is_reported_and_so_is_the_one_after_it(self):
        hooks = self.root / "project" / ".git" / "hooks"
        hooks.mkdir(parents=True)
        w = own_watcher(self.root, self.root / "project", self.alerter, home=self.root / "home")
        try:
            (hooks / os.fsdecode(b"a\xff")).write_text("#!/bin/sh\n")
        except (OSError, UnicodeError):
            self.skipTest("this disk takes only UTF-8 names")
        (hooks / "pre-push").write_text("#!/bin/sh\n")
        w.poll()
        want = ["Git hooks in this project: added a\udcff", "Git hooks in this project: added pre-push"]
        self.assertEqual([a["title"] for a in self.got], want)
        self.assertEqual(self.titles(), want)

    def test_a_repeat_of_an_alert_with_an_odd_name_is_still_folded(self):
        self.assertIsNotNone(self.alerter.raise_("high", "persistence", "added a\udcff"))
        self.assertIsNone(self.alerter.raise_("high", "persistence", "added a\udcff"))
        self.assertIsNotNone(self.alerter.raise_("high", "persistence", "added a\udcfe"))

    def test_line_breaks_that_only_unicode_knows_do_not_lose_an_alert(self):
        for i, ch in enumerate("\u2028\u2029\x85"):
            self.alerter.raise_("high", "persistence", f"added {i}", f"one{ch}two")
        self.assertEqual([a["detail"] for a in read_history(self.history)], ["one\u2028two", "one\u2029two", "one\x85two"])

    def test_the_limit_counts_whole_alerts(self):
        for i in range(5):
            self.alerter.raise_("high", "persistence", f"added {i}", "one\u2028two")
        self.assertEqual([a["title"] for a in read_history(self.history, limit=2)], ["added 3", "added 4"])

    def test_cutting_a_long_history_keeps_its_newest_alerts_whole(self):
        old = {"type": "alert", "title": "old", "detail": "x" * 700 + "\u2028" + "y" * 700}
        self.history.write_text((json.dumps(old, ensure_ascii=False) + "\n") * (alerts.HISTORY_MAX_LINES + 200), encoding="utf-8")
        self.alerter.raise_("high", "persistence", "newest", "one\u2028two")
        lines = self.history.read_text(encoding="utf-8").split("\n")[:-1]
        self.assertEqual(len(lines), alerts.HISTORY_MAX_LINES // 2)
        self.assertEqual({json.loads(ln)["type"] for ln in lines}, {"alert"})
        self.assertEqual(self.titles()[-1], "newest")


if __name__ == "__main__":
    unittest.main()
