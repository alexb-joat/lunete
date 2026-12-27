# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""End-to-end: a click on one approval card never answers another one, in real Firefox and WebKit.

A card can end by itself: the wait runs out, or someone answers it on another screen. The next card must not slide its Allow
under a pointer that rests there. These tests press the mouse at a place, as a hand does, not on an element.

    LUNETE_E2E=1 python -m unittest tests.e2e.test_gate_still_e2e -v
"""

from __future__ import annotations

import unittest

from tests.e2e.test_gate_e2e import RM, FakeHook, GateHarness
from tests.e2e.test_start_e2e import harness

TOPS = ("Object.fromEntries([...document.querySelectorAll('.gate-card')].map(c => "
        "[document.getElementById('gate-cmd-' + c.dataset.id).textContent, Math.round(c.getBoundingClientRect().top)]))")


@harness
class GateStill(GateHarness):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.page.on("request", lambda r: self.sent.append(r.post_data_json) if r.url.endswith("/api/gate/decide") else None)

    def card(self, command):
        return self.page.locator(".gate-card").filter(has=self.page.locator("[id^='gate-cmd-']", has_text=command))

    def ask(self, *asks):
        """Hold these (command, session) pairs, in this order, and show their cards."""
        self.open_review()
        for i, (command, session) in enumerate(asks, 1):
            FakeHook(self, command=command, session=session)
            self.page.wait_for_function("n => GATE.items.length === n", arg=i, timeout=15000)
        self.page.wait_for_function("() => [...document.querySelectorAll('.gate-card button')].every(b => !b.disabled)", timeout=15000)

    def middle_of_allow(self, command):
        box = self.card(command).locator("[data-role=allow]").bounding_box()
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def end_elsewhere(self, command):
        """The request ends without this page: another screen denies it."""
        waiting = self.api("GET", "/api/gate")[1]["pending"]
        left = len(waiting) - 1
        rid = next(p["id"] for p in waiting if p["command"] == command)
        self.assertEqual(self.api("POST", "/api/gate/decide", {"id": rid, "decision": "deny"})[0], 200)
        self.page.wait_for_function("n => GATE.items.length === n && !GATE.items.some(x => x.queued)", arg=left, timeout=15000)

    def waiting(self):
        return [p["command"] for p in self.api("GET", "/api/gate")[1]["pending"]]

    def click_after_the_first_ended(self, second_session):
        one, two = RM + " one", RM + " two"
        self.ask((one, "sess-a"), (two, second_session))
        x, y = self.middle_of_allow(one)
        self.page.mouse.move(x, y)
        self.end_elsewhere(one)
        self.page.wait_for_timeout(1200)  # someone who looked away and clicks late
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(300)
        self.assertEqual((self.sent, self.waiting()), ([], [two]))
        # The pointer leaves: the list closes up, and the second command can be answered.
        self.page.mouse.move(2, 2)
        self.page.wait_for_function("() => !document.querySelector('.gate-ended')", timeout=5000)
        self.card(two).locator("[data-role=allow]").click(timeout=5000)
        self.page.wait_for_function("() => GATE.items.length === 0", timeout=10000)
        self.assertEqual([s["decision"] for s in self.sent], ["allow"])

    def test_a_click_where_an_ended_card_was_does_not_allow_the_next_session(self):
        self.click_after_the_first_ended("sess-b")

    def test_a_click_where_an_ended_card_was_does_not_allow_the_next_one_of_that_session(self):
        self.click_after_the_first_ended("sess-a")

    def test_a_double_click_on_allow_answers_one_command(self):
        one, two = RM + " one", RM + " two"
        self.ask((one, "sess-a"), (two, "sess-b"))
        x, y = self.middle_of_allow(one)
        self.page.mouse.click(x, y)
        self.page.wait_for_function("() => GATE.items.length === 1", timeout=10000)
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(300)
        self.assertEqual((len(self.sent), self.waiting()), (1, [two]))

    def test_the_keyboard_keeps_its_card_when_the_one_above_ends(self):
        one, two = RM + " one", RM + " two"
        self.ask((one, "sess-a"), (two, "sess-b"))
        self.card(two).locator("[data-role=allow]").focus()
        self.end_elsewhere(one)
        self.assertTrue(self.page.evaluate("() => !!document.activeElement.closest('.gate-card')"))

    def test_a_card_that_just_moved_takes_no_click_from_a_pointer_on_its_way(self):
        one, two = RM + " one", RM + " two"
        self.ask((one, "sess-a"), (two, "sess-b"))
        x, y = self.middle_of_allow(one)
        self.page.mouse.move(2, 2)
        self.end_elsewhere(one)
        self.page.mouse.click(x, y)
        self.page.wait_for_timeout(200)
        self.assertEqual((self.sent, self.waiting()), ([], [two]))
        self.card(two).locator("[data-role=allow]").click(timeout=5000)  # waits until the button is on again
        self.page.wait_for_function("() => GATE.items.length === 0", timeout=10000)

    def test_nothing_moves_under_the_pointer_while_requests_come(self):
        one, two = RM + " one", RM + " two"
        self.ask((one, "sess-a"), (two, "sess-b"))
        self.page.mouse.move(*self.middle_of_allow(two))
        before = self.page.evaluate(TOPS)
        FakeHook(self, command=RM + " three", session="sess-a")  # queued under the first card, above the second
        FakeHook(self, command=RM + " four", session="sess-c")
        self.page.wait_for_function("() => GATE.items.length === 4", timeout=15000)
        after = self.page.evaluate(TOPS)
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(max(after, key=after.get)[-4:], "four")


class FirefoxGateStillTest(GateStill, unittest.TestCase):
    engine = "firefox"


class WebKitGateStillTest(GateStill, unittest.TestCase):
    engine = "webkit"
