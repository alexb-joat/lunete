# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: the approval card's note about hidden text (•••), drawn from a made-up request.

    LUNETE_E2E=1 python -m unittest tests.e2e.test_card_notes_e2e -v
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from tests.e2e.test_keys_e2e import KeysCases

DRAW = """more => { showTab('alerts'); document.querySelector('.gate-card')?.remove();
  const card = gateCard({ id: 'x', session: 'sess-a', cwd: '/work/shop', project: 'shop', worktree: null, mode: 'default', queued: false,
    command: 'API_KEY=••• make deploy', truncated: false, hidden: false, rules: [{ level: 'danger', text: 'A made-up reason.' }], preview: null, unmeasured: false,
    earlier: null, masked: false, unread: [], created: 0, ...more });
  document.querySelector('main').prepend(card);
  return { text: card.innerText, described: card.getAttribute('aria-describedby').split(' ').map(id => document.getElementById(id).textContent) }; }"""
MASKED = "••• marks text Lunete hid because it looks like a password or a key. The command still has that text in it."


class CardNotes(KeysCases):
    def draw(self, name: str, **more) -> dict:
        drawn = self.page.evaluate(DRAW, more)
        if folder := os.environ.get("LUNETE_CARD_SHOTS"):
            self.page.locator(".gate-card").screenshot(path=str(Path(folder) / f"{self.engine}-{name}.png"))
        return drawn

    def test_hidden_text_is_named_and_read_out_with_the_card(self):
        drawn = self.draw("masked", masked=True)
        self.assertIn(MASKED, drawn["text"])
        self.assertIn(MASKED, drawn["described"])
        self.assertNotIn("Lunete hid", self.draw("plain")["text"])


class FirefoxCardNotesTest(CardNotes, unittest.TestCase):
    engine = "firefox"


class WebKitCardNotesTest(CardNotes, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
