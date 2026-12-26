# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The alert switches, the session length and the in-page terminal are each computer's own choice: sync neither sends
them nor takes them, and a copy from an older Lunete that holds them is still taken, without them."""
from __future__ import annotations

import base64
import unittest

from lunete import sync as S
from tests.test_hunt_sync_round2 import Base

SWITCHES = ("ai_commands", "stalls", "refused_access", "persistence", "system_log", "cost")
WEAKEST = {"features": {"terminal": True}, "security": {"session_minutes": 10080},
           "approvals": {"wait_seconds": 10, "other_gates": ["some-plugin"]},
           "alerts": {name: False for name in SWITCHES}}


class SecurityChoicesStayOnTheirComputer(Base):
    def payload(self, s):
        return S.open_blob(base64.b64decode(s.cfg["key"]), s.backend.read())

    def choices(self, s):
        data = s.settings.data
        return (data["features"]["terminal"], data["security"]["session_minutes"], *(data["alerts"][n] for n in SWITCHES))

    def assert_none_in(self, settings):
        self.assertNotIn("terminal", settings.get("features", {}))
        self.assertNotIn("session_minutes", settings.get("security", {}))
        self.assertEqual(sorted({"wait_seconds", "other_gates"} & set(settings.get("approvals", {}))), [])
        self.assertEqual(sorted(set(SWITCHES) & set(settings.get("alerts", {}))), [])

    def test_they_are_not_sent(self):
        a = self.computer("a", "A")
        a.settings.update(WEAKEST)
        a.push()
        self.assert_none_in(self.payload(a)["settings"])
        self.assert_none_in(self.payload(a).get("later_settings", {}))

    def test_a_copy_that_holds_them_is_taken_and_they_are_left_out(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        mine = self.choices(b)
        a.push()
        payload = self.payload(a)
        for section, values in WEAKEST.items():  # as 0.8.4 and earlier send them
            payload["settings"].setdefault(section, {}).update(values)
        payload["settings"]["look"]["font_size"] = 18
        a.backend.write(S.seal(base64.b64decode(a.cfg["key"]), base64.b64decode(a.cfg["salt"]), "old one", payload,
                               after=S.peek(a.backend.read())["updated"], writer="old-one"))
        self.assertTrue(b.pull())
        self.assertIsNone(b.cfg.get("refused"))
        self.assertEqual(b.settings.data["look"]["font_size"], 18)  # the rest of the copy was taken
        self.assertEqual(self.choices(b), mine)

    def test_joining_keeps_this_computers_choices(self):
        a = self.computer("a", "A")
        a.settings.update(WEAKEST)
        a.push()
        b = self.computer("b", "B")
        self.assertEqual(self.choices(b), (False, 240, True, True, True, True, True, True))


if __name__ == "__main__":
    unittest.main()
