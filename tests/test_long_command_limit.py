# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""What happens at the two limits of a long command: masks that can't be checked in time, and a card that can't show it all.

The commands here are texts that are read and masked. None of them is ever run.
"""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lunete import gate, redact, risks

SECRET = "pw-made-up-4471"


def body(command):
    return {"session_id": "s", "cwd": "/nowhere", "command": command}


class LongCommandLimit(unittest.TestCase):
    def gate(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        g = gate.Gate(Path(folder.name))
        self.addCleanup(g.close)
        return g

    def no_time(self):
        """As for a command made to be slow to read: there is no time to try the masks one by one."""
        patch = mock.patch.object(redact, "_MOST_READING", 0)
        patch.start()
        self.addCleanup(redact._spans.cache_clear)
        self.addCleanup(patch.stop)
        redact._spans.cache_clear()

    def test_one_long_word_after_chmod_is_checked_at_once(self):
        """Two parts of the rule could each take any of these letters, so it tried every way to share them out."""
        for unit in "ao":
            with self.subTest(unit=unit):
                command = "sudo chmod " + unit * (risks.MAX_CHECKED - len("sudo chmod "))
                began = time.perf_counter()
                risks.classify(command)
                self.assertLess(time.perf_counter() - began, 1.0)

    def test_the_chmod_rule_still_finds_the_same_modes(self):
        for mode, found in (("o+w", True), ("a=rw", True), ("ugo+w", True), ("u+w", False), ("go-w", False),
                            ("u=r,o=w", True), ("aaa+x", False), ("oaw", False), ("+w", False)):
            with self.subTest(mode=mode):
                rules = risks.classify(f"chmod {mode} notes.txt")
                self.assertIs(any("every user" in text for _, text in rules), found)

    def test_a_secret_stays_masked_when_the_masks_cannot_be_checked(self):
        self.no_time()
        command = f"sudo id; TOKEN={SECRET} true"
        self.assertNotIn(SECRET, redact.redact_command(command, None, paths=True))
        self.assertEqual(redact.unchecked(command), 0)  # the mask covers nothing Lunete holds a command for

    def test_a_mask_that_may_hide_what_runs_takes_allow_away(self):
        self.no_time()
        g = self.gate()
        req = g.submit(body(f"sudo id; TOKEN='sudo {SECRET}' true"))
        self.assertNotIn(SECRET, req.command)
        self.assertNotIn(SECRET, req.saved)
        self.assertEqual(req.unchecked, len(f"'sudo {SECRET}'"))
        self.assertIn(f"({req.unchecked:,} characters)", req.rules[-1][1])
        with self.assertRaises(gate.GateError) as refused:
            g.decide(req.id, "allow")
        self.assertEqual(refused.exception.status, 409)
        self.assertEqual(g.decide(req.id, "deny")["decision"], "deny")

    def test_an_ordinary_held_command_can_still_be_allowed(self):
        g = self.gate()
        req = g.submit(body(f"sudo id; TOKEN='sudo {SECRET}' true"))
        self.assertEqual(req.unchecked, 0)
        self.assertEqual([lv for lv, _ in req.rules].count("danger"), 1)
        self.assertEqual(g.decide(req.id, "allow")["decision"], "allow")

    def test_a_command_too_long_for_the_card_shows_its_beginning_and_its_end(self):
        for length in (gate.SHOWN_COMMAND + 100, 5_000, 30_000):
            with self.subTest(length=length):
                start, end = "sudo id; echo first ", f" ; TOKEN={SECRET} echo last"
                command = start + "word " * ((length - len(start) - len(end)) // 5) + end
                command += "x" * (length - len(command))
                req = gate.Request(body(command), 60)
                self.assertTrue(req.truncated)
                self.assertLessEqual(len(req.command), gate.SHOWN_COMMAND)
                self.assertTrue(req.command.startswith(start))
                self.assertIn("echo last", req.command[-200:])
                self.assertNotIn(SECRET, req.command)
                left_out = int(req.command.split("… ")[1].split(" characters")[0].replace(",", ""))
                shown = redact.redact_command(command, None, paths=True)
                head, tail = gate.SHOWN_COMMAND - gate.SHOWN_END - 100, gate.SHOWN_END
                self.assertEqual(left_out, len(shown) - head - tail)
