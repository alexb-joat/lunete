# SPDX-License-Identifier: FSL-1.1-ALv2
# SPDX-FileCopyrightText: 2026 Alex Bubnov
"""Shell tools that are not called Bash. Each input shape is copied from the program's documentation or source, read
25 December 2026; none of these programs was run.

- Claude Code (code.claude.com/docs/en/hooks, "PowerShell" and "Match Monitor commands"): `tool_input.command`.
- Grok Build terminal (xai-org/grok-build at 2bdd1d6, hooks/src/event.rs; tools/src/implementations).
- Grok Build Agents Window, formerly Cursor (docs.grok.com/build/agents-window/hooks, "preToolUse").
- Devin CLI (docs.devin.ai/cli/extensibility/hooks/overview, the PreToolUse input example).
"""

from __future__ import annotations

import json
import re
import unittest

from lunete import gate_hook
from lunete import gate_install as gi
from tests.test_gate import RM, temp_home
from tests.test_gate_fixes import hook_env  # noqa: F401  (same plain environment as the other hook tests)

CLAUDE_POWERSHELL = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "permission_mode": "default",
                     "tool_input": {"command": RM, "description": "Delete the build folder"}}
CLAUDE_MONITOR = {"hook_event_name": "PreToolUse", "tool_name": "Monitor", "permission_mode": "default",
                  "tool_input": {"command": RM, "description": "watch", "timeout_ms": 300000}}
GROK_TUI = {"hookEventName": "pre_tool_use", "hook_event_name": "PreToolUse", "sessionId": "s1", "session_id": "s1",
            "cwd": "/project", "permissionMode": "default", "permission_mode": "default",
            "toolName": "run_terminal_command", "tool_name": "run_terminal_command",
            "toolInput": {"command": RM}, "tool_input": {"command": RM}, "toolInputTruncated": False}
GROK_AGENTS = {"tool_name": "Shell", "tool_input": {"command": RM, "working_directory": "/project"},
               "tool_use_id": "abc123", "cwd": "/project"}
DEVIN = {"hook_event_name": "PreToolUse", "tool_name": "exec", "tool_input": {"command": RM},
         "session_id": "3f8d1c2a", "prompt_id": "b71e9d40"}


def with_name(call: dict, name: str) -> dict:
    return {**call, "tool_name": name}


