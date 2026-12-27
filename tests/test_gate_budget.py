# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The hook's time budget for judging a command: a hook killed at its timeout lets the command run."""

import json
import re
import signal
import time

import pytest

from lunete import gate_hook


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="no SIGALRM on Windows")
@pytest.mark.parametrize("mode,decision", [("default", "ask"), ("bypassPermissions", "deny")])
def test_a_judge_that_takes_too_long_never_lets_the_command_through(monkeypatch, tmp_path, mode, decision):
    slow = re.compile(r"(a+a+)+$")  # backtracks for a very long time on the text below

    def classify(command):
        slow.search("a" * 33 + "b")
        return []

    monkeypatch.setattr(gate_hook, "classify", classify)
    monkeypatch.setattr(gate_hook, "JUDGE_BUDGET_S", 0.5, raising=False)
    before = signal.getsignal(signal.SIGALRM)
    call = json.dumps({"tool_name": "Bash", "permission_mode": mode, "tool_input": {"command": "ls"}})
    start = time.perf_counter()
    printed = gate_hook.run(call, lambda: tmp_path)
    assert time.perf_counter() - start < 5
    assert printed, "no answer: the command would run unasked"
    assert json.loads(printed)["hookSpecificOutput"]["permissionDecision"] == decision
    assert signal.getsignal(signal.SIGALRM) is before
    assert signal.getitimer(signal.ITIMER_REAL) == (0.0, 0.0)
