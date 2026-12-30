# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A long command reaches the approval card in time that grows with its length, whatever it is made of.

The commands here are texts that are read and masked. None of them is ever run.
"""

import signal
import time
import unittest
from contextlib import contextmanager

from lunete import gate, redact, risks

FULL = 60_000  # close to the most one request to the gate can carry
PART = 15_000
LIMIT_S = 10.0  # generous: a busy laptop must not fail this; linear code needs well under a second
FLOOR_S = 0.4  # times under this are too small to compare
GROWTH = 10  # four times the length: 4 for even growth, 16 for square

UNITS = {
    "quoted-key": '"_KEY"', "bare-key": "_KEY", "assign": "KEY=", "assign-space": "KEY= ", "name": "A_", "single": "'",
    "double": '"', "quoted-word": "'a' ", "escaped-quote": '\\"', "backslash": "\\", "substitution": "$(", "paren": "(",
    "parens": "()", "backtick": "`", "here": "<<A\n", "heres": "<<A ", "hash": "#", "comment-quote": "# '\n",
    "colon": "a:", "scheme": "http://", "address": "x://a:b@c ", "address-slash": "x://a:/b ", "at": "a@", "semi": ";",
    "line": "\n", "continued": "\\\n", "eval": "eval ", "bash-c": "bash -c ", "ssh": "ssh a ", "sh-c": "sh -c 'a' ",
    "token": "token ", "password-flag": "--password ", "curl": "curl ", "delete": "rm ", "delete-r": "rm -r ",
    "git": "git ", "git-dir": "git -C a ", "git-push": "git push ", "sudo": "sudo ", "bracket": "[", "brace": "{",
    "json-list": '"password": [', "pair": "('password','", "pipe": "| ", "here-string": "<<< ", "sh": "sh ",
    "ansi": "$'", "begin": "-----BEGIN ", "python-name": "'token':'", "json-name": '"token": "', "chmod": "chmod ",
    "echo": "echo ", "env": "cat .env ", "letters": "A", "path": "aaaa/", "unseen": "\u200b", "space": " ", "dash": "-",
    "words": "a ", "equals": "=", "bearer": "bearer ", "options": "-a ", "curl-pipe": "curl |", "assign-quoted": "API_KEY='x' ",
    "assign-many": "API_KEY=abc ", "assign-substitution": 'KEY="$(a)" ', "open-list": "password=[", "flags-r": "-r",
    "flags-f": "-f", "letters-a": "a", "comma": "a,", "git-options": "git -p ", "env-options": "env -a ",
}
# What stands before the repeated text, so that the command is one that Lunete holds
STARTS = {"flags-r": "sudo rm -", "flags-f": "sudo git clean -", "letters-a": "sudo chmod ", "comma": "sudo chmod "}


def command(name: str, length: int) -> str:
    start, unit = STARTS.get(name, "sudo true; "), UNITS[name]
    return (start + unit * (length // len(unit) + 1))[:length]


class _Late(Exception):
    pass


@contextmanager
def alarm(seconds: float):
    """Stop a run that takes too long, where the system can; elsewhere the assert after it still fails."""
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def late(*_):
        raise _Late

    old = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def seconds(work, text: str) -> float:
    start = time.perf_counter()
    try:
        with alarm(LIMIT_S):
            work(text)
    except _Late:
        return LIMIT_S
    return time.perf_counter() - start


STEPS = {
    "rules": risks.classify,
    "card": lambda text: redact.redact_command(text, limit=None, paths=True),
    "log": lambda text: redact.redact_command(text, gate.SHOWN_COMMAND),
    "text": redact.redact,
    "folder": redact.redact_path,
    "request": lambda text: gate.Request({"session_id": "s", "cwd": "/nowhere", "command": text}, 60),
}


class LongCommand(unittest.TestCase):
    def test_every_step_grows_with_the_length(self):
        for name in UNITS:
            with self.subTest(name=name):
                slow = []
                for step, work in STEPS.items():
                    full = seconds(work, command(name, FULL))
                    if full < FLOOR_S:
                        continue
                    part = seconds(work, command(name, PART))
                    if full >= LIMIT_S or full > GROWTH * max(part, FLOOR_S / GROWTH * 4):
                        slow.append(f"{step}: {part:.2f}s at {PART}, {full:.2f}s at {FULL}")
                    elif full > 2.0:
                        slow.append(f"{step}: {full:.2f}s at {FULL}")
                self.assertFalse(slow, "; ".join(slow))
