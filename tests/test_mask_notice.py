# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""When the approval card says that Lunete hid text: only for a ••• that stands for hidden text and is on the card.
Every key and password here is made up."""
from __future__ import annotations

import unittest

from lunete import gate
from lunete.redact import MASK
from tests.test_gate import RM, ask_body

SECRET = "API_KEY=made-up-value-1234"  # noqa: S105 (invented)
LONG = "x " * gate.SHOWN_COMMAND  # more than a card shows


def view(command: str) -> dict:
    return gate.Request(ask_body(command), 60).view(True)


class MaskNotice(unittest.TestCase):
    def test_a_hidden_value_is_told(self):
        for command in (f"{SECRET} {RM}", f"{RM} # {SECRET}"):
            with self.subTest(command=command):
                seen = view(command)
                self.assertIs(seen["masked"], True)
                self.assertIn(MASK, seen["command"])
                self.assertNotIn("made-up-value", seen["command"])

    def test_nothing_hidden_nothing_told(self):
        self.assertIs(view(RM)["masked"], False)

    def test_a_mask_the_command_brings_itself_is_not_told(self):
        seen = view(f"{RM} # {MASK}")
        self.assertIn(MASK, seen["command"])
        self.assertIs(seen["masked"], False)

    def test_a_label_for_a_character_that_cannot_be_seen_is_no_mask(self):
        seen = view(f"{RM} # a\u200bb")
        self.assertEqual((seen["hidden"], seen["masked"]), (True, False))

    def test_a_long_command_tells_only_of_a_mask_on_the_card(self):
        for command, masked in ((f"{SECRET} {RM} # {LONG}", True), (f"{RM} # {LONG} {SECRET}", True),
                                (f"{RM} # {LONG} {SECRET} {LONG}", False), (f"{RM} # {LONG}", False)):
            with self.subTest(command=command[:30], masked=masked):
                seen = view(command)
                self.assertIs(seen["truncated"], True)
                self.assertEqual((seen["masked"], MASK in seen["command"]), (masked, masked))


if __name__ == "__main__":
    unittest.main()
