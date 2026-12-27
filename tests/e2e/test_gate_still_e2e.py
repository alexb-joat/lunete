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

    def test_a_resting_card_stays_off_when_it_holds_the_focus_and_the_list_repaints(self):
        self.ask((RM + " one", "sess-a"))
        focused, off = self.page.evaluate("""() => {
            const card = document.querySelector('.gate-card');
            card.focus();
            for (const spot of GATE.spots.values()) spot.since = performance.now();  // as if it had just moved
            paintGate();
            return [document.activeElement === card, card.querySelector('[data-role=allow]').disabled];
        }""")
        self.assertEqual((focused, off), (True, True))
        self.page.wait_for_function("() => !document.querySelector('.gate-card [data-role=allow]').disabled", timeout=5000)

    def test_no_hint_covers_a_card_while_the_pointer_or_the_keyboard_is_on_its_buttons(self):
        """Near the bottom of the window the hint went above the button, over the lines that say what the command does."""
        self.ask((RM + " one", "sess-a"), (RM + " two", "sess-b"))
        covered = """() => {
            const tip = document.querySelector('#tip.on')?.getBoundingClientRect();
            return !!tip && [...document.querySelectorAll('.gate-card')].some(c => {
                const b = c.getBoundingClientRect();
                return tip.left < b.right && tip.right > b.left && tip.top < b.bottom && tip.bottom > b.top;
            });
        }"""
        for command in (RM + " one", RM + " two"):
            for role in ("allow", "deny"):
                button = self.card(command).locator(f"[data-role={role}]")
                button.scroll_into_view_if_needed()
                self.page.mouse.move(2, 2)
                button.hover()
                self.page.wait_for_timeout(200)
                self.assertFalse(self.page.evaluate(covered), f"pointer on {role}: {command}")
                self.page.mouse.move(2, 2)
                button.focus()
                self.page.wait_for_timeout(200)
                self.assertFalse(self.page.evaluate(covered), f"keyboard on {role}: {command}")
        fine = self.card(RM + " one").inner_text()  # what the hints said stays readable on the card
        for want in ("Allow means Lunete won't stop it; Claude Code's own checks still apply", "Deny tells Claude you refused, with your reason"):
            self.assertIn(want, fine)

    def test_after_the_last_answer_nothing_says_claude_waits_and_nothing_moves(self):
        """The list keeps its place while the pointer rests on it, and the line above it said a command still waits."""
        lead, ended = ("() => document.querySelector('.gate-lead').textContent",
                       "() => document.querySelector('.gate-ended').getBoundingClientRect().top")
        for width in (1360, 390):  # on the narrow page the line takes two rows, and a shorter one would pull the list up
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 900})
                self.ask((RM + " one", "sess-a"))
                top = self.page.evaluate("() => document.querySelector('.gate-card').getBoundingClientRect().top")
                self.page.mouse.click(*self.middle_of_allow(RM + " one"))
                self.page.wait_for_function("() => GATE.items.length === 0 && document.querySelector('.gate-ended')", timeout=10000)
                self.assertEqual(self.page.evaluate(lead), "No command is waiting now.")
                self.assertAlmostEqual(self.page.evaluate(ended), top, delta=0.6)
                self.page.mouse.move(2, 2)
                self.page.wait_for_function("() => !document.querySelector('.gate-ended')", timeout=5000)
                self.assertIn("Nothing is waiting for you", self.page.evaluate(lead))
                self.assertEqual(self.page.evaluate("() => document.querySelector('.gate-lead').style.minHeight"), "")

    def test_the_card_gives_the_time_as_the_log_does(self):
        shop = self.tmp / "clock-shop"
        (shop / "build").mkdir(parents=True)
        (shop / "build" / "a.txt").write_text("x")
        self.open_review()
        FakeHook(self, cwd=str(shop))
        self.wait_cards(1)
        said, log = self.page.evaluate("""() => [document.querySelector('.gate-card').innerText.match(/measured at (.+?), when it was asked/)[1],
                                                 logWhen(GATE.items[0].created * 1000)]""")
        self.assertEqual(said, log)

    def test_a_card_shows_runs_of_spaces_or_says_how_long_they_were(self):
        self.open_review()
        FakeHook(self, command=RM + " one     two\n      three" + " " * 60 + "four", session="sess-a")
        self.page.wait_for_function("() => document.querySelector('.gate-card .cmd')", timeout=15000)
        lines = self.page.locator(".gate-card .cmd .ln")
        self.assertIn("one     two", lines.nth(0).inner_text())
        second = lines.nth(1).inner_text()
        self.assertTrue(second.startswith("      three"), repr(second))
        self.assertIn("(60 spaces or tabs)", second)

    def test_the_label_of_a_waiting_command_is_readable_in_light_mode(self):
        self.ask_queued()
        ratio = self.page.evaluate("""() => {
            document.documentElement.dataset.theme = 'dawn';
            const label = document.querySelector('.gate-queued .muted');
            const rgb = c => c.match(/[\\d.]+/g).map(Number);
            let alpha = 1, under = null;
            for (let el = label; el; el = el.parentElement) {
                const style = getComputedStyle(el), bg = rgb(style.backgroundColor);
                alpha *= Number(style.opacity);
                if (!under && bg[3] !== 0) under = bg;
            }
            under = under || [255, 255, 255];
            const text = rgb(getComputedStyle(label).color).slice(0, 3).map((v, i) => v * alpha + under[i] * (1 - alpha));
            const light = c => c.slice(0, 3).map(v => v / 255).map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
                .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
            const [hi, lo] = [light(under), light(text)].sort((a, b) => b - a);
            return (hi + 0.05) / (lo + 0.05);
        }""")
        self.assertGreaterEqual(ratio, 4.5)

    def ask_queued(self):
        """Two commands of one session: the second waits behind the first, as one line."""
        self.open_review()
        FakeHook(self, command=RM + " one", session="sess-a")
        self.page.wait_for_function("() => GATE.items.length === 1", timeout=15000)
        FakeHook(self, command=RM + " two", session="sess-a")
        self.page.wait_for_selector(".gate-queued", timeout=15000)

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
