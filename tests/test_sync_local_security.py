# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""The alert switches, the session length, the in-page terminal and the programs watched are each computer's own choice: sync neither sends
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

    # ----- the programs watched (Claude Code, Codex)
    WATCHED = ("claude_code", "codex")

    def watched(self, s):
        return tuple(s.settings.data["sources"][n] for n in self.WATCHED)

    def test_which_programs_are_watched_is_not_sent(self):
        a = self.computer("a", "A")
        a.settings.update({"sources": {n: False for n in self.WATCHED}})
        a.cfg["carried"] = {"later_settings": {"sources": {"codex": False, "next_one": 7}}}  # as an older Lunete here kept it
        a.push()
        payload = self.payload(a)
        self.assertEqual(sorted(set(self.WATCHED) & set(payload["settings"]["sources"])), [])
        self.assertEqual(payload["later_settings"]["sources"], {"next_one": 7})

    def test_a_copy_written_by_084_never_switches_watching_off_or_on(self):
        a, b = self.computer("a", "A"), self.computer("b", "B")
        for mine, theirs in ((True, False), (False, True)):
            with self.subTest(mine=mine):
                b.settings.update({"sources": {n: mine for n in self.WATCHED}})
                b.push()
                a.pull()
                a.push()
                payload = self.payload(a)
                payload["settings"]["sources"]["claude_code"] = theirs  # 0.8.4: this one among the settings, Codex beside them
                payload["later_settings"] = {"sources": {"codex": theirs}}
                payload["settings"]["look"]["brightness"] = 31 + mine
                header = S.peek(a.backend.read())
                a.backend.write(S.seal(base64.b64decode(a.cfg["key"]), header["salt"], "old", payload, after=header["updated"]))
                self.assertTrue(b.pull())
                self.assertEqual(b.settings.data["look"]["brightness"], 31 + mine)  # the rest of the copy is taken
                self.assertEqual(self.watched(b), (mine, mine))
                b.settings.update({"look": {"brightness": 60 + mine}})
                b.push()
                self.assertNotIn("codex", str(self.payload(b)["later_settings"]))  # nor passed on to a third computer

    def test_joining_and_upgrading_keep_what_is_watched(self):
        a = self.computer("a", "A")
        payload = self.payload(a)
        payload["settings"]["sources"]["claude_code"] = False
        payload["later_settings"] = {"sources": {"codex": False}}
        header = S.peek(a.backend.read())
        a.backend.write(S.seal(base64.b64decode(a.cfg["key"]), header["salt"], "old", payload, after=header["updated"]))
        b = self.computer("b", "B")
        self.assertEqual(self.watched(b), (True, True))
        b.cfg["carried"] = {"later_settings": {"sources": {"codex": False}}}  # as 0.8.3 keeps it: unread
        b.adopt_carried()
        self.assertEqual(self.watched(b), (True, True))


if __name__ == "__main__":
    unittest.main()
