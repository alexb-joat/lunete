# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The rule for rm reads every character one way only: `>&>` could be read as `>&` `>` or as `>` `&>`, so each repeat of it
doubled the time, and a short command could freeze the approval page."""

import itertools
import json
import os
import re
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from lunete import risks

APP_JS = Path(__file__).resolve().parent.parent / "lunete" / "static" / "app.js"


def slow(times: int) -> list[str]:
    """Commands that took seconds: each repeat more doubled the time."""
    return ["rm " + ">&>" * times, "rm -r " + ">&>" * times + " ;"]


# The part of the rule that steps over what belongs to the same command, as it was before (one text, two ways to read it)
BEFORE = r"""(?:[^;&|\n\"'\\]|\"[^\"]*\"|'[^']*'|\\[^\n]|>&|&>)*"""
NOW = r"""(?:[^;&|\n\"'\\>]|\"[^\"]*\"|'[^']*'|\\[^\n]|>(?!&)|>&|&>)*"""


class RmRuleSpeed(unittest.TestCase):
    def test_the_server_judges_repeated_redirections_at_once(self):
        for cmd in slow(24):  # 3 seconds and more before
            with self.subTest(cmd=cmd[:20]):
                start = time.perf_counter()
                risks.classify(cmd)
                self.assertLess(time.perf_counter() - start, 1)

    @unittest.skipIf(not shutil.which("node") and not os.environ.get("CI"), "Node is not installed here (CI has it)")
    def test_the_page_judges_repeated_redirections_at_once(self):
        js = APP_JS.read_text(encoding="utf-8")
        start = js.index("const RISKS = [")
        code = js[start:js.index("\n}", js.index("function risksOf(cmd)")) + 2]
        out = subprocess.run([shutil.which("node"), "-e", f"{code}\nprocess.stdout.write(JSON.stringify({json.dumps(slow(28))}.map(c => "
                              "{ const t = performance.now(); risksOf(c); return performance.now() - t; })));"],
                             capture_output=True, text=True, encoding="utf-8", timeout=100, check=True).stdout
        for cmd, ms in zip(slow(28), json.loads(out), strict=True):
            with self.subTest(cmd=cmd[:20]):
                self.assertLess(ms, 1000)

    def test_it_still_holds_the_same_commands(self):
        """Every row of up to five pieces, before the flags and right before a `;`, where this part of the rule decides."""
        rule = risks.RULES[0][0]
        self.assertEqual(rule.count(NOW), 2)
        now, before = re.compile(rule, re.I), re.compile(rule.replace(NOW, BEFORE), re.I)
        pieces = [">", "&", " ", "x", ";", "\\", '"', " -r", " -f"]
        held = 0
        for n in range(6):
            for row in itertools.product(pieces, repeat=n):
                for end in (" -rf;", ";"):
                    cmd = "rm" + "".join(row) + end
                    answer = bool(before.search(cmd))
                    held += answer
                    if bool(now.search(cmd)) != answer:
                        self.fail(f"{cmd!r} was {'held' if answer else 'let through'} before")
        self.assertGreater(held, 1000)  # the rows do reach the rule


if __name__ == "__main__":
    unittest.main()
