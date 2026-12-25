# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""A Claude Code session that stopped on its own (a usage limit, an API error it gave up on) raises a "stalls" alert:
lunete/sources.py."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from lunete.alerts import Alerter
from lunete.settings import Settings
from lunete.sources import ClaudeCodeWatcher, claude_code_project_dir


def stop_line(uid: str, text: str, api_error: str | None = "usage_limit_reached", session: str = "sess-1",
              when: str = "2026-12-14T20:00:00.000Z") -> str:
    """The shape Claude Code writes when it gives up a turn (seen in real transcripts, 14 Dec 2026)."""
    r = {"type": "assistant", "uuid": uid, "sessionId": session, "cwd": "/somewhere", "isApiErrorMessage": True,
         "error": "rate_limit", "timestamp": when,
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
        (sub / "agent-1.jsonl").write_text(stop_line("s1", "API Error: Can't reach the API server", "connection_failed",
                                                     when=datetime.now(timezone.utc).isoformat()))
        self.w.poll()
        alerts = [e for e in self.got if e.get("type") == "alert"]
        self.assertEqual(alerts[0]["title"], "Claude Code (subagent) stopped: it couldn't reach the API")

    def test_secrets_in_the_message_are_masked(self):
        alerts = self.write(stop_line("k1", "API Error: 401 bad key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789", None))
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", alerts[0]["detail"])

    def test_a_long_project_path_keeps_its_folder_name(self):
        # the team view names a stop's project by this folder, so a path masked whole showed teammates "•••"
        cwd = "/Users/benjamin/Documents/GitHub/acme-web-app-2"
        self.write(stop_line("p1", "You've hit your session limit").replace('"/somewhere"', json.dumps(cwd)))
        self.assertEqual(self.w.waiting_stalls()[0]["cwd"], cwd)

    def test_a_key_shaped_folder_in_the_path_is_still_masked(self):
        key_shaped = "abcdefghij0123456789abcdefghij0123456789abcd"
        self.write(stop_line("p2", "You've hit your session limit").replace('"/somewhere"', json.dumps("/home/a/" + key_shaped)))
        self.assertEqual(self.w.waiting_stalls()[0]["cwd"], "/home/a/•••")

    def test_stalls_is_an_alert_source_that_is_on_by_default_and_can_be_switched_off(self):
        s = Settings(Path(tempfile.mkdtemp()) / "settings.json")
        self.assertIs(s.data["alerts"]["stalls"], True)
        s.data["alerts"]["stalls"] = False
        self.w.alerter = Alerter(self.got.append, s, None)
        self.assertEqual(self.write(stop_line("o1", "You've hit your 5-hour limit")), [])


def prompt_line(text: str = "go on") -> str:
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"


def bookkeeping_lines() -> list[str]:
    """What Claude Code writes after a stop without the session moving on (seen in real transcripts, 15 Dec 2026)."""
    return [json.dumps({"type": t, "sessionId": "x"}) + "\n" for t in ("last-prompt", "api-request-route", "cost-state", "queue-operation")]


class WaitingStalls(unittest.TestCase):
    """Sessions whose transcript ends on a stop: listed under Review → Waiting on you until a new prompt moves them on."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.claude_home = Path(tempfile.mkdtemp())
        self.dir = claude_code_project_dir(self.root, self.claude_home)
        self.dir.mkdir(parents=True)

    def transcript(self, name: str, *lines: str, folder: Path | None = None) -> Path:
        p = (folder or self.dir) / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join(lines))
        return p

    def stalls(self):
        return ClaudeCodeWatcher(self.root, self.claude_home).waiting_stalls(now=time.time())

    def test_a_session_stopped_on_a_limit_is_listed_with_the_reset_time(self):
        limit = "You've hit your 5-hour limit · resets 9:10pm (Europe/Belgrade) · out of usage credits"
        self.transcript("s1", prompt_line(), stop_line("u1", limit, session="s1"), *bookkeeping_lines())
        got = self.stalls()
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["session"], got[0]["kind"], got[0]["reason"], got[0]["resets"], got[0]["cwd"]),
                         ("s1", "usage_limit_reached", "usage limit reached", "9:10pm (Europe/Belgrade)", "/somewhere"))
        self.assertIn("5-hour limit", got[0]["detail"])

    def test_a_new_prompt_or_a_new_turn_after_the_stop_clears_it(self):
        self.transcript("s1", stop_line("u1", "You've hit your 5-hour limit"), *bookkeeping_lines(), prompt_line("continue"))
        turn = json.dumps({"type": "assistant", "message": {"id": "m9", "model": "claude-x", "content": [{"type": "text", "text": "ok"}]}})
        self.transcript("s2", stop_line("c1", "API Error: Can't reach the API server", "connection_failed"), turn + "\n")
        self.assertEqual(self.stalls(), [])

    def test_an_api_error_without_a_reset_has_none_and_the_newest_stop_comes_first(self):
        a = self.transcript("old", stop_line("c1", "API Error: Can't reach the API server", "connection_failed",
                                              when="2026-12-14T19:00:00.000Z"))
        os.utime(a, (time.time() - 600,) * 2)
        self.transcript("new", stop_line("x1", f"API Error: 401 key {SECRET}", None))
        got = self.stalls()
        self.assertEqual([(g["session"], g["reason"], g["resets"]) for g in got],
                         [("new", "an API error", None), ("old", "it couldn't reach the API", None)])
        self.assertNotIn("SUPERSECRET", json.dumps(got))

    def test_a_session_left_for_a_day_a_subagent_and_a_plain_session_are_not_listed(self):
        left = self.transcript("left", stop_line("u1", "You've hit your weekly limit"))
        os.utime(left, (time.time() - 2 * 86400,) * 2)
        self.transcript("agent-1", stop_line("s1", "API Error: Can't reach the API server", "connection_failed"),
                        folder=self.dir / "main" / "subagents")
        self.transcript("fine", prompt_line(), *bookkeeping_lines())
        self.assertEqual(self.stalls(), [])

    def test_a_worktree_session_is_named(self):
        wt = self.root / ".claude" / "worktrees" / "feature"
        wt.mkdir(parents=True)
        self.transcript("w1", stop_line("u1", "You've hit your 5-hour limit · resets 3am (UTC)"),
                        folder=claude_code_project_dir(wt, self.claude_home))
        got = self.stalls()
        self.assertEqual([(g["session"], g["worktree"], g["resets"]) for g in got], [("w1", "feature", "3am (UTC)")])

    def test_a_stop_followed_by_a_long_bookkeeping_tail_is_still_found(self):
        filler = [json.dumps({"type": "cost-state", "pad": "x" * 4000}) + "\n" for _ in range(40)]  # ~160 KiB, past the first window
        self.transcript("s1", stop_line("u1", "You've hit your 5-hour limit"), *filler)
        self.assertEqual([g["session"] for g in self.stalls()], ["s1"])


SECRET = "sk-ant-api03-SUPERSECRETVALUE1234567890abcdef"


if __name__ == "__main__":
    unittest.main()