class OtherShells(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)  # no server.json: nobody can be asked, so a held command gets the fallback
        self.asked: list[dict] = []

    def answer(self, call: dict, kind: str | None = None) -> dict | None:
        def asker(home, body):
            self.asked.append(body)
            if kind is None:
                raise gate_hook.Unanswered("down")
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                           "permissionDecisionReason": "a person answered"}}
        out = gate_hook.run(json.dumps(call), lambda: self.home, asker)
        return json.loads(out) if out else None

    def decision(self, out: dict) -> str:
        return out["hookSpecificOutput"]["permissionDecision"]

    def test_each_documented_shell_is_held(self):
        calls = [CLAUDE_POWERSHELL, CLAUDE_MONITOR, GROK_TUI, GROK_AGENTS, DEVIN,
                 with_name(GROK_TUI, "run_terminal_cmd"), with_name(GROK_TUI, "bash"), with_name(GROK_TUI, "monitor")]
        for call in calls:
            with self.subTest(tool=call["tool_name"]):
                self.asked.clear()
                out = self.answer(call, "deny")
                self.assertEqual([b["command"] for b in self.asked], [RM])
                self.assertEqual(self.decision(out), "deny")

    def test_a_harmless_command_says_nothing(self):
        for call in (CLAUDE_POWERSHELL, GROK_TUI, DEVIN):
            self.assertIsNone(self.answer({**call, "tool_input": {"command": "echo lunete"}}))
        self.assertEqual(self.asked, [])

    def test_devin_gets_the_refusal_it_reads(self):
        """Devin documents only a top-level `decision`: "block". The Claude Code shape alone may be ignored."""
        for kind in ("deny", None):
            out = self.answer(DEVIN, kind)
            self.assertEqual(out["decision"], "block")
            self.assertTrue(out["reason"])
        self.assertNotIn("decision", self.answer(DEVIN, "allow"))

    def test_other_programs_are_never_told_to_ask(self):
        """Devin has no "ask", and the Agents Window does not enforce it: either would run the command."""
        for call in (DEVIN, GROK_AGENTS, GROK_TUI):
            self.asked.clear()
            call = {**call, "permission_mode": "default"}
            self.assertEqual(self.decision(self.answer(call)), "deny")
            self.assertIsNone(self.asked[0]["permission_mode"])
            self.assertEqual(self.decision(self.answer(call, "ask")), "deny")
        self.assertEqual(self.decision(self.answer(CLAUDE_POWERSHELL)), "ask")  # Claude Code can ask

    def test_a_command_too_long_to_be_sent_is_refused(self):
        """Grok Build sends an input over 128 KB as one cut string (event.rs, truncate_payload)."""
        out = self.answer({**GROK_TUI, "tool_input": '{"command":"echo xxxx [truncated]'})
        self.assertEqual(self.decision(out), "deny")

    def test_an_unknown_shell_with_a_command_goes_through_the_rules(self):
        for tool_input in ({"command": RM}, {"cmd": RM}, {"command": "rm", "args": ["-rf", "build"]}):
            with self.subTest(tool_input=tool_input):
                call = {"tool_name": "mcp__desk__run_shell", "tool_input": tool_input}
                self.assertEqual(self.decision(self.answer(call, "deny")), "deny")
        self.assertIsNone(self.answer({"tool_name": "mcp__desk__run_shell", "tool_input": {"command": "ls"}}))

    def test_an_unknown_shell_that_cannot_be_read_gets_one_line(self):
        out = self.answer({"tool_name": "mcp__iterm__terminal_send", "tool_input": {"text": "x"}})
        self.assertEqual(list(out), ["systemMessage"])
        self.assertIn("mcp__iterm__terminal_send", out["systemMessage"])
        self.assertNotIn("\n", out["systemMessage"])

    def test_tools_that_are_not_shells_are_left_alone(self):
        for name, tool_input in (("Edit", {"command": RM}), ("mcp__github__create_issue", {"title": RM}),
                                 ("Monitor", {"ws": {"url": "wss://example.invalid"}})):
            self.assertIsNone(self.answer({"tool_name": name, "tool_input": tool_input}))
        self.assertEqual(self.asked, [])


class Matcher(unittest.TestCase):
    def setUp(self):
        self.home = temp_home(self)
        self.path = self.home / "settings.json"
        self.lines: list[str] = []

    def install(self) -> list:
        self.assertEqual(gi.install(self.path, self.home, yes=True, out=self.lines.append), 0)
        return json.loads(self.path.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]

    def test_the_matcher_reaches_every_shell(self):
        matcher = self.install()[0]["matcher"]
        for name in ("Bash", "PowerShell", "Monitor", "Shell", "exec", "bash", "monitor", "run_terminal_command",
                     "run_terminal_cmd", "mcp__desk__run_shell", "mcp__win__PowerShell", "mcp__x__execute_command"):
            self.assertTrue(re.search(matcher, name), name)
        for name in ("Read", "Edit", "Write", "BashOutput", "mcp__github__create_issue"):
            self.assertFalse(re.search(matcher, name), name)

    def old_install(self) -> list:
        groups = self.install()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["hooks"]["PreToolUse"][0]["matcher"] = "Bash"
        self.path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.lines.clear()
        return groups

    def test_install_widens_the_matcher_of_an_earlier_version(self):
        new = self.old_install()
        self.assertEqual(self.install(), new)
        self.assertIn("PowerShell", "\n".join(self.lines))

    def test_status_says_an_earlier_matcher_is_narrow(self):
        self.old_install()
        gi.status(self.path, self.home, out=self.lines.append)
        self.assertIn("PowerShell", "\n".join(self.lines))


if __name__ == "__main__":
    unittest.main()
