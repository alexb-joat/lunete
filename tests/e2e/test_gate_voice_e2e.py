# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: what "Waiting on you" tells a screen reader, and where the keyboard is after an answer.

No screen reader runs here: the tests read the live region, the card's name and description, and the focused element.

    LUNETE_E2E=1 python -m unittest tests.e2e.test_gate_voice_e2e -v
"""

from __future__ import annotations

import unittest

from tests.e2e.test_gate_e2e import FakeHook, GateHarness
from tests.e2e.test_start_e2e import harness

LONG = "rm -rf build && echo " + "middle-" * 20 + " && echo THE-END"
SAID = "document.querySelector('#gate-say')?.textContent || ''"
FOCUS = "document.activeElement.id || document.activeElement.tagName"


@harness
class GateVoice(GateHarness):
    def said(self, part):
        self.page.wait_for_function(f"p => ({SAID}).includes(p)", arg=part, timeout=8000)
        return self.page.evaluate(SAID)

    def test_a_request_that_arrives_in_review_is_announced_without_its_command(self):
        self.open_review()
        role = self.page.evaluate("() => document.querySelector('#gate-say')?.getAttribute('role')")
        self.assertEqual(role, "status")
        FakeHook(self, cwd="/work/shop")
        first = self.said("Claude Code waits in shop.")
        self.assertIn("1 session waits for you", first)
        self.assertNotIn("rm -rf", first)
        FakeHook(self, session="sess-b", cwd="/work/site")
        second = self.said("Claude Code waits in site.")
        self.assertIn("2 sessions wait for you", second)

    def test_the_card_is_named_without_the_command_and_described_by_all_of_it(self):
        self.open_review()
        FakeHook(self, command=LONG, cwd="/work/shop")
        self.wait_cards(1)
        card = self.page.locator(".gate-card")
        self.assertEqual(card.get_attribute("aria-label"), "Command from Claude Code in shop, session sess-a")
        described = card.evaluate("c => (c.getAttribute('aria-describedby') || '').split(' ').filter(Boolean)"
                                  ".map(id => document.getElementById(id)?.textContent || '').join(' ')")
        self.assertIn("THE-END", described)

    def test_after_an_answer_by_keyboard_the_focus_is_on_the_heading_and_one_answer_was_sent(self):
        self.open_review()
        for role in ("deny", "allow"):
            sent = []
            self.page.on("request", lambda r, sent=sent: r.url.endswith("/api/gate/decide") and sent.append(r))
            hook = FakeHook(self, session="sess-" + role)
            self.wait_cards(1)
            self.page.wait_for_function("() => !document.querySelector('.gate-card button').disabled")  # a new card rests 0.7 s
            self.page.locator(f'.gate-card [data-role="{role}"]').focus()
            self.page.keyboard.press("Enter")
            self.page.keyboard.press("Enter")
            self.assertEqual(hook.wait()["decision"], role)
            self.wait_cards(0)
            self.page.wait_for_timeout(300)
            self.assertEqual(self.page.evaluate(f"() => {FOCUS}"), "gate-h", role)
            self.assertEqual(len(sent), 1, role)


class FirefoxGateVoiceTest(GateVoice, unittest.TestCase):
    engine = "firefox"


class WebKitGateVoiceTest(GateVoice, unittest.TestCase):
    engine = "webkit"


if __name__ == "__main__":
    unittest.main()
