# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The hook's time budget for judging a command: a hook killed at its timeout lets the command run."""

import json
import re
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate_hook


@unittest.skipUnless(hasattr(signal, "SIGALRM"), "no SIGALRM on Windows")
class JudgeBudget(unittest.TestCase):
    def test_a_judge_that_takes_too_long_never_lets_the_command_through(self):
        for mode, decision in (("default", "ask"), ("bypassPermissions", "deny")):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as home:
                self.check(Path(home), mode, decision)

    def check(self, home, mode, decision):
        slow = re.compile(r"(a+a+)+$")  # backtracks for a very long time on the text below

        def classify(command):
            slow.search("a" * 33 + "b")
            return []

        before = signal.getsignal(signal.SIGALRM)
        call = json.dumps({"tool_name": "Bash", "permission_mode": mode, "tool_input": {"command": "ls"}})
        with mock.patch.object(gate_hook, "classify", classify), mock.patch.object(gate_hook, "JUDGE_BUDGET_S", 0.5):
            start = time.perf_counter()
            printed = gate_hook.run(call, lambda: home)
            took = time.perf_counter() - start
        self.assertLess(took, 5)
        self.assertTrue(printed, "no answer: the command would run unasked")
        self.assertEqual(json.loads(printed)["hookSpecificOutput"]["permissionDecision"], decision)
        self.assertIs(signal.getsignal(signal.SIGALRM), before)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))
