# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A Claude Code session that stopped on its own (a usage limit, an API error it gave up on) raises a "stalls" alert:
lunete/sources.py."""

import json
import tempfile
import unittest
from pathlib import Path

from lunete.alerts import Alerter
from lunete.settings import Settings
from lunete.sources import ClaudeCodeWatcher, claude_code_project_dir


def stop_line(uid: str, text: str, api_error: str | None = "usage_limit_reached", session: str = "sess-1") -> str:
    """The shape Claude Code writes when it gives up a turn (seen in real transcripts, 14 Dec 2026)."""
    r = {"type": "assistant", "uuid": uid, "sessionId": session, "cwd": "/somewhere", "isApiErrorMessage": True,
         "error": "rate_limit", "timestamp": "2026-12-14T20:00:00.000Z",
         "message": {"id": "msg-" + uid, "model": "<synthetic>", "role": "assistant",
                     "content": [{"type": "text", "text": text}]}}
    if api_error is not None:
        r["apiError"] = api_error
    return json.dumps(r) + "\n"


class StallAlerts(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.claude_home = Path(tempfile.mkdtemp())
        self.dir = claude_code_project_dir(self.root, self.claude_home)
        self.dir.mkdir(parents=True)
        self.log = self.dir / "sess-1.jsonl"
        self.log.write_text("")
        self.got = []
        self.w = ClaudeCodeWatcher(self.root, self.claude_home)
        self.w.alerter = Alerter(self.got.append, None, None)

    def write(self, *lines):
        with self.log.open("a") as f:
            f.writelines(lines)
        self.w.poll()
        return [e for e in self.got if e.get("type") == "alert"]

    def test_usage_limit_raises_one_medium_alert_with_the_reset_time(self):
        text = "You've hit your 5-hour limit · resets 9:10pm (Europe/Belgrade) · out of usage credits"
        alerts = self.write(stop_line("u1", text), stop_line("u1", text))  # the same line twice counts once
        self.assertEqual([(a["severity"], a["source"]) for a in alerts], [("medium", "stalls")])
        self.assertEqual(alerts[0]["title"], "Claude Code stopped: usage limit reached")
        self.assertIn("resets 9:10pm", alerts[0]["detail"])
        self.assertEqual(alerts[0]["data"]["session"], "sess-1")
        self.assertEqual(alerts[0]["data"]["kind"], "usage_limit_reached")

    def test_each_kind_of_stop_has_its_own_title(self):
        alerts = self.write(stop_line("c1", "API Error: Can't reach the API server", "connection_failed"),
                            stop_line("t1", "Autocompact is thrashing", "autocompact_thrashing"),
                            stop_line("x1", "API Error: 500 something new", "brand_new_kind"),
                            stop_line("n1", "API Error: 400 capture stub", None))
        self.assertEqual([a["title"] for a in alerts], [
            "Claude Code stopped: it couldn't reach the API",
            "Claude Code stopped: its context kept refilling",
            "Claude Code stopped: an API error",
            "Claude Code stopped: an API error"])
        self.assertEqual(alerts[2]["data"]["kind"], "brand_new_kind")

    def test_ordinary_turns_and_synthetic_notices_raise_nothing(self):
        turn = json.dumps({"type": "assistant", "uuid": "a1", "message": {"id": "m1", "model": "claude-x",
                           "content": [{"type": "text", "text": "API Error: words a model wrote"}]}}) + "\n"
        notice = json.dumps({"type": "assistant", "uuid": "a2", "message": {"id": "m2", "model": "<synthetic>",
                             "content": [{"type": "text", "text": "No response requested."}]}}) + "\n"
        self.assertEqual(self.write(turn, notice), [])

    def test_a_subagent_stop_says_it_was_a_subagent(self):
        sub = self.dir / "sess-1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(stop_line("s1", "API Error: Can't reach the API server", "connection_failed"))
        self.w.poll()
        alerts = [e for e in self.got if e.get("type") == "alert"]
        self.assertEqual(alerts[0]["title"], "Claude Code (subagent) stopped: it couldn't reach the API")

    def test_secrets_in_the_message_are_masked(self):
        alerts = self.write(stop_line("k1", "API Error: 401 bad key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789", None))
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", alerts[0]["detail"])

    def test_stalls_is_an_alert_source_that_is_on_by_default_and_can_be_switched_off(self):
        s = Settings(Path(tempfile.mkdtemp()) / "settings.json")
        self.assertIs(s.data["alerts"]["stalls"], True)
        s.data["alerts"]["stalls"] = False
        self.w.alerter = Alerter(self.got.append, s, None)
        self.assertEqual(self.write(stop_line("o1", "You've hit your 5-hour limit")), [])


if __name__ == "__main__":
    unittest.main()
